"""LAN-only Phase 1 host for the RemoteDesk prototype.

Run this script on the Windows computer whose desktop will be shared. It serves
client.html over HTTP and upgrades /ws to a WebSocket on the same port.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import ctypes
from ctypes import wintypes
from dataclasses import dataclass
from http import HTTPStatus
import ipaddress
import io
import json
from pathlib import Path
import socket
import time
from typing import Any

import mss
from PIL import Image
from websockets.asyncio.server import ServerConnection, serve
from websockets.datastructures import Headers
from websockets.http11 import Request, Response


ROOT = Path(__file__).resolve().parent
CLIENT_PAGE = ROOT / "client.html"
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


def send_mouse(flags: int, x: float = 0.0, y: float = 0.0, mouse_data: int = 0) -> None:
    """Send an absolute mouse event. x and y must be normalized 0..1."""
    x_absolute = round(max(0.0, min(1.0, x)) * 65535)
    y_absolute = round(max(0.0, min(1.0, y)) * 65535)
    event = INPUT(
        type=INPUT_MOUSE,
        mi=MOUSEINPUT(
            x_absolute,
            y_absolute,
            mouse_data & 0xFFFFFFFF,
            flags | MOUSEEVENTF_ABSOLUTE,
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


def private_or_loopback(address: object) -> bool:
    """Permit only RFC1918/ULA, link-local, and local clients in Phase 1."""
    if not isinstance(address, tuple) or not address:
        return False
    try:
        client_ip = ipaddress.ip_address(address[0])
    except ValueError:
        return False
    return client_ip.is_private or client_ip.is_loopback or client_ip.is_link_local


def local_ip() -> str:
    """Best-effort LAN address for the start-up hint; this sends no traffic."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
        try:
            probe.connect(("192.0.2.1", 1))
            return str(probe.getsockname()[0])
        except OSError:
            return "<PC の LAN IP>"


@dataclass
class ClientState:
    connection: ServerConnection
    streaming: bool = True


