"""'<agent> is using your computer  ·  Esc to cancel' banner.

Shown by the desktop MCP server while an agent drives the mouse and keyboard.
Design constraints that matter:

- It runs its own Tk thread, because the MCP server owns the main thread.
- It never takes focus, or typed text would land in the banner.
- It is excluded from screen capture (WDA_EXCLUDEFROMCAPTURE), so the banner
  never appears in the screenshots the model is about to read.
- Esc is watched globally with pynput and latches a cancel flag that the tools
  check before acting.
"""

from __future__ import annotations

import contextlib
import ctypes
import os
import queue
import threading
import time

WDA_EXCLUDEFROMCAPTURE = 0x00000011
BG = "#0b64c9"
FG = "white"


def _round_rect(canvas, x1, y1, x2, y2, r, **kw):
    points = [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, **kw)


class Overlay:
    def __init__(self, label: str | None = None, idle_seconds: float | None = None):
        self.label = label or os.environ.get("CUA_AGENT_LABEL") or "OpenCode"
        if idle_seconds is None:
            try:
                idle_seconds = float(os.environ.get("CUA_BANNER_SECONDS", "10"))
            except ValueError:
                idle_seconds = 10.0
        self.idle_seconds = max(2.0, idle_seconds)
        self.idle_ms = int(self.idle_seconds * 1000)
        self._q: queue.Queue = queue.Queue()
        self._cancel = threading.Event()
        self._ready = threading.Event()
        self._injecting = 0
        self._inject_lock = threading.Lock()
        # Esc only cancels while the banner is on screen. Otherwise an Esc
        # pressed for some unrelated reason minutes later would silently
        # abort the next thing the agent does.
        self._last_show = 0.0
        self._thread = threading.Thread(target=self._run, name="cua-overlay", daemon=True)
        self._thread.start()
        self._ready.wait(5)
        self._watch_escape()

    # ---- public API (safe from any thread) --------------------------------

    def show(self) -> None:
        """Show the banner and push back the auto-hide deadline."""
        self._last_show = time.monotonic()
        self._q.put(("show", None))

    def hide(self) -> None:
        """Hide the banner now (the Esc listener uses this path too)."""
        self._q.put(("hide", None))

    def take_cancel(self) -> bool:
        """True once if the user pressed Esc since the last check."""
        if self._cancel.is_set():
            self._cancel.clear()
            return True
        return False

    @contextlib.contextmanager
    def injecting(self):
        """Mark a span where this process is synthesising input.

        Esc pressed by the agent itself must not count as the user cancelling,
        so the listener ignores key events while a span is open.
        """
        with self._inject_lock:
            self._injecting += 1
        try:
            yield
        finally:
            with self._inject_lock:
                self._injecting -= 1

    # ---- internals --------------------------------------------------------

    def _watch_escape(self) -> None:
        try:
            from pynput import keyboard
        except Exception:
            return  # no Esc support; the banner still works

        def on_press(key):
            try:
                if key != keyboard.Key.esc or self._injecting:
                    return
                if time.monotonic() - self._last_show > self.idle_seconds + 2:
                    return  # no banner on screen, so nothing to cancel
                self._cancel.set()
                self._q.put(("hide", None))
            except Exception:
                pass

        listener = keyboard.Listener(on_press=on_press)
        listener.daemon = True
        listener.start()

    def _run(self) -> None:
        import tkinter as tk
        from tkinter import font as tkfont

        root = tk.Tk()
        root.withdraw()
        root.overrideredirect(True)
        root.attributes("-topmost", True)

        text = f"{self.label} is using your computer   ·   Esc to cancel"
        f = tkfont.Font(family="Segoe UI", size=13)
        width = f.measure(text) + 48
        height = f.metrics("linespace") + 26

        canvas = tk.Canvas(root, width=width, height=height, highlightthickness=0, bg=BG)
        canvas.pack()
        _round_rect(canvas, 1, 1, width - 1, height - 1, 12, fill=BG, outline="")
        canvas.create_text(width / 2, height / 2, text=text, fill=FG, font=f)

        # Bottom centre, clear of the taskbar.
        root.update_idletasks()
        sw = root.winfo_screenwidth()
        sh = root.winfo_screenheight()
        x = (sw - width) // 2
        y = sh - height - 90
        root.geometry(f"{width}x{height}+{x}+{y}")

        self._exclude_from_capture(root)

        state = {"visible": False, "token": 0}

        def apply_show():
            state["token"] += 1
            token = state["token"]
            if not state["visible"]:
                root.deiconify()
                root.attributes("-topmost", True)
                state["visible"] = True
            root.after(self.idle_ms, lambda: auto_hide(token))

        def auto_hide(token):
            if token == state["token"] and state["visible"]:
                root.withdraw()
                state["visible"] = False

        def apply_hide():
            state["token"] += 1
            if state["visible"]:
                root.withdraw()
                state["visible"] = False

        def pump():
            try:
                while True:
                    action, _ = self._q.get_nowait()
                    if action == "show":
                        apply_show()
                    elif action == "hide":
                        apply_hide()
            except queue.Empty:
                pass
            root.after(50, pump)

        root.after(50, pump)
        self._ready.set()
        root.mainloop()

    @staticmethod
    def _exclude_from_capture(root) -> None:
        """Keep the banner out of screenshots (Win10 2004+). Best effort."""
        try:
            hwnd = root.winfo_id()
            user32 = ctypes.windll.user32
            for candidate in (hwnd, user32.GetParent(hwnd)):
                if candidate:
                    user32.SetWindowDisplayAffinity(candidate, WDA_EXCLUDEFROMCAPTURE)
        except Exception:
            pass
