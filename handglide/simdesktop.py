"""A small fake Windows desktop.

It exists so the capture -> decide -> act -> verify loop can be run and
tested on any machine, with no Windows and no model key. It behaves like a
screen: actions change state, rendering is a pure function of state, and a
short animation after Save exercises the frame-settle logic.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import List, Optional, Tuple

from .canvas import Canvas
from .frame import Frame

DESKTOP = (0, 0, 0)
WALLPAPER = (24, 30, 46)
TASKBAR = (12, 14, 20)
WINDOW_BG = (247, 247, 249)
WINDOW_BAR = (58, 62, 74)
TEXT = (22, 22, 26)
MUTED = (120, 124, 134)
ACCENT = (0, 150, 220)
OK_GREEN = (30, 170, 90)
CURSOR = (255, 210, 60)


@dataclass
class Window:
    x: int
    y: int
    w: int
    h: int
    title: str

    @property
    def rect(self) -> Tuple[int, int, int, int]:
        return (self.x, self.y, self.w, self.h)

    def contains(self, px: int, py: int) -> bool:
        return self.x <= px < self.x + self.w and self.y <= py < self.y + self.h


@dataclass
class SimDesktop:
    width: int = 1440
    height: int = 900
    notes: Window = field(init=False)
    browser: Window = field(init=False)
    lines: List[str] = field(default_factory=lambda: ["SHOPPING LIST", "MILK", "BREAD"])
    url: str = "NOTES.LOCAL"
    focus: Optional[str] = None
    status: str = "READY"
    saves: int = 0
    scroll_offset: int = 0
    pending_frames: int = 0
    cursor: Tuple[int, int] = (720, 450)
    log: List[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        self.notes = Window(80, 90, 560, 420, "NOTES")
        self.browser = Window(700, 140, 620, 380, "BROWSER")

    # ---- geometry the planner and tests use -------------------------------
    @property
    def save_button(self) -> Tuple[int, int, int, int]:
        b = self.browser
        return (b.x + b.w - 190, b.y + b.h - 74, 150, 46)

    @property
    def notes_body(self) -> Tuple[int, int, int, int]:
        n = self.notes
        return (n.x + 16, n.y + 44, n.w - 32, n.h - 60)

    def launch(self, app: str) -> None:
        """Pretend a program was started: it is recorded, nothing opens."""
        self.log.append(f"launch {app}")
        self.status = f"LAUNCHED {app.upper()}"

    # ---- actions ---------------------------------------------------------
    def click(self, x: int, y: int, button: str = "left") -> None:
        self.log.append(f"click {button} {x},{y}")
        self.cursor = (x, y)
        if self.notes.contains(x, y):
            self.focus = "notes"
        elif self.browser.contains(x, y):
            self.focus = "browser"
            bx, by, bw, bh = self.save_button
            if bx <= x < bx + bw and by <= y < by + bh:
                self.start_save()
        else:
            self.focus = None

    def start_save(self) -> None:
        self.pending_frames = 5
        self.status = "SAVING"

    def type_text(self, text: str) -> None:
        self.log.append(f"type {text!r}")
        if self.focus == "notes":
            if not self.lines:
                self.lines = [""]
            self.lines[-1] += text
        elif self.focus == "browser":
            self.url += text

    def key(self, keys: str) -> None:
        self.log.append(f"key {keys}")
        if keys == "ctrl+s":
            self.start_save()
        elif keys in ("enter", "return") and self.focus == "notes":
            self.lines.append("")
        elif keys == "backspace" and self.focus == "notes" and self.lines:
            self.lines[-1] = self.lines[-1][:-1]

    def scroll(self, x: int, y: int, dy: int) -> None:
        self.log.append(f"scroll {dy} at {x},{y}")
        self.cursor = (x, y)
        self.scroll_offset = max(0, min(6, self.scroll_offset - dy // 120))

    # ---- rendering -------------------------------------------------------
    def tick(self) -> None:
        if self.pending_frames > 0:
            self.pending_frames -= 1
            if self.pending_frames == 0:
                self.saves += 1
                self.status = f"SAVED #{self.saves}"

    def render(self, t: Optional[float] = None) -> Frame:
        t = time.monotonic() if t is None else t
        c = Canvas(self.width, self.height, WALLPAPER)
        c.fill_rect(0, 0, self.width, 40, TASKBAR)
        c.text(12, 12, "SIM DESKTOP", (200, 205, 215), 2)
        self._draw_window(c, self.notes, accent=self.focus == "notes")
        self._draw_window(c, self.browser, accent=self.focus == "browser")
        self._draw_notes(c)
        self._draw_browser(c)
        # spinner while a save is in flight, so frames keep changing briefly
        if self.pending_frames > 0:
            phase = int(t * 12) % 8
            cx = self.browser.x + 40 + phase * 6
            c.fill_rect(cx, self.browser.y + self.browser.h - 60, 10, 10, ACCENT)
        x, y = self.cursor
        c.crosshair(x, y, 10, CURSOR, 2)
        return c.to_frame(t)

    def _draw_window(self, c: Canvas, win: Window, accent: bool) -> None:
        c.fill_rect(win.x + 6, win.y + 6, win.w, win.h, (10, 12, 18))
        c.fill_rect(win.x, win.y, win.w, win.h, WINDOW_BG)
        c.fill_rect(win.x, win.y, win.w, 32, WINDOW_BAR if not accent else ACCENT)
        c.text(win.x + 10, win.y + 10, win.title, (240, 240, 245), 2)

    def _draw_notes(self, c: Canvas) -> None:
        bx, by, bw, bh = self.notes_body
        c.rect(bx, by, bw, bh, MUTED, 2)
        y = by + 12
        visible = self.lines[self.scroll_offset:self.scroll_offset + 9]
        for i, line in enumerate(visible):
            c.text(bx + 12, y, line[:40], TEXT, 2)
            if self.focus == "notes" and i == len(visible) - 1:
                caret_x = bx + 12 + Canvas.text_width(line[:40], 2) + 2
                c.fill_rect(caret_x, y, 2, 10, ACCENT)
            y += 30

    def _draw_browser(self, c: Canvas) -> None:
        b = self.browser
        c.fill_rect(b.x + 12, b.y + 44, b.w - 24, 34, (232, 234, 240))
        c.text(b.x + 22, b.y + 54, self.url[:48], TEXT, 2)
        bx, by, bw, bh = self.save_button
        c.fill_rect(bx, by, bw, bh, ACCENT)
        c.text(bx + 34, by + 16, "SAVE", (255, 255, 255), 2)
        c.text(b.x + 16, b.y + 100, "STATUS", MUTED, 2)
        color = OK_GREEN if self.status.startswith("SAVED") else TEXT
        c.text(b.x + 120, b.y + 100, self.status, color, 2)
