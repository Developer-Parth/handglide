"""Verification: after an action, wait for the screen to settle, then check
that it changed the way the step needed.

This is the part that decides whether the agent's action actually worked.
A click that lands on the wrong window changes the screen too, so the check
is scoped: the expectation names the region that had to change and how much.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, List, Optional, Tuple

from .actions import Expect
from .frame import Frame, change_blocks, change_ratio


@dataclass
class Verdict:
    ok: bool
    kind: str
    ratio: float
    settled: bool
    waited_ms: int
    frames: int
    note: str = ""
    blocks: List[Tuple[int, int, float]] = field(default_factory=list)

    def summary(self) -> str:
        state = "OK" if self.ok else "FAILED"
        return (
            f"{state} {self.kind} change={self.ratio:.5f} "
            f"settled={self.settled} after {self.waited_ms}ms/{self.frames} frames"
            + (f" ({self.note})" if self.note else "")
        )


class Verifier:
    def __init__(
        self,
        capture,
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
        poll_s: float = 0.03,
        max_frames: int = 400,
    ) -> None:
        self.capture = capture
        self.clock = clock
        self.sleep = sleep
        self.poll_s = poll_s
        self.max_frames = max_frames

    def settle(self, expect: Expect, stop_event=None) -> Tuple[Frame, bool, int, int]:
        """Grab frames until the picture stops changing (or time runs out)."""
        start = self.clock()
        deadline = start + expect.timeout_ms / 1000.0
        previous = self.capture.grab()
        stable_since = None
        frames = 1
        settled = False
        while self.clock() < deadline and frames < self.max_frames:
            if stop_event is not None and stop_event.is_set():
                break
            self.sleep(self.poll_s)
            current = self.capture.grab()
            frames += 1
            delta = change_ratio(previous, current)
            previous = current
            if delta <= expect.settle_eps:
                if stable_since is None:
                    stable_since = self.clock()
                if (self.clock() - stable_since) * 1000.0 >= expect.settle_ms:
                    settled = True
                    break
            else:
                stable_since = None
        waited = int((self.clock() - start) * 1000)
        return previous, settled, waited, frames

    def verify(self, before: Frame, expect: Expect, stop_event=None) -> Verdict:
        expect = expect.normalized(before.width, before.height)
        after, settled, waited, frames = self.settle(expect, stop_event)
        ratio = change_ratio(before, after, expect.region)
        blocks = change_blocks(before, after, 16)
        blocks.sort(key=lambda b: -b[2])
        if expect.kind == "change":
            ok = ratio >= expect.min_ratio
            note = "" if ok else f"needed >= {expect.min_ratio:.5f} change in {expect.region or 'frame'}"
        elif expect.kind == "no_change":
            ok = ratio < expect.min_ratio
            note = "" if ok else f"screen changed by {ratio:.5f} but the step said it should not"
        else:
            ok = settled
            note = "" if ok else "screen never stopped changing"
        return Verdict(ok, expect.kind, ratio, settled, waited, frames, note, blocks[:5])