class RemoteDeskHost:
    def __init__(self, fps: float, max_width: int, jpeg_quality: int) -> None:
        self.frame_interval = 1 / fps
        self.max_width = max_width
        self.jpeg_quality = jpeg_quality
        self.client: ClientState | None = None
        self.frame_size = (0, 0)
        self.capture_error_reported = False
        self.running = True

    async def process_request(
        self, connection: ServerConnection, request: Request
    ) -> Response | None:
        if not private_or_loopback(connection.remote_address):
            return self.response(HTTPStatus.FORBIDDEN, b"LAN clients only\n", "text/plain")

        if request.headers.get("Upgrade", "").lower() == "websocket":
            return None
        if request.path == "/" or request.path == "/client.html":
            return self.response(HTTPStatus.OK, CLIENT_PAGE.read_bytes(), "text/html; charset=utf-8")
        if request.path == "/healthz":
            return self.response(HTTPStatus.OK, b"ok\n", "text/plain")
        return self.response(HTTPStatus.NOT_FOUND, b"Not found\n", "text/plain")

    @staticmethod
    def response(status: HTTPStatus, body: bytes, content_type: str) -> Response:
        return Response(
            status.value,
            status.phrase,
            Headers(
                [
                    ("Content-Type", content_type),
                    ("Content-Length", str(len(body))),
                    ("Cache-Control", "no-store"),
                    ("X-Content-Type-Options", "nosniff"),
                ]
            ),
            body,
        )

    async def websocket_handler(self, connection: ServerConnection) -> None:
        # One controller avoids conflicting input from two LAN browsers in this prototype.
        if self.client is not None:
            await connection.close(1013, "Another controller is connected")
            return

        self.client = ClientState(connection)
        try:
            width, height = self.get_screen_size()
            self.frame_size = (width, height)
            await connection.send(json.dumps({"type": "hello", "width": width, "height": height}))
            async for raw_message in connection:
                if isinstance(raw_message, str):
                    self.handle_control_message(raw_message)
        finally:
            if self.client is not None and self.client.connection is connection:
                self.client = None

    @staticmethod
    def get_screen_size() -> tuple[int, int]:
        with mss.MSS() as screenshots:
            monitor = screenshots.monitors[1]  # primary monitor; Phase 1 is single-display only
            return int(monitor["width"]), int(monitor["height"])

    def handle_control_message(self, raw_message: str) -> None:
        try:
            message: dict[str, Any] = json.loads(raw_message)
        except (json.JSONDecodeError, TypeError):
            return
        if not isinstance(message, dict):
            return

        message_type = message.get("type")
        if message_type == "stream" and self.client is not None:
            self.client.streaming = bool(message.get("enabled"))
            return

        if message_type in {"mouse_move", "mouse_down", "mouse_up"}:
            x, y = self.normalized_position(message)
            if x is None or y is None:
                return
            if message_type == "mouse_move":
                send_mouse(MOUSEEVENTF_MOVE, x, y)
                return
            flags = BUTTON_FLAGS.get(message.get("button"))
            if flags is not None:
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
                send_key(virtual_key, message_type == "key_up")

    @staticmethod
    def normalized_position(message: dict[str, Any]) -> tuple[float | None, float | None]:
        x, y = message.get("x"), message.get("y")
        if (
            not isinstance(x, (int, float))
            or isinstance(x, bool)
            or not isinstance(y, (int, float))
            or isinstance(y, bool)
        ):
            return None, None
        return max(0.0, min(1.0, float(x))), max(0.0, min(1.0, float(y)))

    def capture_jpeg(self, screenshots: mss.MSS) -> bytes:
        monitor = screenshots.monitors[1]
        shot = screenshots.grab(monitor)
        image = Image.frombytes("RGB", shot.size, shot.rgb)
        if image.width > self.max_width:
            height = round(image.height * self.max_width / image.width)
            image = image.resize((self.max_width, height), Image.Resampling.LANCZOS)
        output = io.BytesIO()
        image.save(output, format="JPEG", quality=self.jpeg_quality, optimize=False)
        return output.getvalue()

    async def stream_frames(self) -> None:
        with mss.MSS() as screenshots:
            while self.running:
                started = time.monotonic()
                client = self.client
                if client is not None and client.streaming and connection_is_open(client.connection):
                    try:
                        await client.connection.send(self.capture_jpeg(screenshots))
                        self.capture_error_reported = False
                    except Exception as error:
                        # The handler will remove a disconnected client. Do not stop the host.
                        if not self.capture_error_reported and connection_is_open(client.connection):
                            self.capture_error_reported = True
                            with contextlib.suppress(Exception):
                                await client.connection.send(
                                    json.dumps({"type": "capture_error", "message": str(error)})
                                )
                await asyncio.sleep(max(0, self.frame_interval - (time.monotonic() - started)))


def connection_is_open(connection: ServerConnection) -> bool:
    return connection.state.name == "OPEN"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="RemoteDesk Phase 1 LAN host")
    parser.add_argument("--bind", default="0.0.0.0", help="Address to listen on (default: all LAN adapters)")
    parser.add_argument("--port", default=8765, type=int, help="TCP port (default: 8765)")
    parser.add_argument("--fps", default=8.0, type=float, help="Frame rate, 5 to 10 (default: 8)")
    parser.add_argument("--max-width", default=1280, type=int, help="Maximum streamed image width (default: 1280)")
    parser.add_argument("--quality", default=60, type=int, help="JPEG quality, 1 to 95 (default: 60)")
    args = parser.parse_args()
    if not 5 <= args.fps <= 10:
        parser.error("--fps must be from 5 to 10 for Phase 1")
    if args.port not in range(1, 65536):
        parser.error("--port must be from 1 to 65535")
    if args.max_width < 320:
        parser.error("--max-width must be at least 320")
    if not 1 <= args.quality <= 95:
        parser.error("--quality must be from 1 to 95")
    return args


async def main() -> None:
    args = parse_args()
    host = RemoteDeskHost(args.fps, args.max_width, args.quality)
    print(f"RemoteDesk is ready: http://{local_ip()}:{args.port}/")
    print("Phase 1 security: private/LAN clients only; one controller at a time.")
    print("Press Ctrl+C to stop. UAC and the Windows sign-in screen cannot be controlled.")
    frame_task = asyncio.create_task(host.stream_frames())
    try:
        async with serve(
            host.websocket_handler,
            args.bind,
            args.port,
            process_request=host.process_request,
            compression=None,
            max_size=65_536,
            ping_interval=20,
            ping_timeout=20,
        ):
            await asyncio.Future()
    finally:
        host.running = False
        frame_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await frame_task


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nRemoteDesk stopped.")
