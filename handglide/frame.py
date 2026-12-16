"""Frame buffers, fast pixel comparison, and a stdlib-only PNG writer.

A frame is BGRA, 4 bytes per pixel, rows top-down, exactly what a Windows
Desktop Duplication staging texture hands back after the row pitch is
stripped. Everything here is pure stdlib so the loop can be tested on a
machine that is not Windows.
"""
from __future__ import annotations

import array
import struct
import zlib
from dataclasses import dataclass
from typing import List, Optional, Tuple

Rect = Tuple[int, int, int, int]  # x, y, width, height


def clamp_rect(rect: Rect, width: int, height: int) -> Rect:
    """Intersect a rectangle with the frame, keeping it inside."""
    x, y, w, h = (int(v) for v in rect)
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(width, x + w), min(height, y + h)
    return (x0, y0, max(0, x1 - x0), max(0, y1 - y0))


@dataclass(frozen=True)
class Frame:
    width: int
    height: int
    bgra: bytes
    t: float = 0.0

    def __post_init__(self) -> None:
        if self.width <= 0 or self.height <= 0:
            raise ValueError("frame size must be positive")
        want = self.width * self.height * 4
        if len(self.bgra) != want:
            raise ValueError(f"frame buffer is {len(self.bgra)} bytes, expected {want}")

    @property
    def rect(self) -> Rect:
        return (0, 0, self.width, self.height)

    def region(self, rect: Rect) -> bytes:
        """Copy the pixels of one rectangle out as a packed BGRA buffer."""
        x, y, w, h = clamp_rect(rect, self.width, self.height)
        if w == 0 or h == 0:
            return b""
        out = bytearray(w * h * 4)
        stride = self.width * 4
        row_len = w * 4
        for i in range(h):
            src = (y + i) * stride + x * 4
            out[i * row_len:(i + 1) * row_len] = self.bgra[src:src + row_len]
        return bytes(out)


def _changed_pixels(a: bytes, b: bytes) -> Tuple[int, int]:
    """Count differing 32-bit pixels between two equal-length BGRA buffers.

    The XOR runs on Python big ints and the zero count on an array, so both
    steps are C speed: a 1920x1080 frame compares in a few milliseconds
    instead of the second a per-pixel Python loop would take.
    """
    n = len(a)
    if n != len(b) or n % 4:
        raise ValueError("buffers must match and be 4-byte aligned")
    if n == 0:
        return 0, 0
    if a == b:
        return 0, n // 4  # memcmp fast path: most frames in a settle loop are identical
    x = int.from_bytes(a, "little") ^ int.from_bytes(b, "little")
    arr = array.array("I")
    arr.frombytes(x.to_bytes(n, "little"))
    total = len(arr)
    return total - arr.count(0), total


def change_ratio(a: Frame, b: Frame, rect: Optional[Rect] = None) -> float:
    """Fraction of pixels that differ inside rect (whole frame when None)."""
    if (a.width, a.height) != (b.width, b.height):
        raise ValueError("frames have different sizes")
    if rect is None:
        changed, total = _changed_pixels(a.bgra, b.bgra)
    else:
        changed, total = _changed_pixels(a.region(rect), b.region(rect))
    return changed / total if total else 0.0


def change_blocks(a: Frame, b: Frame, grid: int = 16) -> List[Tuple[int, int, float]]:
    """Per-cell change ratios on a grid x grid map, for 'where did it change'."""
    cells = []
    cw = max(1, a.width // grid)
    ch = max(1, a.height // grid)
    for gy in range(0, a.height, ch):
        for gx in range(0, a.width, cw):
            ratio = change_ratio(a, b, (gx, gy, min(cw, a.width - gx), min(ch, a.height - gy)))
            if ratio > 0:
                cells.append((gx // cw, gy // ch, ratio))
    return cells


def blank(width: int, height: int, bgra_color: bytes = b"\x00\x00\x00\xff") -> Frame:
    return Frame(width, height, bgra_color * (width * height))


def write_png(frame: Frame, path: str) -> str:
    """Write a BGRA frame as an 8-bit RGBA PNG."""
    n = frame.width * frame.height
    rgba = bytearray(n * 4)
    src = frame.bgra
    rgba[0::4] = src[2::4]
    rgba[1::4] = src[1::4]
    rgba[2::4] = src[0::4]
    rgba[3::4] = b"\xff" * n
    stride = frame.width * 4
    raw = bytearray()
    for y in range(frame.height):
        raw.append(0)  # filter: none
        raw += rgba[y * stride:(y + 1) * stride]

    def chunk(tag: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data))
            + tag
            + data
            + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
        )

    ihdr = struct.pack(">IIBBBBB", frame.width, frame.height, 8, 6, 0, 0, 0)
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", ihdr)
        + chunk(b"IDAT", zlib.compress(bytes(raw), 6))
        + chunk(b"IEND", b"")
    )
    with open(path, "wb") as fh:
        fh.write(png)
    return path
