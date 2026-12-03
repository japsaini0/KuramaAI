"""Local Speech-to-Text (faster-whisper int8 CPU) and Silero VAD helpers."""

from __future__ import annotations

import threading
from typing import Any

import numpy as np


class LocalWhisperSTT:
    """Thread-safe wrapper around faster-whisper + Silero VAD v6 ONNX."""

    def __init__(self, model_size: str = "tiny.en") -> None:
        self.model_size = model_size
        self._model: Any = None
        self._vad_model: Any = None
        self._lock = threading.Lock()
        self._load_error: str = ""

    @property
    def is_loaded(self) -> bool:
        return self._model is not None

    @property
    def load_error(self) -> str:
        return self._load_error

    def ensure_loaded(self) -> None:
        if self._model is not None:
            return
        with self._lock:
            if self._model is not None:
                return
            try:
                from faster_whisper import WhisperModel
                from faster_whisper.vad import get_vad_model

                self._vad_model = get_vad_model()
                self._model = WhisperModel(
                    self.model_size,
                    device="cpu",
                    compute_type="int8",
                    cpu_threads=4,
                )
                self._load_error = ""
            except Exception as exc:
                self._load_error = str(exc)
                raise

    def speech_probability(self, audio_16k: np.ndarray) -> float:
        """Return max Silero VAD speech probability across a 16kHz float32 chunk."""
        if self._vad_model is None:
            from faster_whisper.vad import get_vad_model

            self._vad_model = get_vad_model()

        flat = np.asarray(audio_16k, dtype=np.float32).reshape(-1)
        if flat.size == 0:
            return 0.0
        rem = flat.size % 512
        if rem != 0:
            flat = np.pad(flat, (0, 512 - rem))
        probs = self._vad_model(flat)
        return float(np.max(probs)) if probs.size > 0 else 0.0

    def transcribe(
        self,
        audio_16k: np.ndarray,
        initial_prompt: str = "Hey Kurama, open Chrome, open Word, check system stats.",
    ) -> str:
        """Transcribe 16kHz mono float32 audio locally."""
        self.ensure_loaded()
        flat = np.asarray(audio_16k, dtype=np.float32).reshape(-1)
        if flat.size < 1600:
            return ""

        with self._lock:
            segments, _ = self._model.transcribe(
                flat,
                language="en",
                beam_size=1,
                best_of=1,
                temperature=0.0,
                vad_filter=False,
                condition_on_previous_text=False,
                initial_prompt=initial_prompt,
            )
            text = " ".join(seg.text.strip() for seg in segments).strip()
        return text
