"""One executor for the loop: automation actions go to UI Automation, the rest
go to real input.

The loop holds a single executor, so something has to route by action type.
Keeping that routing here means the loop stays ignorant of which capability
performs what.
"""
from __future__ import annotations

from ..actions import Action, Invoke, SetValue
from .base import ExecutorBlocked


class CompositeExecutor:
    name = "composite"

    def __init__(self, input_executor, uia_executor=None) -> None:
        self.input_executor = input_executor
        self.uia_executor = uia_executor

    @property
    def live(self) -> bool:
        return bool(getattr(self.input_executor, "live", False))

    def perform(self, action: Action) -> None:
        if isinstance(action, (Invoke, SetValue)):
            if self.uia_executor is None:
                raise ExecutorBlocked(
                    f"{action.type} needs UI Automation, which is not available here; "
                    "use click and type instead"
                )
            self.uia_executor.perform(action)
            return
        self.input_executor.perform(action)

    def close(self) -> None:
        self.input_executor.close()
        if self.uia_executor is not None:
            self.uia_executor.close()
