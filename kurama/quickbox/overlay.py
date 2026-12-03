"""Borderless Kurama-styled floating Quick Command Box overlay with reliable Win32 focus & auto-mic."""

from __future__ import annotations

import ctypes
import queue
import threading
import tkinter as tk
import webbrowser
from typing import Any, Callable

from PIL import Image, ImageDraw, ImageTk

from kurama.config import BASE_DIR

TRANS_KEY = "#010101"
BG_PANEL = "#120b0a"
BG_INPUT = "#1d1310"
BORDER_ORANGE = "#d96528"
ACCENT_ORANGE = "#f58435"
TEXT_CREAM = "#f7efe8"
TEXT_MUTED = "#b99e8e"
TEXT_GREEN = "#4ade80"
TEXT_RED = "#f87171"

EMBLEM_PATH = BASE_DIR / "frontend" / "static" / "assets" / "kurama-emblem.png"
GA_ROOT = 2


def _make_rounded_bg(width: int, height: int, radius: int = 18) -> Image.Image:
    """Render a crisp rounded obsidian panel with solid fiery orange border on #010101 key."""
    img = Image.new("RGBA", (width, height), (1, 1, 1, 255))
    draw = ImageDraw.Draw(img)
    draw.rounded_rectangle(
        (1, 1, width - 2, height - 2),
        radius=radius,
        fill=(18, 11, 10, 255),
        outline=(235, 118, 52, 255),
        width=2,
    )
    draw.rounded_rectangle(
        (4, 4, width - 5, height - 5),
        radius=max(4, radius - 3),
        outline=(245, 132, 53, 70),
        width=1,
    )
    return img


