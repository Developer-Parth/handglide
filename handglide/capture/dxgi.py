"""DXGI Desktop Duplication capture (Windows 8+).

This is the fast path: the desktop compositor hands over a GPU texture per
changed frame, so a 1080p grab costs one copy instead of a full BitBlt.

The COM calls go through raw vtables. Every slot number below is written out
with the interface it belongs to, because a wrong slot does not fail loudly,
it calls a different method. Sources for the ordering: the d3d11.h
declaration order as published in vtable dumps and in the go-mswin/d3d11
slot table (ID3D11DeviceContext: Map 14, Unmap 15, CopyResource 47;
ID3D11Device: CreateTexture2D 5), and the dxgi1_2 idl order for
IDXGIOutputDuplication. `handglide selftest --backend dxgi` is the check that
these slots are right on the machine it runs on.
"""
from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes as w

from ..frame import Frame

if sys.platform != "win32":
    raise ImportError("handglide.capture.dxgi is Windows-only")


class DxgiError(RuntimeError):
    pass


class DxgiAccessLost(DxgiError):
    pass


# ---- COM plumbing -------------------------------------------------------
class GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_ulong), ("Data2", ctypes.c_ushort),
                ("Data3", ctypes.c_ushort), ("Data4", ctypes.c_ubyte * 8)]


def _guid(text: str) -> GUID:
    text = text.strip("{}")
    parts = text.split("-")
    data4 = bytes.fromhex(parts[3] + parts[4])
    return GUID(int(parts[0], 16), int(parts[1], 16), int(parts[2], 16),
                (ctypes.c_ubyte * 8)(*data4))


IID_IDXGIDevice = _guid("54ec77fa-1377-44e6-8c32-88fd5f44c84c")
IID_IDXGIOutput1 = _guid("00cddea8-939b-4b83-a340-a685226666cc")
IID_ID3D11Texture2D = _guid("6f15aaf2-d208-4e89-9ab4-489535d34f9c")
IID_IDXGIResource = _guid("035f3ab4-482e-4e50-b41f-8a7f8bd8960b")

# IUnknown / IDXGIObject slots shared by every DXGI interface
SLOT_QUERY_INTERFACE = 0
SLOT_RELEASE = 2
SLOT_GET_PARENT = 6
# IDXGIDevice (inherits IDXGIObject)
SLOT_IDXGIDEVICE_GET_ADAPTER = 7
# IDXGIAdapter (inherits IDXGIObject)
SLOT_IDXGIADAPTER_ENUM_OUTPUTS = 7
# IDXGIOutput (inherits IDXGIObject)
SLOT_IDXGIOUTPUT_GET_DESC = 7
# IDXGIOutput1 adds DuplicateOutput after IDXGIOutput's 12 methods (7..18)
SLOT_IDXGIOUTPUT1_DUPLICATE_OUTPUT = 19
# IDXGIOutputDuplication (inherits IDXGIObject)
SLOT_DUPL_GET_DESC = 7
SLOT_DUPL_ACQUIRE_NEXT_FRAME = 8
SLOT_DUPL_RELEASE_FRAME = 11
# IDXGIResource (inherits IDXGIObject)
# ID3D11Device (inherits IUnknown only)
SLOT_DEVICE_CREATE_TEXTURE2D = 5
# ID3D11Texture2D: IUnknown(0-2), ID3D11DeviceChild(3-6), ID3D11Resource(7-9)
SLOT_TEXTURE2D_GET_DESC = 10
# ID3D11DeviceContext: IUnknown(0-2), ID3D11DeviceChild(3-6)
SLOT_CONTEXT_MAP = 14
SLOT_CONTEXT_UNMAP = 15
SLOT_CONTEXT_COPY_RESOURCE = 47

D3D_DRIVER_TYPE_HARDWARE = 1
D3D11_CREATE_DEVICE_BGRA_SUPPORT = 0x20
D3D11_SDK_VERSION = 7
D3D_FEATURE_LEVEL_11_0 = 0xB000
D3D11_USAGE_STAGING = 3
D3D11_CPU_ACCESS_READ = 0x10000
D3D11_MAP_READ = 4
DXGI_ERROR_WAIT_TIMEOUT = 0x887A0027
DXGI_ERROR_ACCESS_LOST = 0x887A0026
DXGI_MODE_ROTATION_IDENTITY = 1


class DXGI_RATIONAL(ctypes.Structure):
    _fields_ = [("Numerator", ctypes.c_uint), ("Denominator", ctypes.c_uint)]


