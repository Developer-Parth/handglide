"""The stop key.

On Windows a background thread polls GetAsyncKeyState and sets an event as
soon as the stop key (F12 by default, or Ctrl+Alt+F12) is down. The
executor checks that event before every single input event, so a hard stop
takes effect inside one action rather than after it.
"""
from __future__ import annotations

import sys
import threading
from typing import Optional

DEFAULT_STOP_KEY = "f12"


class NullStopKey:
    """Stand-in on machines that are not Windows."""

    name = "none"

    def __init__(self) -> None:
        self.event = threading.Event()

    def start(self) -> "NullStopKey":
        return self

    def stop(self) -> None:
        return None

    def tripped(self) -> bool:
        return self.event.is_set()


def create_stop_key(enabled: bool = True):
    if not enabled or sys.platform != "win32":
        return NullStopKey()
    from .platform_win import StopKeyWatcher

    return StopKeyWatcher().start()
