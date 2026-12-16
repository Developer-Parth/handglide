"""The on-screen overlay: a click-through, topmost, per-pixel-alpha window.

It blits the very same buffer `overlay.render_overlay` produces, so the
picture a dry run shows on screen is the picture the PNG preview shows, and
the drawing code that is tested on any machine is the drawing code that
runs here. Nothing in this window accepts input: it is WS_EX_TRANSPARENT,
so clicks pass straight through to whatever is underneath.
"""
from __future__ import annotations

import ctypes
import queue
import sys
import threading
from ctypes import wintypes as w

from .frame import Frame

if sys.platform != "win32":
    raise ImportError("handglide.overlay_win is Windows-only")

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOPMOST = 0x00000008
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
WS_POPUP = 0x80000000
SW_SHOWNOACTIVATE = 4
ULW_ALPHA = 0x00000002
AC_SRC_OVER, AC_SRC_ALPHA = 0x00, 0x01
WM_DESTROY, WM_TIMER = 0x0002, 0x0113
COLOR_WINDOW = 5


class BLENDFUNCTION(ctypes.Structure):
    _fields_ = [("BlendOp", ctypes.c_ubyte), ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte), ("AlphaFormat", ctypes.c_ubyte)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", w.DWORD), ("biWidth", ctypes.c_long), ("biHeight", ctypes.c_long),
                ("biPlanes", w.WORD), ("biBitCount", w.WORD), ("biCompression", w.DWORD),
                ("biSizeImage", w.DWORD), ("biXPelsPerMeter", ctypes.c_long),
                ("biYPelsPerMeter", ctypes.c_long), ("biClrUsed", w.DWORD),
                ("biClrImportant", w.DWORD)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", w.DWORD * 3)]


class WNDCLASSW(ctypes.Structure):
    _fields_ = [("style", w.UINT), ("lpfnWndProc", ctypes.c_void_p),
                ("cbClsExtra", ctypes.c_int), ("cbWndExtra", ctypes.c_int),
                ("hInstance", w.HINSTANCE), ("hIcon", w.HICON),
                ("hCursor", w.HANDLE), ("hbrBackground", w.HBRUSH),
                ("lpszMenuName", w.LPCWSTR), ("lpszClassName", w.LPCWSTR)]


WNDPROC = ctypes.WINFUNCTYPE(ctypes.c_longlong, w.HWND, w.UINT, w.WPARAM, w.LPARAM)

UINT_PTR = ctypes.c_size_t
LRESULT = ctypes.c_ssize_t
TIMERPROC = ctypes.c_void_p

kernel32.GetModuleHandleW.restype = w.HMODULE
kernel32.GetModuleHandleW.argtypes = [w.LPCWSTR]

user32.RegisterClassW.restype = w.ATOM
user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]

user32.CreateWindowExW.restype = w.HWND
user32.CreateWindowExW.argtypes = [
    w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID,
]

user32.ShowWindow.restype = w.BOOL
user32.ShowWindow.argtypes = [w.HWND, ctypes.c_int]

user32.SetTimer.restype = UINT_PTR
user32.SetTimer.argtypes = [w.HWND, UINT_PTR, w.UINT, TIMERPROC]

user32.KillTimer.restype = w.BOOL
user32.KillTimer.argtypes = [w.HWND, UINT_PTR]

user32.PeekMessageW.restype = w.BOOL
user32.PeekMessageW.argtypes = [ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT, w.UINT]

user32.TranslateMessage.restype = w.BOOL
user32.TranslateMessage.argtypes = [ctypes.POINTER(w.MSG)]

user32.DispatchMessageW.restype = LRESULT
user32.DispatchMessageW.argtypes = [ctypes.POINTER(w.MSG)]

user32.DefWindowProcW.restype = LRESULT
user32.DefWindowProcW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]

user32.DestroyWindow.restype = w.BOOL
user32.DestroyWindow.argtypes = [w.HWND]

user32.PostQuitMessage.restype = None
user32.PostQuitMessage.argtypes = [ctypes.c_int]

user32.GetSysColorBrush.restype = w.HBRUSH
user32.GetSysColorBrush.argtypes = [ctypes.c_int]

user32.GetDC.restype = w.HDC
user32.GetDC.argtypes = [w.HWND]

user32.ReleaseDC.restype = ctypes.c_int
user32.ReleaseDC.argtypes = [w.HWND, w.HDC]

user32.UpdateLayeredWindow.restype = w.BOOL
user32.UpdateLayeredWindow.argtypes = [
    w.HWND, w.HDC, ctypes.POINTER(w.POINT), ctypes.POINTER(w.SIZE),
    w.HDC, ctypes.POINTER(w.POINT), w.DWORD,
    ctypes.POINTER(BLENDFUNCTION), w.DWORD,
]

gdi32.CreateCompatibleDC.restype = w.HDC
gdi32.CreateCompatibleDC.argtypes = [w.HDC]