class DXGI_MODE_DESC(ctypes.Structure):
    _fields_ = [("Width", ctypes.c_uint), ("Height", ctypes.c_uint),
                ("RefreshRate", DXGI_RATIONAL), ("Format", ctypes.c_uint),
                ("ScanlineOrdering", ctypes.c_uint), ("Scaling", ctypes.c_uint)]


class DXGI_OUTDUPL_DESC(ctypes.Structure):
    _fields_ = [("ModeDesc", DXGI_MODE_DESC), ("Rotation", ctypes.c_uint),
                ("DesktopImageInSystemMemory", w.BOOL)]


class DXGI_OUTDUPL_POINTER_POSITION(ctypes.Structure):
    _fields_ = [("Position", w.POINT), ("Visible", w.BOOL)]


class DXGI_OUTDUPL_FRAME_INFO(ctypes.Structure):
    _fields_ = [
        ("LastPresentTime", ctypes.c_longlong),
        ("LastMouseUpdateTime", ctypes.c_longlong),
        ("AccumulatedFrames", ctypes.c_uint),
        ("RectsCoalesced", w.BOOL),
        ("ProtectedContentMaskedOut", w.BOOL),
        ("PointerPosition", DXGI_OUTDUPL_POINTER_POSITION),
        ("TotalMetadataBufferSize", ctypes.c_uint),
        ("PointerShapeBufferSize", ctypes.c_uint),
    ]


class DXGI_SAMPLE_DESC(ctypes.Structure):
    _fields_ = [("Count", ctypes.c_uint), ("Quality", ctypes.c_uint)]


class D3D11_TEXTURE2D_DESC(ctypes.Structure):
    _fields_ = [
        ("Width", ctypes.c_uint), ("Height", ctypes.c_uint),
        ("MipLevels", ctypes.c_uint), ("ArraySize", ctypes.c_uint),
        ("Format", ctypes.c_uint), ("SampleDesc", DXGI_SAMPLE_DESC),
        ("Usage", ctypes.c_uint), ("BindFlags", ctypes.c_uint),
        ("CPUAccessFlags", ctypes.c_uint), ("MiscFlags", ctypes.c_uint),
    ]


class D3D11_MAPPED_SUBRESOURCE(ctypes.Structure):
    _fields_ = [("pData", ctypes.c_void_p), ("RowPitch", ctypes.c_uint),
                ("DepthPitch", ctypes.c_uint)]


def _vtable(ptr: int) -> ctypes.POINTER(ctypes.c_void_p):
    return ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p)))[0]


def _call(ptr, slot: int, restype, argtypes, *args):
    """Call vtbl[slot] on a COM pointer, with this as the first argument."""
    if not ptr:
        raise DxgiError(f"null COM pointer for slot {slot}")
    address = _vtable(ptr)[slot]
    if not address:
        raise DxgiError(f"empty vtable slot {slot}")
    function = ctypes.WINFUNCTYPE(restype, *argtypes)(address)
    return function(ptr, *args)


def _release(ptr) -> None:
    if ptr:
        try:
            _call(ptr, SLOT_RELEASE, ctypes.c_ulong, [])
        except Exception:  # noqa: BLE001 - release must never raise
            pass


def _query_interface(ptr, iid: GUID):
    out = ctypes.c_void_p()
    hr = _call(ptr, SLOT_QUERY_INTERFACE, ctypes.c_long,
               [ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)],
               ctypes.byref(iid), ctypes.byref(out))
    if hr < 0 or not out.value:
        raise DxgiError(f"QueryInterface failed with 0x{hr & 0xFFFFFFFF:08X}")
    return out


class DXGI_OUTPUT_DESC(ctypes.Structure):
    _fields_ = [("DeviceName", w.WCHAR * 32), ("DesktopCoordinates", w.RECT),
                ("AttachedToDesktop", w.BOOL), ("Rotation", ctypes.c_uint),
                ("Monitor", w.HMONITOR)]


