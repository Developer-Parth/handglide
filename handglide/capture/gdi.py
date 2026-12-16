"""GDI BitBlt capture: the plain fallback when Desktop Duplication fails.

Slower than DXGI (it copies through a device context instead of a GPU
texture) but it works on every Windows since XP, over RDP, on hybrid-GPU
laptops and when the DXGI duplication is refused.
"""
from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes as w

from ..frame import Frame

if sys.platform != "win32":
    raise ImportError("handglide.capture.gdi is Windows-only")

from .. import platform_win as pw

UINT_PTR = ctypes.c_size_t

pw.user32.GetDC.restype = w.HDC
pw.user32.GetDC.argtypes = [w.HWND]

pw.user32.ReleaseDC.restype = ctypes.c_int
pw.user32.ReleaseDC.argtypes = [w.HWND, w.HDC]

pw.gdi32.CreateCompatibleDC.restype = w.HDC
pw.gdi32.CreateCompatibleDC.argtypes = [w.HDC]

pw.gdi32.CreateCompatibleBitmap.restype = w.HBITMAP
pw.gdi32.CreateCompatibleBitmap.argtypes = [w.HDC, ctypes.c_int, ctypes.c_int]

pw.gdi32.SelectObject.restype = w.HGDIOBJ
pw.gdi32.SelectObject.argtypes = [w.HDC, w.HGDIOBJ]

pw.gdi32.BitBlt.restype = w.BOOL
pw.gdi32.BitBlt.argtypes = [
    w.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    w.HDC, ctypes.c_int, ctypes.c_int, w.DWORD,
]

pw.gdi32.GetDIBits.restype = ctypes.c_int
pw.gdi32.GetDIBits.argtypes = [
    w.HDC, w.HBITMAP, w.UINT, w.UINT, w.LPVOID,
    ctypes.POINTER(pw.BITMAPINFO), w.UINT,
]

pw.gdi32.DeleteObject.restype = w.BOOL
pw.gdi32.DeleteObject.argtypes = [w.HGDIOBJ]

pw.gdi32.DeleteDC.restype = w.BOOL
pw.gdi32.DeleteDC.argtypes = [w.HDC]


class GdiCapture:
    name = "gdi"

    def __init__(self, monitor: int = 0) -> None:
        self.pw = pw
        self.dpi_mode = pw.set_dpi_aware()
        self.x, self.y, self.width, self.height = pw.monitor_rect(monitor)
        self.monitor = monitor
        if self.width <= 0 or self.height <= 0:
            raise RuntimeError(f"monitor {monitor} reported an empty rect")
        self.screen_dc = pw.user32.GetDC(None)
        if not self.screen_dc:
            raise RuntimeError("GetDC failed")
        self.mem_dc = pw.gdi32.CreateCompatibleDC(self.screen_dc)
        self.bitmap = pw.gdi32.CreateCompatibleBitmap(self.screen_dc, self.width, self.height)
        if not self.mem_dc or not self.bitmap:
            raise RuntimeError("could not create the capture device context")
        pw.gdi32.SelectObject(self.mem_dc, self.bitmap)
        self._info = pw.BITMAPINFO()
        header = self._info.bmiHeader
        header.biSize = ctypes.sizeof(pw.BITMAPINFOHEADER)
        header.biWidth = self.width
        header.biHeight = -self.height  # negative: rows top-down, same as DXGI
        header.biPlanes = 1
        header.biBitCount = 32
        header.biCompression = 0  # BI_RGB
        self._buffer = ctypes.create_string_buffer(self.width * self.height * 4)

    def grab(self) -> Frame:
        pw = self.pw
        if not pw.gdi32.BitBlt(self.mem_dc, 0, 0, self.width, self.height,
                               self.screen_dc, self.x, self.y, pw.SRCCOPY):
            raise RuntimeError("BitBlt failed")
        copied = pw.gdi32.GetDIBits(self.mem_dc, self.bitmap, 0, self.height, self._buffer,
                                    ctypes.byref(self._info), pw.DIB_RGB_COLORS)
        if copied != self.height:
            raise RuntimeError(f"GetDIBits returned {copied} of {self.height} rows")
        return Frame(self.width, self.height, self._buffer.raw, time.monotonic())

    def describe(self) -> dict:
        return {
            "backend": self.name,
            "width": self.width,
            "height": self.height,
            "monitor": self.monitor,
            "origin": [self.x, self.y],
            "dpi_mode": self.dpi_mode,
        }

    def close(self) -> None:
        pw = self.pw
        try:
            pw.gdi32.DeleteObject(self.bitmap)
            pw.gdi32.DeleteDC(self.mem_dc)
            pw.user32.ReleaseDC(None, self.screen_dc)
        except Exception:  # noqa: BLE001 - closing must not raise
            pass
