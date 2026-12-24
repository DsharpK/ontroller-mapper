"""Keyboard / mouse injection with SendInput (batched, preallocated)."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt

from .. import winapi

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_SCANCODE = 0x0008

MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_ABSOLUTE = 0x8000
MOUSEEVENTF_VIRTUALDESK = 0x4000
MOUSE_BUTTON_FLAGS = {
    # name: (down flag, up flag, mouseData)
    "left": (0x0002, 0x0004, 0),
    "right": (0x0008, 0x0010, 0),
    "middle": (0x0020, 0x0040, 0),
    "x1": (0x0080, 0x0100, 1),
    "x2": (0x0080, 0x0100, 2),
}


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD), ("dwFlags", wt.DWORD),
                ("time", wt.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wt.WORD), ("wScan", wt.WORD), ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", wt.DWORD), ("wParamL", wt.WORD), ("wParamH", wt.WORD)]


class _U(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _anonymous_ = ("u",)
    _fields_ = [("type", wt.DWORD), ("u", _U)]


winapi.user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
winapi.user32.SendInput.restype = wt.UINT

# Tag carried in dwExtraInfo so tests / hooks can recognise our own events.
EXTRA_TAG = 0x4F4E5452  # 'ONTR'


class Injector:
    """Collects events for one packet and sends them in a single SendInput call."""

    MAX = 32

    def __init__(self):
        self._buf = (INPUT * self.MAX)()
        self._n = 0
        self._size = ctypes.sizeof(INPUT)
        self.vx = self.vy = 0
        self.vw = self.vh = 1
        self.refresh_screen()

    def refresh_screen(self) -> None:
        self.vx, self.vy, self.vw, self.vh = winapi.virtual_screen()

    def _next(self) -> INPUT:
        if self._n >= self.MAX:
            self.flush()
        e = self._buf[self._n]
        self._n += 1
        return e

    def key(self, scan: int, ext: bool, down: bool) -> None:
        e = self._next()
        e.type = INPUT_KEYBOARD
        e.ki.wVk = 0
        e.ki.wScan = scan
        e.ki.dwFlags = KEYEVENTF_SCANCODE | (KEYEVENTF_EXTENDEDKEY if ext else 0) | (0 if down else KEYEVENTF_KEYUP)
        e.ki.time = 0
        e.ki.dwExtraInfo = EXTRA_TAG

    def mouse_button(self, name: str, down: bool) -> None:
        fd, fu, data = MOUSE_BUTTON_FLAGS[name]
        e = self._next()
        e.type = INPUT_MOUSE
        e.mi.dx = e.mi.dy = 0
        e.mi.mouseData = data
        e.mi.dwFlags = fd if down else fu
        e.mi.time = 0
        e.mi.dwExtraInfo = EXTRA_TAG

    def normalized(self, x: int, y: int) -> tuple[int, int]:
        """Pixel -> 0..65535 virtual-desktop coordinate that lands exactly on (x, y)."""
        # Windows maps n -> floor(n * w / 65536); the ceiling below hits the exact pixel.
        nx = ((x - self.vx) * 65536 + self.vw - 1) // self.vw
        ny = ((y - self.vy) * 65536 + self.vh - 1) // self.vh
        return min(max(nx, 0), 65535), min(max(ny, 0), 65535)

    def move_abs(self, x: int, y: int) -> None:
        nx, ny = self.normalized(x, y)
        e = self._next()
        e.type = INPUT_MOUSE
        e.mi.dx, e.mi.dy = nx, ny
        e.mi.mouseData = 0
        e.mi.dwFlags = MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK
        e.mi.time = 0
        e.mi.dwExtraInfo = EXTRA_TAG

    def flush(self) -> int:
        n = self._n
        if n:
            self._n = 0
            return winapi.user32.SendInput(n, self._buf, self._size)
        return 0
