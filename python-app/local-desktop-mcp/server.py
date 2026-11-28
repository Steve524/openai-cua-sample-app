"""Local desktop-control MCP server (stdio) for Windows.

Four named tools: screenshot, click, type_text, press_key.

Screenshots and click coordinates share one coordinate system: the screenshot
image, origin at its top-left. Images are downscaled to MAX_IMAGE_WIDTH before
they leave the process, and click() maps those coordinates back to the physical
screen. The process is made per-monitor DPI aware at startup so PIL's grab and
pyautogui's mouse agree even when display scaling is not 100%.

Run: python server.py   (speaks MCP over stdin/stdout; not meant for a terminal)
"""

from __future__ import annotations

import contextlib
import ctypes
import io
import sys
import threading

# --- DPI awareness must be set before pyautogui/PIL touch the screen --------
try:
    ctypes.windll.user32.SetProcessDpiAwarenessContext(-4)  # PER_MONITOR_AWARE_V2
except Exception:
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PER_MONITOR_DPI_AWARE
    except Exception:
        pass

import pyautogui
from mcp.server.mcpserver import Image, MCPServer
from PIL import Image as PILImage

pyautogui.FAILSAFE = False  # a click at the screen corner is legitimate here
pyautogui.PAUSE = 0.05      # let Windows settle between synthetic events

server = MCPServer(
    name="desktop",
    instructions=(
        "Controls the mouse, keyboard and screen of the local Windows desktop. "
        "screenshot returns the primary monitor as a downscaled PNG plus its pixel "
        "size; click x/y are in that same screenshot coordinate system and are "
        "mapped to the physical screen for you, so a point read off a screenshot "
        "can be clicked directly. Always take a screenshot first, then act, then "
        "take another screenshot to confirm the result. Tools act on whatever "
        "window currently has focus."
    ),
)

MAX_TEXT = 10_000
# Screenshots are downscaled to this width before leaving the process. Big PNGs
# are slow to move and cost a lot of image tokens; the model then works in image
# coordinates and click() maps them back to physical pixels.
MAX_IMAGE_WIDTH = 1280

# Characters typed between Esc checks. Long typing is the only action that can
# run for more than a moment, so it is the only one that needs slicing.
TYPE_CHUNK = 80

CANCELLED = (
    "CANCELLED: the user pressed Esc and took back control. Stop acting on the "
    "desktop and ask what they want next. Do not retry the same action."
)


class _NoOverlay:
    """Stand-in when Tk/pynput are unavailable; the tools still work."""

    def show(self) -> None: ...
    def hide(self) -> None: ...
    def take_cancel(self) -> bool: return False
    def injecting(self): return contextlib.nullcontext()


_overlay = None
_overlay_lock = threading.Lock()


def _banner():
    """Lazily create the banner: a health-check spawn should not open a window."""
    global _overlay
    if _overlay is None:
        with _overlay_lock:
            if _overlay is None:
                try:
                    from overlay import Overlay
                    _overlay = Overlay()
                except Exception as exc:  # never let the banner break the tools
                    print(f"cua overlay unavailable: {exc}", file=sys.stderr)
                    _overlay = _NoOverlay()
    return _overlay


def _check_cancel() -> str | None:
    """Show the banner, then report a pending Esc."""
    banner = _banner()
    banner.show()
    return CANCELLED if banner.take_cancel() else None


def _screen_size() -> tuple[int, int]:
    w, h = pyautogui.size()
    return int(w), int(h)


def _grab() -> tuple[bytes, tuple[int, int], tuple[int, int]]:
    """Return (png bytes, image size, physical screen size)."""
    shot = pyautogui.screenshot()
    if not isinstance(shot, PILImage.Image):  # pyautogui returns PIL on Windows
        shot = PILImage.frombytes("RGB", shot.size, shot.rgb)
    full = shot.size
    if shot.width > MAX_IMAGE_WIDTH:
        height = round(shot.height * MAX_IMAGE_WIDTH / shot.width)
        shot = shot.resize((MAX_IMAGE_WIDTH, height), PILImage.LANCZOS)
    # Screenshots are flat colour, so a 256-colour palette stays perfectly
    # legible while cutting the PNG roughly in half. Small payloads matter:
    # a big tool result is slow to move and costs a lot of image tokens.
    shot = shot.convert("P", palette=PILImage.ADAPTIVE, colors=256)
    buf = io.BytesIO()
    shot.save(buf, format="PNG", optimize=True)
    return buf.getvalue(), shot.size, full


def _image_size(full: tuple[int, int]) -> tuple[int, int]:
    w, h = full
    if w > MAX_IMAGE_WIDTH:
        return MAX_IMAGE_WIDTH, round(h * MAX_IMAGE_WIDTH / w)
    return w, h


def _to_physical(x: int, y: int) -> tuple[int, int]:
    """Map a coordinate read off a screenshot to physical screen pixels."""
    full = _screen_size()
    img = _image_size(full)
    return round(x * full[0] / img[0]), round(y * full[1] / img[1])