gdi32.CreateDIBSection.restype = w.HBITMAP
gdi32.CreateDIBSection.argtypes = [
    w.HDC, ctypes.POINTER(BITMAPINFO), w.UINT,
    ctypes.POINTER(ctypes.c_void_p), w.HANDLE, w.DWORD,
]

gdi32.SelectObject.restype = w.HGDIOBJ
gdi32.SelectObject.argtypes = [w.HDC, w.HGDIOBJ]

gdi32.DeleteObject.restype = w.BOOL
gdi32.DeleteObject.argtypes = [w.HGDIOBJ]

gdi32.DeleteDC.restype = w.BOOL
gdi32.DeleteDC.argtypes = [w.HDC]


class WindowsOverlay:
    """Show marker frames over a monitor for a while, then disappear."""

    def __init__(self, origin=(0, 0), size=(0, 0), duration_s: float = 3.0) -> None:
        self.origin = origin
        self.size = size
        self.duration_s = duration_s
        self._queue = queue.Queue()
        self._thread = threading.Thread(target=self._run, name="handglide-overlay", daemon=True)
        self._hwnd = None
        self._ready = threading.Event()
        self._error = ""

    def start(self) -> "WindowsOverlay":
        self._thread.start()
        self._ready.wait(3.0)
        if self._error:
            raise RuntimeError(self._error)
        return self

    def show(self, frame: Frame) -> None:
        self._queue.put(frame)

    def close(self) -> None:
        self._queue.put(None)
        self._thread.join(timeout=2.0)

    # ---- window thread --------------------------------------------------
    def _run(self) -> None:
        try:
            hinst = kernel32.GetModuleHandleW(None)
            class_name = "handglide_overlay"
            self._wndproc_ref = WNDPROC(self._wndproc)
            wc = WNDCLASSW()
            wc.lpfnWndProc = ctypes.cast(self._wndproc_ref, ctypes.c_void_p)
            wc.hInstance = hinst
            wc.lpszClassName = class_name
            wc.hbrBackground = user32.GetSysColorBrush(COLOR_WINDOW)
            user32.RegisterClassW(ctypes.byref(wc))
            self._hwnd = user32.CreateWindowExW(
                WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOPMOST | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
                class_name, "handglide overlay", WS_POPUP,
                self.origin[0], self.origin[1], max(1, self.size[0]), max(1, self.size[1]),
                None, None, hinst, None,
            )
            if not self._hwnd:
                self._error = f"CreateWindowExW failed with {ctypes.get_last_error()}"
                return
            user32.ShowWindow(self._hwnd, SW_SHOWNOACTIVATE)
            self._ready.set()
            message = w.MSG()
            while True:
                try:
                    frame = self._queue.get(timeout=0.05)
                except queue.Empty:
                    frame = "idle"
                if frame is None:
                    break
                if frame != "idle":
                    self._blit(frame)
                    user32.SetTimer(self._hwnd, 1, int(self.duration_s * 1000), None)
                while user32.PeekMessageW(ctypes.byref(message), None, 0, 0, 1):
                    user32.TranslateMessage(ctypes.byref(message))
                    user32.DispatchMessageW(ctypes.byref(message))
        except Exception as exc:  # noqa: BLE001 - surface it to start()
            self._error = f"overlay window failed: {exc}"
        finally:
            self._ready.set()
            if self._hwnd:
                user32.DestroyWindow(self._hwnd)

    def _wndproc(self, hwnd, msg, wparam, lparam):
        if msg == WM_TIMER:
            user32.KillTimer(hwnd, 1)
            user32.ShowWindow(hwnd, 0)
            return 0
        if msg == WM_DESTROY:
            user32.PostQuitMessage(0)
            return 0
        return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

    def _blit(self, frame: Frame) -> None:
        screen = user32.GetDC(None)
        mem = gdi32.CreateCompatibleDC(screen)
        info = BITMAPINFO()
        info.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        info.bmiHeader.biWidth = frame.width
        info.bmiHeader.biHeight = -frame.height
        info.bmiHeader.biPlanes = 1
        info.bmiHeader.biBitCount = 32
        info.bmiHeader.biCompression = 0
        bits = ctypes.c_void_p()
        bitmap = gdi32.CreateDIBSection(screen, ctypes.byref(info), 0, ctypes.byref(bits), None, 0)
        if not bitmap or not bits:
            raise RuntimeError("CreateDIBSection failed")
        ctypes.memmove(bits, frame.bgra, len(frame.bgra))
        old = gdi32.SelectObject(mem, bitmap)
        blend = BLENDFUNCTION(AC_SRC_OVER, 0, 255, AC_SRC_ALPHA)
        point_dst = w.POINT(0, 0)
        point_src = w.POINT(0, 0)
        size = w.SIZE(frame.width, frame.height)
        user32.UpdateLayeredWindow(self._hwnd, screen, ctypes.byref(point_dst), ctypes.byref(size),
                                   mem, ctypes.byref(point_src), 0, ctypes.byref(blend), ULW_ALPHA)
        gdi32.SelectObject(mem, old)
        gdi32.DeleteObject(bitmap)
        gdi32.DeleteDC(mem)
        user32.ReleaseDC(None, screen)
