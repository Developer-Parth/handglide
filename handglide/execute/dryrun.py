"""Dry-run executor: draws where each action would land, performs no input.

Two outputs, same drawing: numbered markers composited onto a PNG (works on
any machine) and, on Windows, the same buffer blitted to a click-through
overlay window so the plan appears on the actual screen while nothing is
clicked.
"""
from __future__ import annotations

from typing import List, Optional

from ..actions import Action, Done, Wait
from ..overlay import render_overlay, write_plan_png


class DryRunExecutor:
    name = "dryrun"
    live = False

    def __init__(self, capture=None, out_dir: Optional[str] = None, overlay=None) -> None:
        self.capture = capture
        self.out_dir = out_dir
        self.overlay = overlay
        self.performed: List[Action] = []
        self.overlays: List[str] = []

    def perform(self, action: Action) -> None:
        self.performed.append(action)
        if isinstance(action, (Done, Wait)) or self.capture is None:
            return
        frame = self.capture.grab()
        steps = [(a, None) for a in self.performed]
        if self.out_dir:
            path = f"{self.out_dir}/plan-step-{len(self.performed):02d}.png"
            write_plan_png(frame, steps, path)
            self.overlays.append(path)
        if self.overlay is not None:
            self.overlay.show(render_overlay(frame.width, frame.height, steps))

    def close(self) -> None:
        if self.overlay is not None:
            self.overlay.close()
