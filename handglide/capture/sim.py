"""Capture backend backed by the simulated desktop."""
from __future__ import annotations

from typing import Optional

from ..frame import Frame
from ..simdesktop import SimDesktop


class SimCapture:
    name = "sim"

    def __init__(self, desktop: Optional[SimDesktop] = None) -> None:
        self.desktop = desktop or SimDesktop()

    def grab(self) -> Frame:
        frame = self.desktop.render()
        self.desktop.tick()
        return frame

    def describe(self) -> dict:
        return {
            "backend": self.name,
            "width": self.desktop.width,
            "height": self.desktop.height,
            "monitor": 0,
            "note": "simulated desktop, not a real screen",
        }

    def close(self) -> None:
        return None
