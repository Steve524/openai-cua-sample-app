"""Non-activating Windows desktop indicator and physical Esc cancellation."""

from __future__ import annotations

import ctypes
import math
import os
import threading
import time
from ctypes import wintypes

POINTER_SHAPE = ((0, 0), (5, 24), (10, 17), (16, 23), (20, 19), (14, 13), (23, 11))


class Overlay:
    def __init__(self):
        self.label = os.environ.get("CUA_AGENT_LABEL") or "OpenCode"
        try:
            seconds = float(os.environ.get("CUA_BANNER_SECONDS", "60"))
        except ValueError:
            seconds = 60
        self.idle_seconds = max(2, seconds) if math.isfinite(seconds) else 60
        self._lock = threading.Lock()
        self._ready = threading.Event()
        self._shown = threading.Event()
        self._deadline = 0.0
        self._cancelled = False
        self._pointer = (0, 0)
        self._error = None
        threading.Thread(target=self._run, name="cua-overlay", daemon=True).start()
        if not self._ready.wait(5) or self._error:
            raise RuntimeError("Could not start the desktop indicator") from self._error

        from pynput import keyboard

        def physical_key(_message, data):
            # LLKHF_INJECTED distinguishes the agent's Esc from a physical Esc,
            # including when both arrive during a long typing action.
            return not data.flags & 0x10

        def on_press(key):
            if key == keyboard.Key.esc:
                with self._lock:
                    if time.monotonic() < self._deadline:
                        self._cancelled = True
                        self._deadline = 0

        self._listener = keyboard.Listener(on_press=on_press, win32_event_filter=physical_key)
        self._listener.start()
        self._listener.wait()

    def activate(self, pointer: tuple[int, int], *, restart: bool = False) -> bool:
        """Show before acting. A physical Esc stays latched until an explicit restart."""
        with self._lock:
            if restart:
                self._cancelled = False
            if self._cancelled:
                return False
            if restart or time.monotonic() >= self._deadline:
                self._pointer = pointer
            self._deadline = time.monotonic() + self.idle_seconds
        if self._shown.wait(2) and not self._error:
            return self.continue_action()
        with self._lock:
            self._deadline = 0
            if self._cancelled:
                return False
        raise RuntimeError("Could not show the desktop indicator") from self._error

    def continue_action(self) -> bool:
        with self._lock:
            if self._cancelled:
                return False
            self._deadline = time.monotonic() + self.idle_seconds
            return True

    def move(self, x: int, y: int) -> None:
        with self._lock:
            self._pointer = (x, y)

    def finish(self) -> None:
        with self._lock:
            self._deadline = 0

    def _run(self) -> None:
        import tkinter as tk

        try:
            self._show_window(tk)
        except (OSError, tk.TclError) as exc:
            self._error = exc
            self._ready.set()

    def _show_window(self, tk) -> None:
        root = tk.Tk()
        root.withdraw()
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        transparent = "#010203"
        root.attributes("-transparentcolor", transparent)

        screen_size = (root.winfo_screenwidth(), root.winfo_screenheight())
        canvas = tk.Canvas(root, highlightthickness=0, bg=transparent)
        canvas.pack(fill="both", expand=True)
        canvas.create_rectangle(1, 1, 1, 1, outline="#ffd340", width=3, tags="border")
        canvas.create_rectangle(0, 0, 0, 0, fill="#172638", outline="", tags="label-bg")
        canvas.create_text(
            0, 0, text=f"{self.label} is using your computer  |  Esc to stop",
            fill="white", font=("Segoe UI", 11), tags="label",
        )
        canvas.create_polygon(0, 0, fill="#2898ff", outline="white", width=2, tags="pointer")
        root.geometry(f"{screen_size[0]}x{screen_size[1]}+0+0")
        root.update_idletasks()

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
        user32.GetAncestor.restype = wintypes.HWND
        user32.GetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int)
        user32.GetWindowLongW.restype = ctypes.c_long
        user32.SetWindowLongW.argtypes = (wintypes.HWND, ctypes.c_int, ctypes.c_long)
        user32.SetWindowLongW.restype = ctypes.c_long
        user32.SetWindowDisplayAffinity.argtypes = (wintypes.HWND, wintypes.DWORD)
        user32.SetWindowDisplayAffinity.restype = wintypes.BOOL

        hwnd = user32.GetAncestor(root.winfo_id(), 2)  # GA_ROOT gets Tk's top-level wrapper.
        exstyle = -20
        flags = 0x08000000 | 0x20 | 0x80  # WS_EX_NOACTIVATE | TRANSPARENT | TOOLWINDOW
        ctypes.set_last_error(0)
        previous_style = user32.SetWindowLongW(hwnd, exstyle, user32.GetWindowLongW(hwnd, exstyle) | flags)
        if not previous_style and ctypes.get_last_error():
            raise ctypes.WinError(ctypes.get_last_error())
        if not user32.SetWindowDisplayAffinity(hwnd, 0x11):  # WDA_EXCLUDEFROMCAPTURE
            raise ctypes.WinError(ctypes.get_last_error())

        def pump():
            nonlocal screen_size
            with self._lock:
                visible = time.monotonic() < self._deadline
                x, y = self._pointer
            if visible:
                width, height = root.winfo_screenwidth(), root.winfo_screenheight()
                if screen_size != (width, height):
                    screen_size = (width, height)
                    root.geometry(f"{width}x{height}+0+0")
                canvas.coords("border", 1, 1, width - 2, height - 2)
                canvas.coords("label", width / 2, height - 38)
                left, top, right, bottom = canvas.bbox("label")
                canvas.coords("label-bg", left - 12, top - 6, right + 12, bottom + 6)
                x_direction = -1 if x > width - 25 else 1
                y_direction = -1 if y > height - 26 else 1
                pointer = [(x + dx * x_direction, y + dy * y_direction) for dx, dy in POINTER_SHAPE]
                canvas.coords("pointer", *[coordinate for point in pointer for coordinate in point])
                if not self._shown.is_set():
                    root.deiconify()
                    root.update_idletasks()
                    self._shown.set()
            elif self._shown.is_set():
                root.withdraw()
                self._shown.clear()
            root.after(20, pump)

        root.after(0, pump)
        self._ready.set()
        root.mainloop()
