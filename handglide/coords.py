"""One coordinate space for capture and input.

A captured frame's pixels start at (0, 0) at the top-left of the monitor that
was captured. The screen's pixels start at (0, 0) at the top-left of the
virtual desktop, which is only the same thing when the captured monitor is the
primary one sitting at the origin. These helpers are the single place that
conversion happens, so the capture side and the input side cannot drift apart:
the executor asks the capture for its origin instead of assuming zero.

Kept free of ctypes so the mapping is testable on any machine.
"""
from __future__ import annotations

from typing import Tuple

Point = Tuple[int, int]
Rect = Tuple[int, int, int, int]  # x, y, width, height


def origin_of(capture) -> Point:
    """The monitor origin a capture reports, or (0, 0) when it reports none."""
    info = capture.describe() if capture is not None else {}
    origin = info.get("origin") or (0, 0)
    return (int(origin[0]), int(origin[1]))


def screen_point(frame_x: int, frame_y: int, origin: Point) -> Point:
    """Frame pixel -> virtual-desktop pixel."""
    return (int(frame_x) + origin[0], int(frame_y) + origin[1])


def to_absolute(frame_x: int, frame_y: int, origin: Point, virtual: Rect) -> Point:
    """Frame pixel -> SendInput's absolute normalized 0..65535 units."""
    screen_x, screen_y = screen_point(frame_x, frame_y, origin)
    vx, vy, vw, vh = virtual
    nx = int(round((screen_x - vx) * 65535 / max(1, vw - 1)))
    ny = int(round((screen_y - vy) * 65535 / max(1, vh - 1)))
    return (max(0, min(65535, nx)), max(0, min(65535, ny)))
