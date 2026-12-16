"""Executor for the UI Automation actions: invoke and set_value.

Pixel input is the fallback here, never the first choice. A step that names a
control is performed through the control; if the control is found but does not
support the pattern the step needs (plenty do not), the executor clicks the
control's own rectangle instead, which is still better than guessing from the
screenshot. If the tree is empty the step is refused with a message telling the
model to use coordinates, rather than clicking at a stale position.
"""
from __future__ import annotations

from typing import List, Optional

from ..actions import Action, Invoke, SetValue, Type
from ..uia import Element, ElementNotFound, PatternUnavailable, Selector, UiTree, UiaError, best, rank
from .base import ExecutorBlocked


class UiaExecutor:
    name = "uia"
    live = True

    def __init__(self, provider: UiTree, input_executor=None, snapshot_max_nodes: int = 400) -> None:
        self.provider = provider
        self.input_executor = input_executor
        self.snapshot_max_nodes = snapshot_max_nodes
        self.last_elements: List[Element] = []
        self.last_fallback = ""

    def perform(self, action: Action) -> None:
        if not isinstance(action, (Invoke, SetValue)):
            if self.input_executor is None:
                raise ExecutorBlocked(f"the uia executor cannot perform {action.type}")
            self.input_executor.perform(action)
            return
        selector = Selector.parse(action.target)
        try:
            elements = self.provider.snapshot(max_nodes=self.snapshot_max_nodes)
        except UiaError as exc:
            raise ExecutorBlocked(f"UI Automation did not answer: {exc}") from exc
        self.last_elements = elements
        if not elements:
            raise ExecutorBlocked(
                "the UI Automation tree is empty, so there is no control to act on; "
                "use a click at the target's coordinates instead"
            )
        try:
            element = best(elements, selector)
        except ElementNotFound as exc:
            near = rank(elements, Selector(name=selector.name, contains=True))[:4]
            hint = " (closest: " + ", ".join(e.describe() for e in near) + ")" if near else ""
            raise ExecutorBlocked(f"{exc}{hint}; fall back to a click at its coordinates") from exc
        if isinstance(action, Invoke):
            self._invoke(element, selector)
        else:
            self._set_value(element, selector, action.text)

    def _invoke(self, element: Element, selector: Selector) -> None:
        try:
            self.provider.invoke(element)
            return
        except PatternUnavailable:
            pass
        self._click_element(element, "Invoke pattern is missing")

    def _set_value(self, element: Element, selector: Selector, text: str) -> None:
        try:
            self.provider.set_value(element, text)
            return
        except PatternUnavailable:
            pass
        if self.input_executor is None:
            raise ExecutorBlocked(
                f"{element.describe()} has no Value pattern and there is no input executor to type into it"
            )
        self._click_element(element, "Value pattern is missing", then=Type(text))

    def _click_element(self, element: Element, reason: str, then: Optional[Action] = None) -> None:
        centre = element.centre()
        if self.input_executor is None or centre is None:
            raise ExecutorBlocked(
                f"{element.describe()} cannot be acted on ({reason}) and has no rectangle to click"
            )
        from ..actions import Click

        self.last_fallback = f"{reason}; clicked {element.describe()} at {centre}"
        self.input_executor.perform(Click(centre[0], centre[1]))
        if then is not None:
            self.input_executor.perform(then)

    def close(self) -> None:
        if self.input_executor is not None:
            self.input_executor.close()
