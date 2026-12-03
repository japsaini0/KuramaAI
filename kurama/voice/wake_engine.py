"""Optional always-on background voice listener for 'Hey Kurama' + Push-to-Talk."""

from __future__ import annotations

import asyncio
import queue
import re
import threading
import time
from collections import deque
from typing import Any, Callable, Coroutine

import numpy as np
from rapidfuzz import fuzz

from kurama.config import SettingsManager
from kurama.events import EventBus

from .stt import LocalWhisperSTT
from .tts import TTSEngine

SAMPLE_RATE = 16000
BLOCK_SAMPLES = 1536  # 96ms (exact 3x multiple of Silero's 512-sample frame)

PHONETIC_WAKE_VARIANTS = (
    "hey kurama",
    "ok kurama",
    "hi kurama",
    "kurama",
    "hey kuruma",
    "hey korama",
    "hey carama",
    "hey qrama",
    "hey drama",  # common whisper confusion only when preceded by "hey "
)


def extract_wake_and_command(transcript: str, configured_phrases: list[str]) -> tuple[bool, str]:
    """Check if transcript contains 'Hey Kurama' (or close phonetic match) and extract trailing command."""
    cleaned = transcript.strip()
    if not cleaned:
        return False, ""

    low = re.sub(r"[^\w\s]", " ", cleaned.lower())
    low = re.sub(r"\s+", " ", low).strip()

    all_phrases = list(dict.fromkeys([*configured_phrases, *PHONETIC_WAKE_VARIANTS]))
    for phrase in sorted(all_phrases, key=len, reverse=True):
        # Match phrase anywhere near the start of utterance
        m = re.search(rf"(?:^|\b){re.escape(phrase)}(?:\b|$)", low)
        if m:
            remainder = low[m.end() :].strip()
            return True, remainder

    # Fuzzy fallback on first 3 words for slight accent variation
    words = low.split()
    if len(words) >= 2:
        first_two = " ".join(words[:2])
        for target in ("hey kurama", "ok kurama", "hi kurama"):
            if fuzz.ratio(first_two, target) >= 78:
                return True, " ".join(words[2:]).strip()
    if words and fuzz.ratio(words[0], "kurama") >= 82:
        return True, " ".join(words[1:]).strip()

    return False, ""