class DxgiCapture:
    name = "dxgi"

    def __init__(self, monitor: int = 0, acquire_timeout_ms: int = 120) -> None:
        from .. import platform_win as pw

        self.pw = pw
        self.dpi_mode = pw.set_dpi_aware()
        self.monitor = monitor
        self.acquire_timeout_ms = acquire_timeout_ms
        self._last: Frame | None = None
        self._reinit_count = 0
        self.device = None
        self.context = None
        self.duplication = None
        self.staging = None
        self.width = 0
        self.height = 0
        self.output_rect = (0, 0, 0, 0)
        self._open()

    # ---- setup ----------------------------------------------------------
    def _open(self) -> None:
        d3d11 = ctypes.WinDLL("d3d11")
        device = ctypes.c_void_p()
        context = ctypes.c_void_p()
        level = ctypes.c_int()
        levels = (ctypes.c_uint * 1)(D3D_FEATURE_LEVEL_11_0)
        hr = d3d11.D3D11CreateDevice(
            None, D3D_DRIVER_TYPE_HARDWARE, None, D3D11_CREATE_DEVICE_BGRA_SUPPORT,
            levels, 1, D3D11_SDK_VERSION,
            ctypes.byref(device), ctypes.byref(level), ctypes.byref(context),
        )
        if hr < 0 or not device.value:
            raise DxgiError(f"D3D11CreateDevice failed with 0x{hr & 0xFFFFFFFF:08X}")
        self.device, self.context = device, context

        dxgi_device = _query_interface(device, IID_IDXGIDevice)
        adapter = ctypes.c_void_p()
        try:
            hr = _call(dxgi_device, SLOT_IDXGIDEVICE_GET_ADAPTER, ctypes.c_long,
                       [ctypes.POINTER(ctypes.c_void_p)], ctypes.byref(adapter))
            if hr < 0 or not adapter.value:
                raise DxgiError(f"GetAdapter failed with 0x{hr & 0xFFFFFFFF:08X}")
        finally:
            _release(dxgi_device)

        target = self.pw.monitor_rect(self.monitor)
        output = self._find_output(adapter, target)
        _release(adapter)
        if not output:
            raise DxgiError(f"no DXGI output matches monitor {self.monitor} at {target}")

        output1 = _query_interface(output, IID_IDXGIOutput1)
        _release(output)
        duplication = ctypes.c_void_p()
        try:
            hr = _call(output1, SLOT_IDXGIOUTPUT1_DUPLICATE_OUTPUT, ctypes.c_long,
                       [ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)],
                       device, ctypes.byref(duplication))
        finally:
            _release(output1)
        if hr < 0 or not duplication.value:
            raise DxgiError(f"DuplicateOutput failed with 0x{hr & 0xFFFFFFFF:08X} "
                            "(another capture may already own this output)")
        self.duplication = duplication

        desc = DXGI_OUTDUPL_DESC()
        _call(duplication, SLOT_DUPL_GET_DESC, None, [ctypes.POINTER(DXGI_OUTDUPL_DESC)],
              ctypes.byref(desc))
        if desc.Rotation != DXGI_MODE_ROTATION_IDENTITY:
            raise DxgiError("this display is rotated; the DXGI backend does not rotate frames, "
                            "use --backend gdi")
        self.width = desc.ModeDesc.Width
        self.height = desc.ModeDesc.Height
        self.output_rect = target
        self.format = desc.ModeDesc.Format

    def _find_output(self, adapter, target):
        for index in range(8):
            output = ctypes.c_void_p()
            hr = _call(adapter, SLOT_IDXGIADAPTER_ENUM_OUTPUTS, ctypes.c_long,
                       [ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p)],
                       index, ctypes.byref(output))
            if hr < 0 or not output.value:
                return None
            desc = DXGI_OUTPUT_DESC()
            _call(output, SLOT_IDXGIOUTPUT_GET_DESC, ctypes.c_long,
                  [ctypes.POINTER(DXGI_OUTPUT_DESC)], ctypes.byref(desc))
            rect = desc.DesktopCoordinates
            got = (rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top)
            if got == tuple(target):
                return output
            _release(output)
        return None

    # ---- capture --------------------------------------------------------
    def grab(self) -> Frame:
        if not self.duplication:
            self._open()
        info = DXGI_OUTDUPL_FRAME_INFO()
        resource = ctypes.c_void_p()
        hr = _call(self.duplication, SLOT_DUPL_ACQUIRE_NEXT_FRAME, ctypes.c_long,
                   [ctypes.c_uint, ctypes.POINTER(DXGI_OUTDUPL_FRAME_INFO),
                    ctypes.POINTER(ctypes.c_void_p)],
                   self.acquire_timeout_ms, ctypes.byref(info), ctypes.byref(resource))
        if hr == DXGI_ERROR_WAIT_TIMEOUT:
            if self._last is not None:
                return Frame(self._last.width, self._last.height, self._last.bgra, time.monotonic())
            raise DxgiError("no frame arrived within the acquire timeout")
        if hr == DXGI_ERROR_ACCESS_LOST:
            self._close_com()
            raise DxgiAccessLost("the duplication was lost (resolution change, secure desktop, "
                                 "or a driver reset)")
        if hr < 0 or not resource.value:
            raise DxgiError(f"AcquireNextFrame failed with 0x{hr & 0xFFFFFFFF:08X}")
        try:
            frame = self._copy_out(resource)
        finally:
            _release(resource)
            _call(self.duplication, SLOT_DUPL_RELEASE_FRAME, ctypes.c_long, [])
        self._last = frame
        return frame

    def _copy_out(self, resource) -> Frame:
        texture = _query_interface(resource, IID_ID3D11Texture2D)
        try:
            desc = D3D11_TEXTURE2D_DESC()
            _call(texture, SLOT_TEXTURE2D_GET_DESC, None,
                  [ctypes.POINTER(D3D11_TEXTURE2D_DESC)], ctypes.byref(desc))
            if self.staging is None or desc.Width != self.width or desc.Height != self.height:
                self._make_staging(desc)
            _call(self.context, SLOT_CONTEXT_COPY_RESOURCE, None,
                  [ctypes.c_void_p, ctypes.c_void_p], self.staging, texture)
            mapped = D3D11_MAPPED_SUBRESOURCE()
            hr = _call(self.context, SLOT_CONTEXT_MAP, ctypes.c_long,
                       [ctypes.c_void_p, ctypes.c_uint, ctypes.c_uint, ctypes.c_uint,
                        ctypes.POINTER(D3D11_MAPPED_SUBRESOURCE)],
                       self.staging, 0, D3D11_MAP_READ, 0, ctypes.byref(mapped))
            if hr < 0 or not mapped.pData:
                raise DxgiError(f"Map failed with 0x{hr & 0xFFFFFFFF:08X}")
            try:
                width, height = self.width, self.height
                row_bytes = width * 4
                pitch = mapped.RowPitch
                buffer = bytearray(row_bytes * height)
                if pitch == row_bytes:
                    ctypes.memmove((ctypes.c_char * len(buffer)).from_buffer(buffer),
                                   mapped.pData, len(buffer))
                else:
                    for y in range(height):
                        ctypes.memmove(
                            (ctypes.c_char * row_bytes).from_buffer(buffer, y * row_bytes),
                            mapped.pData + y * pitch, row_bytes)
            finally:
                _call(self.context, SLOT_CONTEXT_UNMAP, None,
                      [ctypes.c_void_p, ctypes.c_uint], self.staging, 0)
        finally:
            _release(texture)
        return Frame(width, height, bytes(buffer), time.monotonic())

    def _make_staging(self, desc: D3D11_TEXTURE2D_DESC) -> None:
        _release(self.staging)
        staging_desc = D3D11_TEXTURE2D_DESC(
            Width=desc.Width, Height=desc.Height, MipLevels=1, ArraySize=1,
            Format=desc.Format, SampleDesc=DXGI_SAMPLE_DESC(1, 0),
            Usage=D3D11_USAGE_STAGING, BindFlags=0, CPUAccessFlags=D3D11_CPU_ACCESS_READ,
            MiscFlags=0,
        )
        staging = ctypes.c_void_p()
        hr = _call(self.device, SLOT_DEVICE_CREATE_TEXTURE2D, ctypes.c_long,
                   [ctypes.POINTER(D3D11_TEXTURE2D_DESC), ctypes.c_void_p,
                    ctypes.POINTER(ctypes.c_void_p)],
                   ctypes.byref(staging_desc), None, ctypes.byref(staging))
        if hr < 0 or not staging.value:
            raise DxgiError(f"CreateTexture2D for the staging texture failed with 0x{hr & 0xFFFFFFFF:08X}")
        self.staging = staging

    def describe(self) -> dict:
        return {
            "backend": self.name,
            "width": self.width,
            "height": self.height,
            "monitor": self.monitor,
            "origin": [self.output_rect[0], self.output_rect[1]],
            "dpi_mode": self.dpi_mode,
            "note": "DXGI Desktop Duplication; frames carry no mouse cursor",
        }

    def _close_com(self) -> None:
        _release(self.staging)
        self.staging = None
        if self.duplication:
            _release(self.duplication)
            self.duplication = None

    def close(self) -> None:
        self._close_com()
        _release(self.context)
        _release(self.device)
        self.context = None
        self.device = None