class QuickCommandOverlay:
    """Thread-safe floating Quick Command Box managed on its own tkinter GUI thread."""

    WIDTH = 700
    COMPACT_HEIGHT = 132
    EXPANDED_HEIGHT = 286

    def __init__(
        self,
        initial_hotkey: str,
        auto_mic: bool,
        panel_url: str,
        on_submit: Callable[[str], None],
        on_push_to_talk: Callable[[], None],
        on_cancel_mic: Callable[[], None],
        on_approval: Callable[[str, bool], None],
    ) -> None:
        self.hotkey_label_text = initial_hotkey
        self.auto_mic = auto_mic
        self.panel_url = panel_url
        self.on_submit = on_submit
        self.on_push_to_talk = on_push_to_talk
        self.on_cancel_mic = on_cancel_mic
        self.on_approval = on_approval

        self._ui_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
        self._thread: threading.Thread | None = None
        self._visible = False
        self._mic_listening = False
        self._current_height = self.COMPACT_HEIGHT
        self._pending_approval_id: str | None = None
        self._drag_origin: tuple[int, int] = (0, 0)

        self._root: tk.Tk | None = None
        self._canvas: tk.Canvas | None = None
        self._bg_photo: ImageTk.PhotoImage | None = None
        self._bg_item: int | None = None
        self._emblem_photo: ImageTk.PhotoImage | None = None
        self._entry: tk.Entry | None = None
        self._mic_btn: tk.Button | None = None
        self._hotkey_badge: tk.Label | None = None
        self._status_label: tk.Label | None = None
        self._reply_frame: tk.Frame | None = None
        self._reply_text: tk.Text | None = None
        self._approval_frame: tk.Frame | None = None
        self._approval_lbl: tk.Label | None = None

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run_tk_loop, daemon=True, name="kurama-quickbox")
        self._thread.start()

    def stop(self) -> None:
        self._ui_queue.put(("quit", None))

    def toggle(self) -> None:
        self._ui_queue.put(("toggle", None))

    def show(self) -> None:
        self._ui_queue.put(("show", None))

    def hide(self) -> None:
        self._ui_queue.put(("hide", None))

    def update_config(self, hotkey: str, auto_mic: bool) -> None:
        self._ui_queue.put(("config", (hotkey, auto_mic)))

    def show_thinking(self, prompt: str) -> None:
        self._ui_queue.put(("thinking", prompt))

    def show_heard(self, text: str) -> None:
        self._ui_queue.put(("heard", text))

    def show_mic_status(self, message: str, listening: bool = False) -> None:
        self._ui_queue.put(("mic_status", (message, listening)))

    def show_reply(self, text: str, is_error: bool = False) -> None:
        self._ui_queue.put(("reply", (text, is_error)))

    def show_approval(self, approval: dict[str, Any]) -> None:
        self._ui_queue.put(("approval", approval))

    def clear_approval(self) -> None:
        self._ui_queue.put(("clear_approval", None))

    def _run_tk_loop(self) -> None:
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass

        root = tk.Tk()
        self._root = root
        root.title("Kurama Quick Command")
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.configure(bg=TRANS_KEY)
        try:
            root.attributes("-transparentcolor", TRANS_KEY)
        except tk.TclError:
            root.configure(bg=BG_PANEL)

        screen_w = root.winfo_screenwidth()
        screen_h = root.winfo_screenheight()
        pos_x = max(20, (screen_w - self.WIDTH) // 2)
        pos_y = max(40, int(screen_h * 0.20))
        root.geometry(f"{self.WIDTH}x{self.COMPACT_HEIGHT}+{pos_x}+{pos_y}")

        canvas = tk.Canvas(
            root,
            width=self.WIDTH,
            height=self.COMPACT_HEIGHT,
            bg=TRANS_KEY,
            highlightthickness=0,
            bd=0,
        )
        canvas.pack(fill="both", expand=True)
        self._canvas = canvas
        self._render_background(self.COMPACT_HEIGHT)

        container = tk.Frame(canvas, bg=BG_PANEL, bd=0, highlightthickness=0)
        canvas.create_window(12, 10, anchor="nw", window=container, width=self.WIDTH - 24, height=self.COMPACT_HEIGHT - 20)

        # --- Header Row ---
        header = tk.Frame(container, bg=BG_PANEL)
        header.pack(fill="x", pady=(0, 6))
        header.bind("<ButtonPress-1>", self._start_drag)
        header.bind("<B1-Motion>", self._on_drag)

        if EMBLEM_PATH.exists():
            try:
                emb = Image.open(EMBLEM_PATH).convert("RGBA").resize((26, 26), Image.Resampling.LANCZOS)
                self._emblem_photo = ImageTk.PhotoImage(emb)
                logo_lbl = tk.Label(header, image=self._emblem_photo, bg=BG_PANEL, bd=0)
                logo_lbl.pack(side="left", padx=(0, 8))
                logo_lbl.bind("<ButtonPress-1>", self._start_drag)
                logo_lbl.bind("<B1-Motion>", self._on_drag)
            except Exception:
                pass

        title_lbl = tk.Label(
            header,
            text="Kurama",
            bg=BG_PANEL,
            fg=ACCENT_ORANGE,
            font=("Segoe UI", 12, "bold"),
        )
        title_lbl.pack(side="left")
        title_lbl.bind("<ButtonPress-1>", self._start_drag)
        title_lbl.bind("<B1-Motion>", self._on_drag)

        status_lbl = tk.Label(
            header,
            text="Speak or type · Esc to close",
            bg=BG_PANEL,
            fg=TEXT_MUTED,
            font=("Segoe UI", 9),
        )
        status_lbl.pack(side="left", padx=(10, 0))
        self._status_label = status_lbl

        close_btn = tk.Button(
            header,
            text="×",
            command=self._hide_now,
            bg=BG_PANEL,
            fg=TEXT_MUTED,
            activebackground="#2a1a15",
            activeforeground=TEXT_CREAM,
            bd=0,
            font=("Segoe UI", 13, "bold"),
            cursor="hand2",
            padx=6,
        )
        close_btn.pack(side="right")

        open_panel_btn = tk.Button(
            header,
            text="Full Panel",
            command=self._open_full_panel,
            bg="#211512",
            fg=TEXT_MUTED,
            activebackground="#2f1c17",
            activeforeground=TEXT_CREAM,
            bd=0,
            font=("Segoe UI", 8),
            cursor="hand2",
            padx=8,
            pady=2,
        )
        open_panel_btn.pack(side="right", padx=(0, 6))

        hotkey_badge = tk.Label(
            header,
            text=self.hotkey_label_text,
            bg="#241612",
            fg=ACCENT_ORANGE,
            font=("Consolas", 8, "bold"),
            padx=7,
            pady=2,
        )
        hotkey_badge.pack(side="right", padx=(0, 8))
        self._hotkey_badge = hotkey_badge

        # --- Hint line above clean Entry (never interferes with typing!) ---
        hint_lbl = tk.Label(
            container,
            text="Type command (e.g. open chrome, open word, system stats) or speak directly:",
            bg=BG_PANEL,
            fg=TEXT_MUTED,
            font=("Segoe UI", 8),
            anchor="w",
        )
        hint_lbl.pack(fill="x", pady=(0, 3))

        # --- Command Input Row ---
        input_wrap = tk.Frame(container, bg=BG_INPUT, highlightbackground=BORDER_ORANGE, highlightthickness=1)
        input_wrap.pack(fill="x", ipady=4)

        prompt_glyph = tk.Label(
            input_wrap,
            text=">",
            bg=BG_INPUT,
            fg=ACCENT_ORANGE,
            font=("Consolas", 13, "bold"),
            padx=10,
        )
        prompt_glyph.pack(side="left")

        entry = tk.Entry(
            input_wrap,
            bg=BG_INPUT,
            fg=TEXT_CREAM,
            insertbackground=ACCENT_ORANGE,
            selectbackground=ACCENT_ORANGE,
            selectforeground="#1a0d07",
            relief="flat",
            bd=0,
            font=("Segoe UI", 12),
        )
        entry.pack(side="left", fill="x", expand=True, padx=(0, 8), ipady=4)
        self._entry = entry

        entry.bind("<KeyPress>", self._on_user_typing)
        entry.bind("<Return>", self._handle_submit)
        entry.bind("<Escape>", lambda e: self._hide_now())
        root.bind("<Escape>", lambda e: self._hide_now())

        mic_btn = tk.Button(
            input_wrap,
            text="Mic",
            command=self._handle_mic,
            bg="#261814",
            fg=TEXT_CREAM,
            activebackground="#3b231b",
            activeforeground=TEXT_CREAM,
            bd=0,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
            padx=10,
            pady=5,
        )
        mic_btn.pack(side="right", padx=(0, 6))
        self._mic_btn = mic_btn

        run_btn = tk.Button(
            input_wrap,
            text="Run",
            command=lambda: self._handle_submit(None),
            bg=ACCENT_ORANGE,
            fg="#1a0d07",
            activebackground="#ff9c57",
            activeforeground="#1a0d07",
            bd=0,
            font=("Segoe UI", 9, "bold"),
            cursor="hand2",
            padx=12,
            pady=5,
        )
        run_btn.pack(side="right", padx=(0, 6))

        # --- Expandable Reply Region ---
        reply_frame = tk.Frame(container, bg="#170f0d", highlightbackground="#422419", highlightthickness=1)
        self._reply_frame = reply_frame

        reply_text = tk.Text(
            reply_frame,
            height=5,
            bg="#170f0d",
            fg=TEXT_CREAM,
            bd=0,
            wrap="word",
            font=("Segoe UI", 10),
            padx=10,
            pady=8,
            state="disabled",
        )
        reply_text.pack(fill="both", expand=True)
        self._reply_text = reply_text

        # --- Expandable Approval Bar ---
        approval_frame = tk.Frame(container, bg="#261210", highlightbackground=TEXT_RED, highlightthickness=1)
        self._approval_frame = approval_frame

        approval_lbl = tk.Label(
            approval_frame,
            text="Confirmation required",
            bg="#261210",
            fg=TEXT_CREAM,
            font=("Segoe UI", 9),
            anchor="w",
        )
        approval_lbl.pack(side="left", fill="x", expand=True, padx=8, pady=6)
        self._approval_lbl = approval_lbl

        tk.Button(
            approval_frame,
            text="Deny",
            command=lambda: self._decide_approval(False),
            bg="#361c18",
            fg=TEXT_CREAM,
            bd=0,
            font=("Segoe UI", 9, "bold"),
            padx=10,
            pady=4,
            cursor="hand2",
        ).pack(side="right", padx=(4, 8), pady=4)

        tk.Button(
            approval_frame,
            text="Approve",
            command=lambda: self._decide_approval(True),
            bg=ACCENT_ORANGE,
            fg="#1a0d07",
            bd=0,
            font=("Segoe UI", 9, "bold"),
            padx=10,
            pady=4,
            cursor="hand2",
        ).pack(side="right", pady=4)

        root.withdraw()
        root.after(40, self._poll_queue)
        root.mainloop()

    def _render_background(self, height: int) -> None:
        if not self._canvas or not self._root:
            return
        bg_img = _make_rounded_bg(self.WIDTH, height)
        self._bg_photo = ImageTk.PhotoImage(bg_img)
        self._canvas.configure(height=height)
        if self._bg_item is None:
            self._bg_item = self._canvas.create_image(0, 0, anchor="nw", image=self._bg_photo)
        else:
            self._canvas.itemconfig(self._bg_item, image=self._bg_photo)

    def _resize_height(self, height: int) -> None:
        if not self._root or not self._canvas:
            return
        self._current_height = height
        x = self._root.winfo_x()
        y = self._root.winfo_y()
        self._root.geometry(f"{self.WIDTH}x{height}+{x}+{y}")
        self._render_background(height)
        for item_id in self._canvas.find_all():
            if item_id != self._bg_item:
                self._canvas.itemconfig(item_id, height=height - 20)

    def _start_drag(self, event: Any) -> None:
        self._drag_origin = (event.x_root, event.y_root)

    def _on_drag(self, event: Any) -> None:
        if not self._root:
            return
        dx = event.x_root - self._drag_origin[0]
        dy = event.y_root - self._drag_origin[1]
        self._drag_origin = (event.x_root, event.y_root)
        self._root.geometry(f"+{self._root.winfo_x() + dx}+{self._root.winfo_y() + dy}")

    def _force_focus(self) -> None:
        """Reliably activate an overrideredirect(True) Tk window and focus Entry on Windows."""
        if not self._root or not self._entry:
            return
        self._root.deiconify()
        self._root.update_idletasks()
        self._root.lift()
        self._root.attributes("-topmost", True)
        try:
            user32 = ctypes.windll.user32
            kernel32 = ctypes.windll.kernel32
            child_hwnd = self._root.winfo_id()
            top_hwnd = user32.GetAncestor(child_hwnd, GA_ROOT) or child_hwnd
            fg_hwnd = user32.GetForegroundWindow()
            cur_tid = kernel32.GetCurrentThreadId()
            fg_tid = user32.GetWindowThreadProcessId(fg_hwnd, None) if fg_hwnd else 0

            if fg_tid and fg_tid != cur_tid:
                user32.AttachThreadInput(fg_tid, cur_tid, True)
                user32.BringWindowToTop(top_hwnd)
                user32.SetForegroundWindow(top_hwnd)
                user32.SetActiveWindow(top_hwnd)
                user32.SetFocus(self._entry.winfo_id())
                user32.AttachThreadInput(fg_tid, cur_tid, False)
            else:
                user32.BringWindowToTop(top_hwnd)
                user32.SetForegroundWindow(top_hwnd)
                user32.SetFocus(self._entry.winfo_id())
        except Exception:
            pass
        self._root.focus_force()
        self._entry.focus_force()

    def _set_mic_visual(self, active: bool) -> None:
        self._mic_listening = active
        if self._mic_btn:
            if active:
                self._mic_btn.configure(text="Mic ON", bg="#164e2e", fg=TEXT_GREEN)
            else:
                self._mic_btn.configure(text="Mic", bg="#261814", fg=TEXT_CREAM)

    def _show_now(self) -> None:
        if not self._root:
            return
        self._visible = True
        self._force_focus()
        if self._entry:
            self._entry.select_range(0, tk.END)
        # Re-assert focus 60ms later in case Windows finishes key-up transition
        self._root.after(60, self._focus_entry_if_visible)

        if self.auto_mic:
            self._start_mic_now()

    def _focus_entry_if_visible(self) -> None:
        if self._visible and self._entry:
            self._entry.focus_force()

    def _hide_now(self) -> None:
        if not self._root:
            return
        self._visible = False
        if self._mic_listening:
            self._set_mic_visual(False)
            threading.Thread(target=self.on_cancel_mic, daemon=True).start()
        if self._reply_frame:
            self._reply_frame.pack_forget()
        if self._approval_frame:
            self._approval_frame.pack_forget()
        self._resize_height(self.COMPACT_HEIGHT)
        if self._status_label:
            self._status_label.configure(text="Speak or type · Esc to close", fg=TEXT_MUTED)
        self._root.withdraw()

    def _open_full_panel(self) -> None:
        webbrowser.open(self.panel_url)
        self._hide_now()

    def _start_mic_now(self) -> None:
        self._set_mic_visual(True)
        if self._status_label:
            self._status_label.configure(text="Listening… (speak or start typing)", fg=TEXT_GREEN)
        threading.Thread(target=self.on_push_to_talk, daemon=True).start()

    def _handle_mic(self) -> None:
        if self._mic_listening:
            self._set_mic_visual(False)
            if self._status_label:
                self._status_label.configure(text="Mic paused · type your command", fg=TEXT_MUTED)
            threading.Thread(target=self.on_cancel_mic, daemon=True).start()
        else:
            self._start_mic_now()

    def _on_user_typing(self, event: Any) -> None:
        # Ignore modifier/escape/return keys; cancel auto-mic only if typing printable text
        if event.keysym in ("Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R", "Super_L", "Super_R", "Escape", "Return"):
            return
        if self._mic_listening:
            self._set_mic_visual(False)
            if self._status_label:
                self._status_label.configure(text="Typing… press Enter to run", fg=TEXT_MUTED)
            threading.Thread(target=self.on_cancel_mic, daemon=True).start()

    def _handle_submit(self, _event: Any) -> None:
        if not self._entry:
            return
        prompt = self._entry.get().strip()
        if not prompt:
            return
        if self._mic_listening:
            self._set_mic_visual(False)
            threading.Thread(target=self.on_cancel_mic, daemon=True).start()
        self._entry.delete(0, tk.END)
        if self._status_label:
            self._status_label.configure(text="Thinking…", fg=ACCENT_ORANGE)
        threading.Thread(target=self.on_submit, args=(prompt,), daemon=True).start()

    def _decide_approval(self, approved: bool) -> None:
        aid = self._pending_approval_id
        self._pending_approval_id = None
        if self._approval_frame:
            self._approval_frame.pack_forget()
        if aid:
            threading.Thread(target=self.on_approval, args=(aid, approved), daemon=True).start()

    def _poll_queue(self) -> None:
        if not self._root:
            return
        try:
            while True:
                kind, data = self._ui_queue.get_nowait()
                if kind == "quit":
                    self._root.destroy()
                    return
                if kind == "toggle":
                    if self._visible:
                        self._hide_now()
                    else:
                        self._show_now()
                elif kind == "show":
                    self._show_now()
                elif kind == "hide":
                    self._hide_now()
                elif kind == "config":
                    hotkey, auto_mic = data
                    self.hotkey_label_text = str(hotkey)
                    self.auto_mic = bool(auto_mic)
                    if self._hotkey_badge:
                        self._hotkey_badge.configure(text=self.hotkey_label_text)
                elif kind == "thinking":
                    if self._visible and self._status_label:
                        self._status_label.configure(text="Thinking…", fg=ACCENT_ORANGE)
                elif kind == "heard":
                    self._set_mic_visual(False)
                    if self._entry:
                        self._entry.delete(0, tk.END)
                        self._entry.insert(0, str(data))
                    if self._status_label:
                        self._status_label.configure(text="Heard command · executing…", fg=ACCENT_ORANGE)
                elif kind == "mic_status":
                    msg, listening = data
                    self._set_mic_visual(listening)
                    if self._status_label and msg:
                        self._status_label.configure(text=msg, fg=TEXT_GREEN if listening else TEXT_MUTED)
                elif kind == "reply":
                    text, is_error = data
                    self._set_mic_visual(False)
                    if self._status_label:
                        self._status_label.configure(
                            text="Error" if is_error else "Done",
                            fg=TEXT_RED if is_error else TEXT_GREEN,
                        )
                    if self._reply_frame and self._reply_text:
                        self._reply_text.configure(
                            state="normal",
                            fg=TEXT_RED if is_error else TEXT_CREAM,
                        )
                        self._reply_text.delete("1.0", tk.END)
                        self._reply_text.insert("1.0", str(text))
                        self._reply_text.configure(state="disabled")
                        self._reply_frame.pack(fill="both", expand=True, pady=(10, 0))
                        self._resize_height(self.EXPANDED_HEIGHT)
                elif kind == "approval":
                    self._pending_approval_id = data.get("id")
                    if self._approval_lbl and self._approval_frame:
                        self._approval_lbl.configure(
                            text=f"Confirm {data.get('tool_name')} ({data.get('risk_tier')})?"
                        )
                        self._approval_frame.pack(fill="x", pady=(8, 0))
                        self._resize_height(self.EXPANDED_HEIGHT)
                        if not self._visible:
                            self._show_now()
                elif kind == "clear_approval":
                    self._pending_approval_id = None
                    if self._approval_frame:
                        self._approval_frame.pack_forget()
        except queue.Empty:
            pass
        self._root.after(40, self._poll_queue)