class WakeWordEngine:
    """Manages optional microphone stream for 'Hey Kurama' and one-shot Push-to-Talk."""

    def __init__(
        self,
        settings_manager: SettingsManager,
        event_bus: EventBus,
        stt: LocalWhisperSTT,
        tts: TTSEngine,
        on_command: Callable[[str], Coroutine[Any, Any, Any]],
        on_state: Callable[[str, str], None],
    ) -> None:
        self.settings_manager = settings_manager
        self.event_bus = event_bus
        self.stt = stt
        self.tts = tts
        self.on_command = on_command
        self.on_state = on_state

        self._loop: asyncio.AbstractEventLoop | None = None
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._worker_thread: threading.Thread | None = None
        self._audio_queue: queue.Queue[np.ndarray] = queue.Queue(maxsize=120)
        self._stream: Any = None
        self._mic_active = False
        self._last_error = ""
        self._cooldown_until = 0.0
        self._ptt_active = False
        self._ptt_cancel_event = threading.Event()

    @property
    def is_running(self) -> bool:
        return self._mic_active and not self._stop_event.is_set()

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def status_dict(self) -> dict[str, Any]:
        return {
            "mic_active": self._mic_active,
            "whisper_loaded": self.stt.is_loaded,
            "whisper_model": self.settings_manager.settings.whisper_model,
            "last_error": self._last_error,
            "ptt_active": self._ptt_active,
        }

    def apply_toggle(self, enabled: bool) -> dict[str, Any]:
        """Turn always-on 'Hey Kurama' listening ON or OFF and release mic hardware when OFF."""
        self.settings_manager.update({"wake_word_enabled": enabled} if False else self._patch(enabled))
        if enabled:
            started = self.start()
            self.event_bus.emit("wake_word_toggled", enabled=enabled, mic_active=started, error=self._last_error)
        else:
            self.stop()
            self.event_bus.emit("wake_word_toggled", enabled=False, mic_active=False, error="")
        return self.status_dict()

    @staticmethod
    def _patch(enabled: bool):
        from kurama.config import SettingsUpdate

        return SettingsUpdate(wake_word_enabled=enabled)

    def start(self) -> bool:
        """Open microphone stream and start wake-word detection loop."""
        with self._lock:
            if self._worker_thread and self._worker_thread.is_alive() and self._mic_active:
                return True

            self._stop_event.clear()
            self._last_error = ""
            self._drain_queue()

            try:
                import sounddevice as sd

                self._stream = sd.InputStream(
                    samplerate=SAMPLE_RATE,
                    channels=1,
                    dtype="float32",
                    blocksize=BLOCK_SAMPLES,
                    callback=self._audio_callback,
                )
                self._stream.start()
                self._mic_active = True
            except Exception as exc:
                self._last_error = f"Microphone unavailable: {exc}"
                self._mic_active = False
                self.on_state("error", self._last_error)
                return False

            self._worker_thread = threading.Thread(
                target=self._run_loop,
                daemon=True,
                name="kurama-wake-listener",
            )
            self._worker_thread.start()
            self.on_state("listening_wake", "Listening for 'Hey Kurama'")
            return True

    def stop(self) -> None:
        """Stop listening and close microphone hardware stream immediately."""
        with self._lock:
            self._stop_event.set()
            self._close_stream()
            self._drain_queue()
            self._mic_active = False
        if self._worker_thread and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=1.5)
        self.on_state("idle", "Wake-word listening paused")

    def _close_stream(self) -> None:
        if self._stream is not None:
            try:
                self._stream.stop()
                self._stream.close()
            except Exception:
                pass
            finally:
                self._stream = None

    def _drain_queue(self) -> None:
        while not self._audio_queue.empty():
            try:
                self._audio_queue.get_nowait()
            except queue.Empty:
                break

    def _audio_callback(self, indata: np.ndarray, frames: int, time_info: Any, status: Any) -> None:
        if self._stop_event.is_set():
            return
        # Drop audio while Kurama is speaking (anti-echo) or during cooldown
        if self.tts.is_speaking or time.monotonic() < self._cooldown_until:
            return
        chunk = indata[:, 0].copy()
        if self._audio_queue.full():
            try:
                self._audio_queue.get_nowait()
            except queue.Empty:
                pass
        try:
            self._audio_queue.put_nowait(chunk)
        except queue.Full:
            pass

    def _run_loop(self) -> None:
        try:
            self.stt.ensure_loaded()
        except Exception as exc:
            self._last_error = f"Speech model failed to load: {exc}"
            self._mic_active = False
            self._close_stream()
            self.on_state("error", self._last_error)
            return

        pre_roll: deque[np.ndarray] = deque(maxlen=6)  # ~0.58s context
        speech_chunks: list[np.ndarray] = []
        in_speech = False
        silent_blocks = 0

        while not self._stop_event.is_set():
            if self.tts.is_speaking:
                self._cooldown_until = time.monotonic() + 0.45
                in_speech = False
                speech_chunks.clear()
                pre_roll.clear()
                time.sleep(0.05)
                continue

            try:
                chunk = self._audio_queue.get(timeout=0.2)
            except queue.Empty:
                continue

            rms = float(np.sqrt(np.mean(chunk * chunk)))
            is_speech = False
            if rms > 0.006:
                try:
                    is_speech = self.stt.speech_probability(chunk) >= 0.42
                except Exception:
                    is_speech = rms > 0.015

            if not in_speech:
                pre_roll.append(chunk)
                if is_speech:
                    in_speech = True
                    silent_blocks = 0
                    speech_chunks = list(pre_roll)
            else:
                speech_chunks.append(chunk)
                if is_speech:
                    silent_blocks = 0
                else:
                    silent_blocks += 1

                total_seconds = (len(speech_chunks) * BLOCK_SAMPLES) / SAMPLE_RATE
                # Check once pause occurs (~0.55s silence) or 2.8s spoken
                if silent_blocks >= 6 or total_seconds >= 2.8:
                    audio = np.concatenate(speech_chunks)
                    in_speech = False
                    speech_chunks.clear()
                    pre_roll.clear()
                    self._handle_wake_segment(audio)

    def _handle_wake_segment(self, audio: np.ndarray) -> None:
        try:
            text = self.stt.transcribe(audio)
        except Exception:
            return
        if not text:
            return

        phrases = self.settings_manager.settings.wake_phrase_list
        detected, inline_command = extract_wake_and_command(text, phrases)
        if not detected:
            return

        self.event_bus.emit("wake_word_detected", transcript=text, inline_command=inline_command)
        self.tts.play_wake_chime()
        self._cooldown_until = time.monotonic() + 0.25

        if inline_command and len(inline_command.split()) >= 2:
            self._dispatch_command(inline_command)
            return

        # Listen for the follow-up command using the already-open stream
        self.on_state("listening_cmd", "Listening for command...")
        cmd_audio = self._capture_utterance_from_queue(max_seconds=10.0, silence_blocks_end=10)
        if cmd_audio is None or cmd_audio.size < SAMPLE_RATE * 0.35:
            self.on_state("listening_wake", "Didn't catch a command")
            return

        command_text = self.stt.transcribe(cmd_audio)
        if command_text:
            self._dispatch_command(command_text)
        else:
            self.on_state("listening_wake", "Listening for 'Hey Kurama'")

    def _capture_utterance_from_queue(
        self,
        max_seconds: float = 10.0,
        silence_blocks_end: int = 10,
    ) -> np.ndarray | None:
        self._drain_queue()
        chunks: list[np.ndarray] = []
        started_speech = False
        silent_blocks = 0
        deadline = time.monotonic() + max_seconds

        while time.monotonic() < deadline and not self._stop_event.is_set():
            try:
                chunk = self._audio_queue.get(timeout=0.2)
            except queue.Empty:
                continue

            rms = float(np.sqrt(np.mean(chunk * chunk)))
            is_speech = False
            if rms > 0.006:
                try:
                    is_speech = self.stt.speech_probability(chunk) >= 0.40
                except Exception:
                    is_speech = rms > 0.015

            chunks.append(chunk)
            if is_speech:
                started_speech = True
                silent_blocks = 0
            elif started_speech:
                silent_blocks += 1
                if silent_blocks >= silence_blocks_end:
                    break

        if not chunks or not started_speech:
            return None
        return np.concatenate(chunks)

    def trigger_push_to_talk(
        self,
        on_transcribed: Callable[[str], None] | None = None,
        on_finished: Callable[[str], None] | None = None,
    ) -> None:
        """Capture one voice command immediately (works even when always-on listening is OFF)."""
        if self._ptt_active:
            return
        self._ptt_cancel_event.clear()
        threading.Thread(
            target=self._push_to_talk_worker,
            args=(on_transcribed, on_finished),
            daemon=True,
            name="kurama-ptt",
        ).start()

    def cancel_push_to_talk(self) -> None:
        """Abort an active one-shot Push-to-Talk capture cleanly."""
        self._ptt_cancel_event.set()

    def _push_to_talk_worker(
        self,
        on_transcribed: Callable[[str], None] | None = None,
        on_finished: Callable[[str], None] | None = None,
    ) -> None:
        self._ptt_active = True
        try:
            self.stt.ensure_loaded()
            if self._ptt_cancel_event.is_set():
                return

            if self.is_running:
                self.tts.play_wake_chime()
                self.on_state("listening_cmd", "Push-to-talk listening...")
                audio = self._capture_utterance_from_queue(max_seconds=10.0, silence_blocks_end=10)
                if self._ptt_cancel_event.is_set():
                    self.on_state("listening_wake", "Listening for 'Hey Kurama'")
                    return
                if audio is not None and audio.size >= SAMPLE_RATE * 0.35:
                    text = self.stt.transcribe(audio)
                    if text and not self._ptt_cancel_event.is_set():
                        if on_transcribed:
                            on_transcribed(text)
                        self._dispatch_command(text)
                        if on_finished:
                            on_finished("")
                        return
                self.on_state("listening_wake", "Listening for 'Hey Kurama'")
                if on_finished:
                    on_finished("No speech detected")
                return

            # Open temporary one-shot mic stream
            import sounddevice as sd

            temp_q: queue.Queue[np.ndarray] = queue.Queue(maxsize=120)

            def _cb(indata: np.ndarray, frames: int, t: Any, s: Any) -> None:
                try:
                    temp_q.put_nowait(indata[:, 0].copy())
                except queue.Full:
                    pass

            self.tts.play_wake_chime()
            self.on_state("listening_cmd", "Push-to-talk listening...")
            chunks: list[np.ndarray] = []
            started_speech = False
            silent_blocks = 0

            with sd.InputStream(
                samplerate=SAMPLE_RATE,
                channels=1,
                dtype="float32",
                blocksize=BLOCK_SAMPLES,
                callback=_cb,
            ):
                deadline = time.monotonic() + 10.0
                while time.monotonic() < deadline and not self._ptt_cancel_event.is_set():
                    try:
                        chunk = temp_q.get(timeout=0.15)
                    except queue.Empty:
                        continue
                    rms = float(np.sqrt(np.mean(chunk * chunk)))
                    is_speech = rms > 0.006 and self.stt.speech_probability(chunk) >= 0.40
                    chunks.append(chunk)
                    if is_speech:
                        started_speech = True
                        silent_blocks = 0
                    elif started_speech:
                        silent_blocks += 1
                        if silent_blocks >= 10:
                            break

            if self._ptt_cancel_event.is_set():
                self.on_state("idle", "Listening cancelled")
                return

            if started_speech and chunks:
                audio = np.concatenate(chunks)
                text = self.stt.transcribe(audio)
                if text and not self._ptt_cancel_event.is_set():
                    if on_transcribed:
                        on_transcribed(text)
                    self._dispatch_command(text)
                    if on_finished:
                        on_finished("")
                    return

            self.on_state("idle", "No speech detected")
            if on_finished:
                on_finished("No speech detected")
        except Exception as exc:
            self._last_error = str(exc)
            self.on_state("error", f"Push-to-talk error: {exc}")
            if on_finished:
                on_finished(f"Mic error: {exc}")
        finally:
            self._ptt_active = False

    def _dispatch_command(self, text: str) -> None:
        if not self._loop or not self._loop.is_running():
            return
        fut = asyncio.run_coroutine_threadsafe(
            self.on_command(text),
            self._loop,
        )
        try:
            fut.result(timeout=90)
        except Exception:
            pass
