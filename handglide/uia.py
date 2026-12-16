"""UI Automation, in the shape the rest of handglide needs it.

Pixel guessing is the last resort, not the first: Windows already knows what
is on screen and what it is called. This module is the platform-neutral half:
an Element, a Selector, a UiTree interface, an in-memory provider for tests, and
a wrapper that runs provider calls on a worker thread with a per-call timeout,
because a UI Automation call to a busy application can block for seconds and
must never block the agent's loop.

The Windows provider is uia_win.py. Everything here runs and is tested on any
machine.
"""
from __future__ import annotations

import queue
import threading
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, Iterable, List, Optional, Protocol, Sequence, Tuple, runtime_checkable

Rect = Tuple[int, int, int, int]


class UiaError(RuntimeError):
    pass


class ProviderTimeout(UiaError):
    pass


class PatternUnavailable(UiaError):
    """The control was found but does not support the pattern the step needs."""


class ElementNotFound(UiaError):
    pass


@dataclass(frozen=True)
class Element:
    name: str = ""
    control_type: str = ""
    automation_id: str = ""
    rect: Optional[Rect] = None
    enabled: bool = True
    offscreen: bool = False
    depth: int = 0
    index: int = 0
    path: str = ""

    def centre(self) -> Optional[Tuple[int, int]]:
        if not self.rect:
            return None
        x, y, w, h = self.rect
        return (x + w // 2, y + h // 2)

    def describe(self) -> str:
        label = self.name or self.automation_id or "(unnamed)"
        kind = self.control_type or "element"
        return f"{kind} {label!r}"


@dataclass(frozen=True)
class Selector:
    """How a step names a control: by name, by type, by automation id."""

    name: str = ""
    control_type: str = ""
    automation_id: str = ""
    contains: bool = False

    def matches(self, element: Element) -> bool:
        if self.control_type and element.control_type.lower() != self.control_type.lower():
            return False
        if self.automation_id and element.automation_id != self.automation_id:
            return False
        if self.name:
            if self.contains:
                if self.name.lower() not in element.name.lower():
                    return False
            elif element.name.lower() != self.name.lower():
                return False
        return True

    def score(self, element: Element) -> int:
        """Higher is better: an exact name beats a substring, visible beats offscreen."""
        score = 0
        if self.name and element.name.lower() == self.name.lower():
            score += 100
        if self.control_type and element.control_type.lower() == self.control_type.lower():
            score += 40
        if self.automation_id and element.automation_id == self.automation_id:
            score += 30
        if element.enabled:
            score += 5
        if not element.offscreen:
            score += 5
        if element.rect:
            score += 2
        return score

    def describe(self) -> str:
        bits = []
        if self.control_type:
            bits.append(self.control_type)
        if self.name:
            bits.append(("contains " if self.contains else "") + repr(self.name))
        if self.automation_id:
            bits.append(f"id={self.automation_id}")
        return " ".join(bits) or "any control"

    @classmethod
    def parse(cls, raw: Any) -> "Selector":
        if isinstance(raw, Selector):
            return raw
        if isinstance(raw, str):
            return cls(name=raw)
        if not isinstance(raw, dict):
            raise UiaError("a target must be an object like {\"name\": \"Save\", \"control_type\": \"Button\"}")
        unknown = set(raw) - {"name", "control_type", "automation_id", "contains"}
        if unknown:
            raise UiaError(f"unknown target field(s): {', '.join(sorted(unknown))}")
        return cls(
            name=str(raw.get("name", "")),
            control_type=str(raw.get("control_type", "")),
            automation_id=str(raw.get("automation_id", "")),
            contains=bool(raw.get("contains", False)),
        )


def rank(elements: Sequence[Element], selector: Selector) -> List[Element]:
    matched = [e for e in elements if selector.matches(e)]
    matched.sort(key=lambda e: (-selector.score(e), e.depth, e.index))
    return matched


def best(elements: Sequence[Element], selector: Selector) -> Element:
    matched = rank(elements, selector)
    if not matched:
        raise ElementNotFound(f"no control matched {selector.describe()}")
    return matched[0]


@runtime_checkable
class UiTree(Protocol):
    def snapshot(self, max_depth: int = 6, max_nodes: int = 400) -> List[Element]:
        ...

    def invoke(self, element: Element) -> None:
        ...

    def set_value(self, element: Element, text: str) -> None:
        ...

    def focus(self, element: Element) -> None:
        ...


class FakeProvider:
    """An in-memory UI tree, for tests and for dry runs without Windows."""

    def __init__(self, elements: Optional[Sequence[Element]] = None, values: Optional[Dict[str, str]] = None) -> None:
        self.elements: List[Element] = list(elements or [])
        self.values: Dict[str, str] = dict(values or {})
        self.calls: List[Tuple[str, str]] = []
        self.supports_invoke = True
        self.supports_value = True
        self.snapshot_delay_s = 0.0
        self.visible_window = ""

    def snapshot(self, max_depth: int = 6, max_nodes: int = 400) -> List[Element]:
        if self.snapshot_delay_s:
            import time

            time.sleep(self.snapshot_delay_s)
        visible = [e for e in self.elements if e.depth <= max_depth][:max_nodes]
        return [
            e if e.path else Element(e.name, e.control_type, e.automation_id, e.rect, e.enabled,
                                     e.offscreen, e.depth, e.index, str(e.index))
            for e in visible
        ]

    def _key(self, element: Element) -> str:
        return element.automation_id or element.name

    def invoke(self, element: Element) -> None:
        if not self.supports_invoke:
            raise PatternUnavailable(f"{element.describe()} has no Invoke pattern")
        self.calls.append(("invoke", element.describe()))

    def set_value(self, element: Element, text: str) -> None:
        if not self.supports_value:
            raise PatternUnavailable(f"{element.describe()} has no Value pattern")
        self.calls.append(("set_value", element.describe()))
        self.values[self._key(element)] = text

    def focus(self, element: Element) -> None:
        self.calls.append(("focus", element.describe()))


class ThreadedProvider:
    """Run every provider call on one worker thread with a timeout.

    UI Automation calls can hang for seconds when the target application is
    busy. A hung call cannot be cancelled from outside, so on timeout this
    abandons the worker thread and starts a fresh one for the next call; the
    agent's loop is never blocked longer than the timeout it asked for.
    """

    def __init__(self, provider: UiTree, timeout_s: float = 2.0) -> None:
        self.provider = provider
        self.timeout_s = timeout_s
        self._jobs: "queue.Queue" = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._abandoned = 0
        self._start_worker()

    # ---- worker ---------------------------------------------------------
    def _start_worker(self) -> None:
        thread = threading.Thread(target=self._work, name="handglide-uia", daemon=True)
        thread.start()
        self._thread = thread

    def _work(self) -> None:
        while True:
            item = self._jobs.get()
            if item is None:
                return
            function, args, kwargs, done, box = item
            try:
                box["result"] = function(*args, **kwargs)
            except BaseException as exc:  # noqa: BLE001 - handed to the caller
                box["error"] = exc
            finally:
                done.set()

    def _call(self, function: Callable[..., Any], *args: Any, timeout_s: Optional[float] = None, **kwargs: Any) -> Any:
        if self._thread is None or not self._thread.is_alive():
            self._start_worker()
        done = threading.Event()
        box: Dict[str, Any] = {}
        self._jobs.put((function, args, kwargs, done, box))
        if not done.wait(self.timeout_s if timeout_s is None else timeout_s):
            self._abandoned += 1
            self._thread = None  # the stuck thread is on its own now
            raise ProviderTimeout(
                f"UI Automation did not answer within {(timeout_s or self.timeout_s):.2f}s"
            )
        if "error" in box:
            raise box["error"]
        return box.get("result")

    @property
    def abandoned(self) -> int:
        return self._abandoned

    # ---- UiTree ---------------------------------------------------------
    def snapshot(self, max_depth: int = 6, max_nodes: int = 400) -> List[Element]:
        return self._call(self.provider.snapshot, max_depth=max_depth, max_nodes=max_nodes)

    def invoke(self, element: Element) -> None:
        return self._call(self.provider.invoke, element)

    def set_value(self, element: Element, text: str) -> None:
        return self._call(self.provider.set_value, element, text)

    def focus(self, element: Element) -> None:
        return self._call(self.provider.focus, element)

    def close(self) -> None:
        self._jobs.put(None)
