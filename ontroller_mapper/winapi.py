"""Small Win32 helpers shared by the engine, the GUI and the probe (ctypes only)."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# --- prototypes -------------------------------------------------------------
user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
user32.GetCursorPos.restype = wt.BOOL
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.SetCursorPos.restype = wt.BOOL
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.GetForegroundWindow.restype = wt.HWND
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.MapVirtualKeyW.argtypes = [wt.UINT, wt.UINT]
user32.MapVirtualKeyW.restype = wt.UINT

kernel32.GetCurrentProcess.restype = wt.HANDLE
kernel32.GetCurrentThread.restype = wt.HANDLE
kernel32.SetPriorityClass.argtypes = [wt.HANDLE, wt.DWORD]
kernel32.SetPriorityClass.restype = wt.BOOL
kernel32.SetThreadPriority.argtypes = [wt.HANDLE, ctypes.c_int]
kernel32.SetThreadPriority.restype = wt.BOOL
kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.OpenProcess.restype = wt.HANDLE
kernel32.CloseHandle.argtypes = [wt.HANDLE]
kernel32.CloseHandle.restype = wt.BOOL
kernel32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
kernel32.QueryFullProcessImageNameW.restype = wt.BOOL

SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN = 76, 77
SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 78, 79
SM_CXSCREEN, SM_CYSCREEN = 0, 1

HIGH_PRIORITY_CLASS = 0x00000080
THREAD_PRIORITY_HIGHEST = 2
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

MAPVK_VK_TO_VSC_EX = 4


def set_dpi_aware() -> str:
    """Make this process per-monitor DPI aware so every coordinate is a physical pixel.

    Must run before any window is created. Returns which API succeeded.
    """
    try:
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 == (HANDLE)-4
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return "per-monitor-v2"
    except AttributeError:
        pass
    try:
        if ctypes.WinDLL("shcore").SetProcessDpiAwareness(2) == 0:
            return "per-monitor"
    except (AttributeError, OSError):
        pass
    user32.SetProcessDPIAware()
    return "system"


def cursor_pos() -> tuple[int, int]:
    pt = wt.POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return pt.x, pt.y


def virtual_screen() -> tuple[int, int, int, int]:
    """(left, top, width, height) of the whole virtual desktop in physical pixels."""
    return (
        user32.GetSystemMetrics(SM_XVIRTUALSCREEN),
        user32.GetSystemMetrics(SM_YVIRTUALSCREEN),
        user32.GetSystemMetrics(SM_CXVIRTUALSCREEN),
        user32.GetSystemMetrics(SM_CYVIRTUALSCREEN),
    )


def primary_screen() -> tuple[int, int]:
    return user32.GetSystemMetrics(SM_CXSCREEN), user32.GetSystemMetrics(SM_CYSCREEN)


def raise_priority() -> None:
    """High process priority + highest thread priority for the calling thread."""
    kernel32.SetPriorityClass(kernel32.GetCurrentProcess(), HIGH_PRIORITY_CLASS)
    kernel32.SetThreadPriority(kernel32.GetCurrentThread(), THREAD_PRIORITY_HIGHEST)


def process_name(pid: int) -> str:
    h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return ""
    try:
        size = wt.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
            return os.path.basename(buf.value)
        return ""
    finally:
        kernel32.CloseHandle(h)


def foreground_window() -> int:
    return user32.GetForegroundWindow() or 0


def window_process_name(hwnd: int) -> str:
    if not hwnd:
        return ""
    pid = wt.DWORD(0)
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return process_name(pid.value) if pid.value else ""


# Keys whose scan code needs the E0 (extended) prefix. MapVirtualKey does not report
# it for these on every system, and without it Left/Up/... arrive as numpad 4/8/...
EXTENDED_VKS = {
    0x21, 0x22, 0x23, 0x24,  # PageUp PageDown End Home
    0x25, 0x26, 0x27, 0x28,  # Left Up Right Down
    0x2C, 0x2D, 0x2E,        # PrintScreen Insert Delete
    0x5B, 0x5C, 0x5D,        # LWin RWin Apps
    0x6F, 0x90,              # Numpad / , NumLock
    0xA3, 0xA5,              # RCtrl RAlt
}
# Tk keysyms of the same keys (for profiles saved before the vk was stored)
EXTENDED_KEYSYMS = {"Prior", "Next", "End", "Home", "Left", "Up", "Right", "Down", "Print", "Insert",
                    "Delete", "Win_L", "Win_R", "App", "KP_Divide", "Num_Lock", "Control_R", "Alt_R"}


def vk_to_scan(vk: int) -> tuple[int, bool]:
    """Scan code and extended flag for a virtual-key code (current keyboard layout)."""
    sc = user32.MapVirtualKeyW(vk, MAPVK_VK_TO_VSC_EX)
    return sc & 0xFF, (sc >> 8) in (0xE0, 0xE1) or vk in EXTENDED_VKS