@server.tool()
def screenshot(reason: str) -> list:
    """Capture the primary monitor and return it as a PNG image.

    Use this before every action to see the current state, and after every
    action to confirm it worked. The image is downscaled for transport; the
    text part reports the image size, and click() takes coordinates in that
    same image space.

    Args:
        reason: One short sentence on why you are taking this screenshot.
    """
    _banner().show()
    raw, (w, h), (fw, fh) = _grab()
    note = (
        f"Screenshot image: {w}x{h} pixels, origin (0,0) at top-left. "
        f"Click x/y use these same {w}x{h} image coordinates; the tool maps them to the "
        f"{fw}x{fh} physical screen."
    )
    if reason:
        note += f" Reason: {reason}"
    return [note, Image(data=raw, format="png")]


@server.tool()
def click(x: int, y: int, button: str = "left", clicks: int = 1) -> str:
    """Click a point on the primary monitor.

    Args:
        x: Horizontal position in the screenshot image, 0 = left edge.
        y: Vertical position in the screenshot image, 0 = top edge.
        button: "left", "right", or "middle".
        clicks: Number of clicks, 1 or 2 (2 = double-click).

    Coordinates are in the same space as the image `screenshot` returns, and are
    mapped to the physical screen for you.
    """
    img_w, img_h = _image_size(_screen_size())
    if not (0 <= x < img_w and 0 <= y < img_h):
        return f"ERROR: ({x},{y}) is outside the screenshot ({img_w}x{img_h}). Take a screenshot and use coordinates inside it."
    if button not in ("left", "right", "middle"):
        return f'ERROR: button must be "left", "right" or "middle", got {button!r}.'
    if clicks not in (1, 2):
        return f"ERROR: clicks must be 1 or 2, got {clicks}."
    stopped = _check_cancel()
    if stopped:
        return stopped
    px, py = _to_physical(x, y)
    banner = _banner()
    with banner.injecting():
        pyautogui.click(x=px, y=py, button=button, clicks=clicks, interval=0.08)
    return f"Clicked {button} at image ({x},{y}) = screen ({px},{py}) x{clicks}. Take a screenshot to verify."


@server.tool()
def type_text(text: str, interval: float = 0.01) -> str:
    """Type text into the window that currently has focus.

    Args:
        text: The text to type. Newlines and tabs are supported. Max 10000 characters.
        interval: Seconds between keystrokes, 0 to 0.5.

    This sends real keystrokes, so click the target field first. Nothing is
    submitted; pressing Enter is a separate press_key call.
    """
    if not text:
        return "ERROR: text is empty."
    if len(text) > MAX_TEXT:
        return f"ERROR: text is {len(text)} characters; the limit is {MAX_TEXT}."
    if not (0 <= interval <= 0.5):
        return f"ERROR: interval must be between 0 and 0.5, got {interval}."
    banner = _banner()
    done = 0
    while done < len(text):
        banner.show()
        if banner.take_cancel():
            return CANCELLED if not done else f"{CANCELLED} ({done} of {len(text)} characters were typed.)"
        with banner.injecting():
            pyautogui.typewrite(text[done:done + TYPE_CHUNK], interval=interval)
        done += TYPE_CHUNK
    return f"Typed {len(text)} characters. Take a screenshot to verify."


@server.tool()
def press_key(key: str, presses: int = 1) -> str:
    """Press a key, or a key combination.

    Args:
        key: A key name such as "enter", "tab", "esc", "backspace", "delete",
            "up", "down", "left", "right", "home", "end", "space", "f1".."f12",
            a single character such as "a", or a "+"-joined combination such as
            "ctrl+a", "ctrl+shift+t" or "alt+f4".
        presses: How many times to press it, 1 to 20. Not allowed for combinations.
    """
    valid = set(pyautogui.KEYBOARD_KEYS)
    parts = [p.strip().lower() for p in key.split("+") if p.strip()]
    if not parts:
        return "ERROR: key is empty."
    bad = [p for p in parts if p not in valid]
    if bad:
        return f"ERROR: {bad[0]!r} is not a valid key name. Valid examples: enter, tab, esc, ctrl, shift, alt, space, f5, a."
    if not (1 <= presses <= 20):
        return f"ERROR: presses must be between 1 and 20, got {presses}."
    if len(parts) > 1:
        if presses != 1:
            return "ERROR: presses is only supported for a single key, not a combination."
        stopped = _check_cancel()
        if stopped:
            return stopped
        with _banner().injecting():
            pyautogui.hotkey(*parts, interval=0.05)
        return f"Pressed {'+'.join(parts)}. Take a screenshot to verify."
    stopped = _check_cancel()
    if stopped:
        return stopped
    with _banner().injecting():
        pyautogui.press(parts[0], presses=presses, interval=0.05)
    return f"Pressed {parts[0]} x{presses}. Take a screenshot to verify."


if __name__ == "__main__":
    try:
        server.run("stdio")
    except Exception as exc:  # keep stdio clean: report on stderr only
        print(f"desktop MCP server failed: {exc}", file=sys.stderr)
        raise
