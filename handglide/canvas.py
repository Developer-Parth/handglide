"""A tiny software canvas: filled rects, lines, circles and 3x5 text.

Used by the simulated desktop (so the whole loop can be exercised without
Windows) and by the plan renderer that draws where each action would land.
Pure stdlib, BGRA buffers, no image library.
"""
from __future__ import annotations

from typing import Optional, Tuple

from .frame import Frame

Color = Tuple[int, int, int]  # r, g, b


def bgra(color: Color) -> bytes:
    r, g, b = color
    return bytes((b & 0xFF, g & 0xFF, r & 0xFF, 0xFF))


# 3 wide, 5 tall glyphs. Lower-case input is folded to upper-case.
_FONT = {
    "A": ".#. #.# ### #.# #.#", "B": "##. #.# ##. #.# ##.", "C": ".## #.. #.. #.. .##",
    "D": "##. #.# #.# #.# ##.", "E": "### #.. ##. #.. ###", "F": "### #.. ##. #.. #..",
    "G": ".## #.. #.# #.# .##", "H": "#.# #.# ### #.# #.#", "I": "### .#. .#. .#. ###",
    "J": "..# ..# ..# #.# .#.", "K": "#.# #.# ##. #.# #.#", "L": "#.. #.. #.. #.. ###",
    "M": "#.# ### ### #.# #.#", "N": "#.# ##. ### .## #.#", "O": ".#. #.# #.# #.# .#.",
    "P": "##. #.# ##. #.. #..", "Q": ".#. #.# #.# .#. ..#", "R": "##. #.# ##. #.# #.#",
    "S": ".## #.. .#. ..# ##.", "T": "### .#. .#. .#. .#.", "U": "#.# #.# #.# #.# .#.",
    "V": "#.# #.# #.# .#. .#.", "W": "#.# #.# ### ### #.#", "X": "#.# #.# .#. #.# #.#",
    "Y": "#.# #.# .#. .#. .#.", "Z": "### ..# .#. #.. ###",
    "0": "### #.# #.# #.# ###", "1": ".#. ##. .#. .#. ###", "2": "##. ..# .#. #.. ###",
    "3": "##. ..# .#. ..# ##.", "4": "#.# #.# ### ..# ..#", "5": "### #.. ##. ..# ##.",
    "6": ".## #.. ### #.# .##", "7": "### ..# .#. .#. .#.", "8": ".#. #.# .#. #.# .#.",
    "9": "##. #.# .## ..# ##.",
    " ": "... ... ... ... ...", ".": "... ... ... ... .#.", ",": "... ... ... .#. #..",
    ":": "... .#. ... .#. ...", "-": "... ... ### ... ...", "+": "... .#. ### .#. ...",
    "/": "..# ..# .#. #.. #..", "(": ".#. #.. #.. #.. .#.", ")": ".#. ..# ..# ..# .#.",
    "!": ".#. .#. .#. ... .#.", "?": "##. ..# .#. ... .#.", "'": ".#. .#. ... ... ...",
    "%": "#.# ..# .#. #.. #.#", ">": "#.. .#. ..# .#. #..", "<": "..# .#. #.. .#. ..#",
    "=": "... ### ... ### ...", "[": "##. #.. #.. #.. ##.", "]": ".## ..# ..# ..# .##",
    "*": "#.# .#. #.# ... ...", "#": "#.# ### #.# ### #.#", "_": "... ... ... ... ###",
    "|": ".#. .#. .#. .#. .#.", "@": ".#. #.# ### #.. .##",
    '"': ".#. .#. ... ... ...", "$": "#.# ### #.# ### #.#",
    "&": ".#. #.# .#. #.# .##", ";": "... .#. ... .#. #..",
}


class Canvas:
    def __init__(self, width: int, height: int, fill: Optional[Color] = (0, 0, 0)):
        self.width = width
        self.height = height
        self.buf = bytearray(width * height * 4)
        if fill is not None:
            self.buf[:] = bgra(fill) * (width * height)

    @classmethod
    def from_frame(cls, frame: Frame) -> "Canvas":
        canvas = cls(frame.width, frame.height, fill=None)
        canvas.buf[:] = frame.bgra
        return canvas

    def to_frame(self, t: float = 0.0) -> Frame:
        return Frame(self.width, self.height, bytes(self.buf), t)

    def _put(self, x: int, y: int, color: bytes) -> None:
        if 0 <= x < self.width and 0 <= y < self.height:
            off = (y * self.width + x) * 4
            self.buf[off:off + 4] = color

    def fill_rect(self, x: int, y: int, w: int, h: int, color: Color) -> None:
        c = bgra(color)
        x0, y0 = max(0, x), max(0, y)
        x1, y1 = min(self.width, x + w), min(self.height, y + h)
        if x0 >= x1 or y0 >= y1:
            return
        row = c * (x1 - x0)
        for yy in range(y0, y1):
            off = (yy * self.width + x0) * 4
            self.buf[off:off + len(row)] = row

    def rect(self, x: int, y: int, w: int, h: int, color: Color, thickness: int = 2) -> None:
        self.fill_rect(x, y, w, thickness, color)
        self.fill_rect(x, y + h - thickness, w, thickness, color)
        self.fill_rect(x, y, thickness, h, color)
        self.fill_rect(x + w - thickness, y, thickness, h, color)

    def line(self, x0: int, y0: int, x1: int, y1: int, color: Color, thickness: int = 2) -> None:
        c = bgra(color)
        dx, dy = abs(x1 - x0), abs(y1 - y0)
        sx = 1 if x0 < x1 else -1
        sy = 1 if y0 < y1 else -1
        err = dx - dy
        half = max(1, thickness) // 2
        while True:
            for ox in range(-half, half + 1):
                for oy in range(-half, half + 1):
                    self._put(x0 + ox, y0 + oy, c)
            if x0 == x1 and y0 == y1:
                break
            e2 = 2 * err
            if e2 > -dy:
                err -= dy
                x0 += sx
            if e2 < dx:
                err += dx
                y0 += sy

    def circle(self, cx: int, cy: int, r: int, color: Color, thickness: int = 2) -> None:
        c = bgra(color)
        outer, inner = r, max(0, r - max(1, thickness))
        for dy in range(-outer, outer + 1):
            span = int((outer * outer - dy * dy) ** 0.5)
            inner_span = int((inner * inner - dy * dy) ** 0.5) if inner > 0 and abs(dy) < inner else -1
            y = cy + dy
            if inner_span >= 0:
                left = cx - span
                right = cx - inner_span
                for x in range(left, right + 1):
                    self._put(x, y, c)
                for x in range(cx + inner_span, cx + span + 1):
                    self._put(x, y, c)
            else:
                for x in range(cx - span, cx + span + 1):
                    self._put(x, y, c)

    def crosshair(self, x: int, y: int, size: int, color: Color, thickness: int = 2) -> None:
        self.line(x - size, y, x + size, y, color, thickness)
        self.line(x, y - size, x, y + size, color, thickness)

    def text(self, x: int, y: int, s: str, color: Color, scale: int = 2) -> None:
        c = bgra(color)
        pen = x
        for ch in s:
            glyph = _FONT.get(ch.upper(), _FONT["?"])
            rows = glyph.split(" ")
            for ry, row in enumerate(rows):
                for rx, bit in enumerate(row):
                    if bit == "#":
                        for sy in range(scale):
                            for sx in range(scale):
                                self._put(pen + rx * scale + sx, y + ry * scale + sy, c)
            pen += 4 * scale

    @staticmethod
    def text_width(s: str, scale: int = 2) -> int:
        return len(s) * 4 * scale
