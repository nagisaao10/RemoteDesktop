"""SendInput execution for RemoteDesk v3, ported from RemoteDesk-v1.

Control messages arrive as parsed JSON dicts. Mouse coordinates are
normalized 0..1; keys are named by KeyboardEvent.code.
"""

import ctypes
from ctypes import wintypes


WHEEL_DELTA = 120

# SendInput constants from WinUser.h.
INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_MIDDLEDOWN = 0x0020
MOUSEEVENTF_MIDDLEUP = 0x0040
MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSEEVENTF_ABSOLUTE = 0x8000
KEYEVENTF_KEYUP = 0x0002


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("input",)
    _fields_ = [("type", wintypes.DWORD), ("input", INPUT_UNION)]


SEND_INPUT = ctypes.windll.user32.SendInput
SEND_INPUT.argtypes = (wintypes.UINT, ctypes.POINTER(INPUT), ctypes.c_int)
SEND_INPUT.restype = wintypes.UINT


BUTTON_FLAGS = {
    "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
    "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
    "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
}

VK_BY_CODE = {
    "Backspace": 0x08,
    "Tab": 0x09,
    "Enter": 0x0D,
    "ShiftLeft": 0x10,
    "ShiftRight": 0x10,
    "ControlLeft": 0x11,
    "ControlRight": 0x11,
    "AltLeft": 0x12,
    "AltRight": 0x12,
    "Pause": 0x13,
    "CapsLock": 0x14,
    "Escape": 0x1B,
    "Space": 0x20,
    "PageUp": 0x21,
    "PageDown": 0x22,
    "End": 0x23,
    "Home": 0x24,
    "ArrowLeft": 0x25,
    "ArrowUp": 0x26,
    "ArrowRight": 0x27,
    "ArrowDown": 0x28,
    "PrintScreen": 0x2C,
    "Insert": 0x2D,
    "Delete": 0x2E,
    "MetaLeft": 0x5B,
    "MetaRight": 0x5C,
    "ContextMenu": 0x5D,
    "NumLock": 0x90,
    "ScrollLock": 0x91,
    "Semicolon": 0xBA,
    "Equal": 0xBB,
    "Comma": 0xBC,
    "Minus": 0xBD,
    "Period": 0xBE,
    "Slash": 0xBF,
    "Backquote": 0xC0,
    "BracketLeft": 0xDB,
    "Backslash": 0xDC,
    "BracketRight": 0xDD,
    "Quote": 0xDE,
    "NumpadMultiply": 0x6A,
    "NumpadAdd": 0x6B,
    "NumpadSubtract": 0x6D,
    "NumpadDecimal": 0x6E,
    "NumpadDivide": 0x6F,
}
for number in range(10):
    VK_BY_CODE[f"Digit{number}"] = ord(str(number))
    VK_BY_CODE[f"Numpad{number}"] = 0x60 + number
for letter in "ABCDEFGHIJKLMNOPQRSTUVWXYZ":
    VK_BY_CODE[f"Key{letter}"] = ord(letter)
for number in range(1, 25):
    VK_BY_CODE[f"F{number}"] = 0x6F + number


_pressed_keys = set()
_pressed_buttons = set()
_last_position = (0.0, 0.0)
_target = None
_virtual = None


def send_mouse(flags: int, x: float = 0.0, y: float = 0.0, mouse_data: int = 0) -> None:
    """Send an absolute mouse event. x and y must be normalized 0..1."""
    x = max(0.0, min(1.0, x))
    y = max(0.0, min(1.0, y))
    if _target is None:
        x_absolute = round(x * 65535)
        y_absolute = round(y * 65535)
        flags |= MOUSEEVENTF_ABSOLUTE
    else:
        tl, tt, tw, th = _target
        vl, vt, vw, vh = _virtual
        x_absolute = round(max(0.0, min(1.0, (tl + x * tw - vl) / vw)) * 65535)
        y_absolute = round(max(0.0, min(1.0, (tt + y * th - vt) / vh)) * 65535)
        flags |= MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK
    event = INPUT(
        type=INPUT_MOUSE,
        mi=MOUSEINPUT(
            x_absolute,
            y_absolute,
            mouse_data & 0xFFFFFFFF,
            flags,
            0,
            0,
        ),
    )
    SEND_INPUT(1, ctypes.byref(event), ctypes.sizeof(event))


def send_key(virtual_key: int, is_key_up: bool) -> None:
    event = INPUT(
        type=INPUT_KEYBOARD,
        ki=KEYBDINPUT(virtual_key, 0, KEYEVENTF_KEYUP if is_key_up else 0, 0, 0),
    )
    SEND_INPUT(1, ctypes.byref(event), ctypes.sizeof(event))


def release_all() -> None:
    """Release every key and mouse button currently held down."""
    for code in list(_pressed_keys):
        virtual_key = VK_BY_CODE.get(code)
        if virtual_key is not None:
            send_key(virtual_key, True)
    _pressed_keys.clear()
    x, y = _last_position
    for button in list(_pressed_buttons):
        flags = BUTTON_FLAGS.get(button)
        if flags is not None:
            send_mouse(flags[1], x, y)
    _pressed_buttons.clear()


def set_target(rect) -> None:
    """Aim mouse coordinates at one monitor rect (left, top, width, height).

    Pass None to return to the primary monitor only.
    """
    global _target, _virtual
    release_all()
    if rect is None:
        _target = None
        _virtual = None
        return
    user32 = ctypes.windll.user32
    _virtual = (
        user32.GetSystemMetrics(76),
        user32.GetSystemMetrics(77),
        user32.GetSystemMetrics(78),
        user32.GetSystemMetrics(79),
    )
    _target = rect


def _normalized_position(message: dict) -> tuple:
    x, y = message.get("x"), message.get("y")
    if (
        not isinstance(x, (int, float))
        or isinstance(x, bool)
        or not isinstance(y, (int, float))
        or isinstance(y, bool)
    ):
        return None, None
    return max(0.0, min(1.0, float(x))), max(0.0, min(1.0, float(y)))


def handle_message(message: dict) -> None:
    """Execute one input control message. Unknown types are ignored."""
    global _last_position
    if not isinstance(message, dict):
        return

    message_type = message.get("type")
    if message_type in {"mouse_move", "mouse_down", "mouse_up"}:
        x, y = _normalized_position(message)
        if x is None or y is None:
            return
        _last_position = (x, y)
        if message_type == "mouse_move":
            send_mouse(MOUSEEVENTF_MOVE, x, y)
            return
        flags = BUTTON_FLAGS.get(message.get("button"))
        if flags is not None:
            if message_type == "mouse_down":
                _pressed_buttons.add(message.get("button"))
            else:
                _pressed_buttons.discard(message.get("button"))
            send_mouse(flags[0] if message_type == "mouse_down" else flags[1], x, y)
        return

    if message_type == "wheel":
        delta = message.get("deltaY")
        if isinstance(delta, (int, float)) and not isinstance(delta, bool):
            # Browser wheel deltas are positive when scrolling down; Windows is inverse.
            windows_delta = max(-2400, min(2400, round(-delta * WHEEL_DELTA / 100)))
            if windows_delta:
                send_mouse(MOUSEEVENTF_WHEEL, mouse_data=windows_delta)
        return

    if message_type in {"key_down", "key_up"}:
        code = message.get("code")
        virtual_key = VK_BY_CODE.get(code) if isinstance(code, str) else None
        if virtual_key is not None:
            if message_type == "key_down":
                _pressed_keys.add(code)
            else:
                _pressed_keys.discard(code)
            send_key(virtual_key, message_type == "key_up")