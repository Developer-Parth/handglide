"""Windows plumbing shared by the capture, executor and overlay backends.

Nothing here runs on a non-Windows machine; the modules that need it import
it lazily so the rest of handglide stays testable anywhere.
"""
from __future__ import annotations

import ctypes
import sys
import threading
import time
from ctypes import wintypes as w
from typing import Dict, List, Optional, Tuple

if sys.platform != "win32":
    raise ImportError("handglide.platform_win is Windows-only")

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

MONITORINFOF_PRIMARY = 0x1
SM_XVIRTUALSCREEN, SM_YVIRTUALSCREEN, SM_CXVIRTUALSCREEN, SM_CYVIRTUALSCREEN = 76, 77, 78, 79
SRCCOPY = 0x00CC0020
DIB_RGB_COLORS = 0


class RECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_long), ("top", ctypes.c_long),
                ("right", ctypes.c_long), ("bottom", ctypes.c_long)]


class MONITORINFOEXW(ctypes.Structure):
    _fields_ = [("cbSize", w.DWORD), ("rcMonitor", RECT), ("rcWork", RECT),
                ("dwFlags", w.DWORD), ("szDevice", w.WCHAR * 32)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", w.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
        ("biPlanes", w.WORD), ("biBitCount", w.WORD), ("biCompression", w.DWORD),
        ("biSizeImage", w.DWORD), ("biXPelsPerMeter", ctypes.c_long),
        ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", w.DWORD), ("biClrImportant", w.DWORD),
    ]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", w.DWORD * 3)]


_MONITOR_CALLBACK = ctypes.WINFUNCTYPE(ctypes.c_int, w.HMONITOR, w.HDC, ctypes.POINTER(RECT), w.LPARAM)

UINT_PTR = ctypes.c_size_t
LRESULT = ctypes.c_ssize_t

user32.SetProcessDpiAwarenessContext.restype = w.BOOL
user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]

user32.SetProcessDPIAware.restype = w.BOOL
user32.SetProcessDPIAware.argtypes = []

user32.GetSystemMetrics.restype = ctypes.c_int
user32.GetSystemMetrics.argtypes = [ctypes.c_int]

user32.EnumDisplayMonitors.restype = w.BOOL
user32.EnumDisplayMonitors.argtypes = [w.HDC, ctypes.POINTER(RECT), _MONITOR_CALLBACK, w.LPARAM]

user32.GetMonitorInfoW.restype = w.BOOL
user32.GetMonitorInfoW.argtypes = [w.HMONITOR, ctypes.POINTER(MONITORINFOEXW)]

user32.GetForegroundWindow.restype = w.HWND
user32.GetForegroundWindow.argtypes = []

user32.GetWindowRect.restype = w.BOOL
user32.GetWindowRect.argtypes = [w.HWND, ctypes.POINTER(RECT)]

user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextLengthW.argtypes = [w.HWND]

user32.GetWindowTextW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]

user32.VkKeyScanW.restype = ctypes.c_short
user32.VkKeyScanW.argtypes = [w.WORD]

user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]


def set_dpi_aware() -> str:
    """Make every coordinate handglide sees a physical pixel.

    Per-monitor-v2 first (Windows 10 1703+), then the system-wide call, then
    nothing: the first one that succeeds wins, and the return value says
    which mode is in force so a run can report it.
    """
    try:
        context = ctypes.c_void_p(-4)  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
        if user32.SetProcessDpiAwarenessContext(context):
            return "per-monitor-v2"
    except (AttributeError, OSError):
        pass
    try:
        shcore = ctypes.WinDLL("shcore")
        if shcore.SetProcessDpiAwareness(2) == 0:  # PROCESS_PER_MONITOR_DPI_AWARE
            return "per-monitor"
    except (AttributeError, OSError):
        pass
    try:
        if user32.SetProcessDPIAware():
            return "system"
    except (AttributeError, OSError):
        pass
    return "unaware"


