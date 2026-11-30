"""Local desktop-control MCP server for Windows, served over stdio."""

from __future__ import annotations

import ctypes
import io
import threading
import time
from functools import wraps
from typing import Literal

# Set DPI awareness before PyAutoGUI or Pillow touch the screen.
try:
    if not ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
except AttributeError:
    ctypes.windll.shcore.SetProcessDpiAwareness(2)

import pyautogui
from mcp.server.mcpserver import Image, MCPServer
from overlay import Overlay
from PIL import Image as PILImage

pyautogui.FAILSAFE = False  # A click at the screen corner is legitimate here.
pyautogui.PAUSE = 0.05

MAX_IMAGE_WIDTH = 1280
MAX_TEXT = 10_000
CANCELLED = "CANCELLED: the user pressed Esc. Stop desktop actions until the user asks to resume."

server = MCPServer(
    name="desktop",
    instructions=(
        "Start a new Windows desktop task with session(action='start'). "
        "Take a screenshot, do one action, then take another screenshot to verify. "
        "Click coordinates are pixels in the screenshot and the keyboard acts on the focused window. "
        "Call session(action='finish') when done. Stop immediately on CANCELLED."
    ),
)

_overlay: Overlay | None = None
_desktop_lock = threading.Lock()


def _serialized(tool):
    @wraps(tool)
    def run(*args, **kwargs):
        with _desktop_lock:
            return tool(*args, **kwargs)

    return run


def _indicator() -> Overlay:
    """Create the indicator on first use so listing tools leaves the desktop alone."""
    global _overlay
    if _overlay is None:
        _overlay = Overlay()
    return _overlay


@server.tool()
@_serialized
def session(action: Literal["start", "finish"]) -> str:
    """Start a new user-authorized desktop task, or release its control indicator.

    After CANCELLED, use start only when the user asks you to resume.
    """
    if action == "finish":
        if _overlay is not None:
            _overlay.finish()
        return "Desktop indicator released."
    active = _indicator().activate(pyautogui.position(), restart=True)
    return "Desktop indicator active. Take a screenshot first." if active else CANCELLED


def _image_size(width: int, height: int) -> tuple[int, int]:
    if width > MAX_IMAGE_WIDTH:
        return MAX_IMAGE_WIDTH, round(height * MAX_IMAGE_WIDTH / width)
    return width, height


@server.tool()
@_serialized
def screenshot(reason: str) -> list:
    """Capture the primary monitor as a PNG before and after each desktop action.

    Args:
        reason: One short sentence on why you are taking this screenshot.
    """
    if not _indicator().activate(pyautogui.position()):
        return [CANCELLED]

    shot = pyautogui.screenshot()
    dimensions = _image_size(*shot.size)
    if shot.size != dimensions:
        shot = shot.resize(dimensions, PILImage.Resampling.LANCZOS)
    shot = shot.convert("P", palette=PILImage.Palette.ADAPTIVE, colors=256)
    buf = io.BytesIO()
    shot.save(buf, format="PNG", optimize=True)
    width, height = dimensions
    return [
        f"Screenshot: {width}x{height} pixels. Click uses these coordinates from the top left.",
        Image(data=buf.getvalue(), format="png"),
    ]


@server.tool()
@_serialized
def click(x: int, y: int, button: str = "left", clicks: int = 1) -> str:
    """Click a point on the primary monitor using the latest screenshot coordinates.

    Args:
        x: Horizontal pixel in the screenshot, from the left edge.
        y: Vertical pixel in the screenshot, from the top edge.
        button: left, right, or middle.
        clicks: 1 for a single click, or 2 for a double-click.
    """
    width, height = pyautogui.size()
    image_width, image_height = _image_size(width, height)
    if not (0 <= x < image_width and 0 <= y < image_height):
        return f"ERROR: ({x},{y}) is outside the {image_width}x{image_height} screenshot."
    if button not in ("left", "right", "middle"):
        return "ERROR: button must be left, right, or middle."
    if clicks not in (1, 2):
        return "ERROR: clicks must be 1 or 2."

    indicator = _indicator()
    if not indicator.activate(pyautogui.position()):
        return CANCELLED
    px = min(width - 1, round(x * width / image_width))
    py = min(height - 1, round(y * height / image_height))
    indicator.move(px, py)
    for index in range(clicks):
        if index:
            time.sleep(0.08)
        if not indicator.continue_action():
            return CANCELLED
        pyautogui.click(x=px, y=py, button=button, _pause=False)
    if not indicator.continue_action():
        return CANCELLED
    return f"Clicked {button} at image ({x},{y}) x{clicks}. Take a screenshot to verify."


@server.tool()
@_serialized
def type_text(text: str, interval: float = 0.01) -> str:
    """Type keystrokes into a field you already focused. Max 10000 characters.

    Args:
        text: Text to type. Tabs and newlines send their corresponding keys.
        interval: Seconds between keystrokes, 0 to 0.5.
    """
    if not text:
        return "ERROR: text is empty."
    if len(text) > MAX_TEXT:
        return f"ERROR: text exceeds the {MAX_TEXT} character limit."
    if not (0 <= interval <= 0.5):
        return "ERROR: interval must be between 0 and 0.5."

    indicator = _indicator()
    if not indicator.activate(pyautogui.position()):
        return CANCELLED
    for done, character in enumerate(text):
        if not indicator.continue_action():
            return f"{CANCELLED} ({done} of {len(text)} keystrokes sent.)"
        pyautogui.write(character, interval=interval, _pause=False)
    if not indicator.continue_action():
        return CANCELLED
    return f"Typed {len(text)} characters. Take a screenshot to verify."


@server.tool()
@_serialized
def press_key(key: str, presses: int = 1) -> str:
    """Press a key or a plus-joined key combination in the focused window.

    Args:
        key: For example enter, tab, esc, down, f5, a, ctrl+a, or ctrl+shift+t.
        presses: 1 to 20 for a single key. Combinations require 1.
    """
    parts = [part.strip().lower() for part in key.split("+") if part.strip()]
    if not parts or any(part not in pyautogui.KEYBOARD_KEYS for part in parts):
        return "ERROR: enter a valid key name or combination."
    if not (1 <= presses <= 20) or (len(parts) > 1 and presses != 1):
        return "ERROR: use 1 to 20 presses for one key and 1 for a combination."

    indicator = _indicator()
    if not indicator.activate(pyautogui.position()):
        return CANCELLED
    if len(parts) > 1:
        held = []
        try:
            for part in parts:
                if not indicator.continue_action():
                    return CANCELLED
                held.append(part)
                pyautogui.keyDown(part)
        finally:
            for part in reversed(held):
                pyautogui.keyUp(part, _pause=False)
    else:
        for _ in range(presses):
            if not indicator.continue_action():
                return CANCELLED
            pyautogui.press(parts[0])
    if not indicator.continue_action():
        return CANCELLED
    return f"Pressed {'+'.join(parts)} x{presses}. Take a screenshot to verify."


if __name__ == "__main__":
    server.run("stdio")
