"""The executor interface plus backend selection."""
from __future__ import annotations

import sys
from typing import Optional, Protocol, runtime_checkable

from ..actions import Action


class ExecutorBlocked(RuntimeError):
    """Input was refused, usually because the stop key was pressed."""


class StopKeyTripped(ExecutorBlocked):
    pass


@runtime_checkable
class Executor(Protocol):
    name: str
    live: bool

    def perform(self, action: Action) -> None:
        ...

    def close(self) -> None:
        ...


def open_executor(backend: str = "dryrun", desktop=None, stop_key=None, screen=None,
                  capture=None, out_dir=None, overlay=None, origin=(0, 0)) -> Executor:
    """backend: dryrun | sim | sendinput"""
    backend = (backend or "dryrun").lower()
    if backend == "dryrun":
        from .dryrun import DryRunExecutor

        return DryRunExecutor(capture=capture, out_dir=out_dir, overlay=overlay)
    if backend == "sim":
        from .sim import SimExecutor

        if desktop is None:
            raise ValueError("the sim executor needs the simulated desktop")
        return SimExecutor(desktop)
    if backend == "sendinput":
        if sys.platform != "win32":
            raise ExecutorBlocked("the SendInput executor is Windows-only")
        from .sendinput import SendInputExecutor

        return SendInputExecutor(stop_key=stop_key, origin=origin)
    raise ValueError(f"unknown executor backend {backend!r}")