def virtual_screen() -> Tuple[int, int, int, int]:
    return (
        user32.GetSystemMetrics(SM_XVIRTUALSCREEN),
        user32.GetSystemMetrics(SM_YVIRTUALSCREEN),
        user32.GetSystemMetrics(SM_CXVIRTUALSCREEN),
        user32.GetSystemMetrics(SM_CYVIRTUALSCREEN),
    )



def monitors() -> List[Dict[str, object]]:
    found: List[Dict[str, object]] = []

    def callback(hmonitor, _hdc, _rect, _data):
        info = MONITORINFOEXW()
        info.cbSize = ctypes.sizeof(MONITORINFOEXW)
        if user32.GetMonitorInfoW(hmonitor, ctypes.byref(info)):
            found.append({
                "handle": hmonitor,
                "rect": (info.rcMonitor.left, info.rcMonitor.top,
                         info.rcMonitor.right - info.rcMonitor.left,
                         info.rcMonitor.bottom - info.rcMonitor.top),
                "work": (info.rcWork.left, info.rcWork.top,
                         info.rcWork.right - info.rcWork.left, info.rcWork.bottom - info.rcWork.top),
                "primary": bool(info.dwFlags & MONITORINFOF_PRIMARY),
                "device": info.szDevice,
            })
        return 1

    user32.EnumDisplayMonitors(None, None, _MONITOR_CALLBACK(callback), 0)
    return found


def monitor_rect(index: int = 0) -> Tuple[int, int, int, int]:
    found = monitors()
    if not found:
        x, y, wid, hei = virtual_screen()
        return (x, y, wid, hei)
    if index >= len(found):
        raise IndexError(f"monitor {index} does not exist; {len(found)} monitor(s) attached")
    return tuple(found[index]["rect"])  # type: ignore[return-value]


def foreground_window() -> int:
    return user32.GetForegroundWindow()


def window_rect(hwnd: int) -> Optional[Tuple[int, int, int, int]]:
    rect = RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return None
    return (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)


def window_title(hwnd: int) -> str:
    length = user32.GetWindowTextLengthW(hwnd)
    buffer = ctypes.create_unicode_buffer(length + 1)
    user32.GetWindowTextW(hwnd, buffer, length + 1)
    return buffer.value


VK: Dict[str, int] = {
    "enter": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B, "space": 0x20,
    "backspace": 0x08, "delete": 0x2E, "insert": 0x2D, "home": 0x24, "end": 0x23,
    "pageup": 0x21, "pagedown": 0x22, "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "ctrl": 0x11, "control": 0x11, "alt": 0x12, "shift": 0x10, "win": 0x5B, "meta": 0x5B,
    "capslock": 0x14, "printscreen": 0x2C, "pause": 0x13, "menu": 0x5D,
    "plus": 0xBB, "minus": 0xBD,
}
VK.update({f"f{i}": 0x6F + i for i in range(1, 25)})


def key_code(name: str) -> int:
    if name in VK:
        return VK[name]
    if len(name) == 1:
        scan = user32.VkKeyScanW(ord(name))
        if scan == -1:
            raise ValueError(f"key {name!r} has no virtual-key code")
        return scan & 0xFF
    raise ValueError(f"unknown key {name!r}")


class StopKeyWatcher:
    """Poll the stop key and set an event the moment it goes down.

    F12 alone, or Ctrl+Alt+F12, stops a run. The executor checks the event
    before every single input event, so a stop lands mid-action.
    """

    name = "f12"

    def __init__(self, poll_s: float = 0.02) -> None:
        self.event = threading.Event()
        self.poll_s = poll_s
        self._thread: Optional[threading.Thread] = None
        self._running = False

    def start(self) -> "StopKeyWatcher":
        self._running = True
        self._thread = threading.Thread(target=self._loop, name="handglide-stopkey", daemon=True)
        self._thread.start()
        return self

    def _loop(self) -> None:
        while self._running and not self.event.is_set():
            if user32.GetAsyncKeyState(VK["f12"]) & 0x8000:
                self.event.set()
                return
            time.sleep(self.poll_s)

    def stop(self) -> None:
        self._running = False
