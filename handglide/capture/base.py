"""The capture interface plus backend selection."""
from __future__ import annotations

import sys
from typing import Protocol, runtime_checkable

from ..frame import Frame


class CaptureError(RuntimeError):
    pass


@runtime_checkable
class Capture(Protocol):
    name: str

    def grab(self) -> Frame:
        ...

    def describe(self) -> dict:
        ...

    def close(self) -> None:
        ...


def open_capture(backend: str = "auto", monitor: int = 0, desktop=None) -> Capture:
    """Open a capture backend.

    backend: auto | dxgi | gdi | sim
    auto prefers DXGI Desktop Duplication, falls back to GDI BitBlt, and on a
    non-Windows machine falls back to the simulated desktop.
    """
    backend = (backend or "auto").lower()
    if backend == "sim":
        from .sim import SimCapture

        return SimCapture(desktop)

    if sys.platform != "win32":
        if backend == "auto":
            from .sim import SimCapture

            return SimCapture(desktop)
        raise CaptureError(
            f"capture backend {backend!r} is Windows-only; this machine reports {sys.platform!r}"
        )

    errors = []
    order = ["dxgi", "gdi"] if backend == "auto" else [backend]
    for name in order:
        try:
            if name == "dxgi":
                from .dxgi import DxgiCapture

                return DxgiCapture(monitor=monitor)
            if name == "gdi":
                from .gdi import GdiCapture

                return GdiCapture(monitor=monitor)
        except Exception as exc:  # noqa: BLE001 - report and try the next backend
            errors.append(f"{name}: {exc}")
    raise CaptureError("no capture backend worked: " + "; ".join(errors))
