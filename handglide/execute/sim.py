"""Executor that applies actions to the simulated desktop."""
from __future__ import annotations

import time

from ..actions import Action, Click, Done, Key, Launch, Scroll, Type, Wait
from ..simdesktop import SimDesktop


class SimExecutor:
    name = "sim"
    live = False

    def __init__(self, desktop: SimDesktop) -> None:
        self.desktop = desktop

    def perform(self, action: Action) -> None:
        if isinstance(action, Click):
            for _ in range(action.clicks):
                self.desktop.click(action.x, action.y, action.button)
        elif isinstance(action, Type):
            self.desktop.type_text(action.text)
            if action.submit:
                self.desktop.key("enter")
        elif isinstance(action, Key):
            self.desktop.key(action.keys)
        elif isinstance(action, Scroll):
            self.desktop.scroll(action.x, action.y, action.dy)
        elif isinstance(action, Launch):
            self.desktop.launch(action.app)
        elif isinstance(action, Wait):
            time.sleep(min(action.ms, 50) / 1000.0)
        elif isinstance(action, Done):
            return

    def close(self) -> None:
        return None
