"""Where the next action would land: markers, plan rendering, PNG preview.

The same Marker list drives the on-screen overlay (Windows, see
overlay_win.py) and the headless PNG preview, so what a dry run draws on a
non-Windows machine is the same drawing the overlay shows on the desktop.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Sequence, Tuple

from .actions import Action, Click, Done, Key, Scroll, Type, Wait, describe
from .canvas import Canvas, Color
from .frame import Frame, Rect, write_png

CLICK_COLOR: Color = (0, 220, 255)
TYPE_COLOR: Color = (60, 220, 120)
KEY_COLOR: Color = (255, 170, 40)
SCROLL_COLOR: Color = (190, 120, 255)
WAIT_COLOR: Color = (160, 160, 170)
DONE_COLOR: Color = (60, 220, 120)
PANEL_BG: Color = (12, 14, 20)
TEXT_COLOR: Color = (240, 242, 248)


@dataclass
class Marker:
    index: int
    kind: str
    label: str
    point: Optional[Tuple[int, int]] = None
    rect: Optional[Rect] = None
    color: Color = CLICK_COLOR


def markers_for(action: Action, index: int) -> List[Marker]:
    if isinstance(action, Click):
        return [Marker(index, "click", f"{index} CLICK {action.x},{action.y}", point=(action.x, action.y), color=CLICK_COLOR)]
    if isinstance(action, Type):
        shown = action.text if len(action.text) <= 24 else action.text[:21] + "..."
        return [Marker(index, "type", f"{index} TYPE \"{shown}\"", color=TYPE_COLOR)]
    if isinstance(action, Key):
        return [Marker(index, "key", f"{index} KEY {action.keys.upper()}", color=KEY_COLOR)]
    if isinstance(action, Scroll):
        return [Marker(index, "scroll", f"{index} SCROLL {action.dy}", point=(action.x, action.y), color=SCROLL_COLOR)]
    if isinstance(action, Wait):
        return [Marker(index, "wait", f"{index} WAIT {action.ms}MS", color=WAIT_COLOR)]
    return [Marker(index, "done", f"{index} DONE", color=DONE_COLOR)]


def _badge(c: Canvas, x: int, y: int, text: str, color: Color) -> None:
    pad = 4
    w = Canvas.text_width(text, 2) + pad * 2
    h = 10 + pad * 2
    c.fill_rect(x, y, w, h, PANEL_BG)
    c.rect(x, y, w, h, color, 1)
    c.text(x + pad, y + pad, text, color, 2)


def _draw_marker(c: Canvas, m: Marker, width: int, height: int) -> None:
    if m.kind == "click" and m.point:
        x, y = m.point
        c.circle(x, y, 18, m.color, 2)
        c.crosshair(x, y, 26, m.color, 2)
        label_y = y - 44 if y > 60 else y + 30
        _badge(c, min(max(0, x - 40), width - 160), label_y, f"{m.index}", m.color)
    elif m.kind == "scroll" and m.point:
        x, y = m.point
        c.circle(x, y, 16, m.color, 2)
        up = m.label.split()[2]
        try:
            down = int(up) > 0
        except ValueError:
            down = True
        tip = 26 if down else -26
        c.line(x, y - tip // 2, x, y + tip // 2, m.color, 3)
        c.line(x, y + tip // 2, x - 8, y + tip // 2 - (8 if down else -8), m.color, 3)
        c.line(x, y + tip // 2, x + 8, y + tip // 2 - (8 if down else -8), m.color, 3)
        _badge(c, min(max(0, x - 40), width - 160), y - 56, f"{m.index}", m.color)
    elif m.kind == "type":
        _badge(c, 20, 60, m.label[:34], m.color)
    elif m.kind == "key":
        _badge(c, 20, 20, m.label[:34], m.color)
    elif m.kind == "wait":
        _badge(c, 20, 100, m.label[:34], m.color)
    elif m.kind == "done":
        c.rect(2, 2, width - 4, height - 4, m.color, 4)
        _badge(c, 20, 20, "DONE", m.color)


def _draw_all(c: Canvas, steps, width: int, height: int, legend: bool) -> None:
    markers: List[Marker] = []
    for i, (action, _expect) in enumerate(steps, start=1):
        markers.extend(markers_for(action, i))
    last_click = None
    for m in markers:
        if m.kind == "click" and m.point:
            last_click = m.point
        elif m.kind == "type" and last_click:
            # typing lands wherever the last click put the caret, so show that
            x, y = last_click
            c.line(x, y - 14, x, y + 14, m.color, 3)
            c.line(x - 6, y + 14, x + 6, y + 14, m.color, 3)
        _draw_marker(c, m, width, height)
    if legend and steps:
        _draw_legend(c, steps, markers, width, height)


def render_plan(frame: Frame, steps: Sequence[Tuple[Action, object]], legend: bool = True) -> Frame:
    """Draw every planned action on a copy of frame.

    steps: (action, expect) pairs in plan order.
    """
    c = Canvas.from_frame(frame)
    _draw_all(c, steps, frame.width, frame.height, legend)
    return c.to_frame(frame.t)


def render_overlay(width: int, height: int, steps, legend: bool = True) -> Frame:
    """The same drawing on a transparent background, for the on-screen overlay.

    Alpha 0 everywhere the overlay drew nothing, so a layered window shows the
    desktop through it. The Windows overlay blits exactly this buffer.
    """
    c = Canvas(width, height, fill=None)
    _draw_all(c, steps, width, height, legend)
    return c.to_frame()


def _draw_legend(c: Canvas, steps, markers, width: int, height: int) -> None:
    rows = [f"{m.index} {describe(action).upper()[:34]}" for m, (action, _e) in zip(markers, steps)]
    row_h = 18
    box_w = max([Canvas.text_width(r, 2) for r in rows] + [220]) + 20
    box_h = row_h * len(rows) + 34
    x = 16
    y = height - box_h - 16
    c.fill_rect(x, y, box_w, box_h, PANEL_BG)
    c.rect(x, y, box_w, box_h, CLICK_COLOR, 2)
    c.text(x + 10, y + 8, "DRY RUN - NOTHING CLICKED", CLICK_COLOR, 2)
    for i, row in enumerate(rows):
        c.text(x + 10, y + 28 + i * row_h, row, TEXT_COLOR, 2)


def write_plan_png(frame: Frame, steps, path: str, legend: bool = True) -> str:
    return write_png(render_plan(frame, steps, legend=legend), path)
