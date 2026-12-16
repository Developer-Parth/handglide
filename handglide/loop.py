"""The agent loop: capture, decide, act, verify.

Verification is not optional here. Every step that performs input is
followed by a settle-wait and a scoped change check; a step whose screen
did not change the way it said it would is recorded as a failure and fed
back to the model, and a run that keeps failing stops instead of clicking
on blindly.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Tuple

from .actions import Action, Click, Done, Expect, Scroll, describe
from .execute.base import ExecutorBlocked, StopKeyTripped
from .frame import Frame, Rect, write_png
from .model.base import Decision, ModelAdapter, Observation
from .verify import Verdict, Verifier

MAX_CONSECUTIVE_FAILURES = 3


def point_region(point: Tuple[int, int], size: Tuple[int, int] = (280, 180)) -> Rect:
    """A verification box centred on a click target."""
    x, y = point
    w, h = size
    return (max(0, x - w // 2), max(0, y - h // 2), w, h)


@dataclass
class StepRecord:
    index: int
    thought: str
    action: Action
    expect: Expect
    verdict: Optional[Verdict]
    frame_ms: float
    act_ms: float
    verify_ms: float
    rejected: str = ""

    def to_dict(self) -> Dict[str, object]:
        return {
            "step": self.index,
            "thought": self.thought,
            "action": describe(self.action),
            "expect": self.expect.kind,
            "verdict": self.verdict.summary() if self.verdict else ("rejected: " + self.rejected if self.rejected else "no check"),
            "frame_ms": round(self.frame_ms, 2),
            "act_ms": round(self.act_ms, 2),
            "verify_ms": round(self.verify_ms, 2),
        }


@dataclass
class RunReport:
    goal: str
    steps: List[StepRecord] = field(default_factory=list)
    stopped: str = ""
    elapsed_ms: float = 0.0
    dry_run: bool = False
    mode: str = ""
    summary_text: str = ""
    final_frame: Optional[Frame] = None

    @property
    def verified(self) -> int:
        return sum(1 for s in self.steps if s.verdict and s.verdict.ok)

    @property
    def failed(self) -> int:
        return sum(1 for s in self.steps if s.verdict and not s.verdict.ok)

    def lines(self) -> List[str]:
        out = [
            f"goal: {self.goal}",
            f"mode: {self.mode or ('dry run (nothing clicked)' if self.dry_run else 'live')}",
            f"stopped: {self.stopped}",
            f"steps: {len(self.steps)}  verified: {self.verified}  failed: {self.failed}  "
            f"elapsed: {self.elapsed_ms:.0f} ms",
        ]
        for s in self.steps:
            verdict = s.verdict.summary() if s.verdict else (f"rejected: {s.rejected}" if s.rejected else "no check")
            out.append(f"  {s.index}. {describe(s.action)}  [{s.frame_ms:.1f}+{s.act_ms:.1f}+{s.verify_ms:.1f} ms]")
            out.append(f"     {verdict}")
        if self.summary_text:
            out.append(f"done: {self.summary_text}")
        return out


class AgentLoop:
    def __init__(
        self,
        capture,
        executor,
        model: ModelAdapter,
        verifier: Optional[Verifier] = None,
        max_steps: int = 25,
        stop_event=None,
        on_step: Optional[Callable[[StepRecord], None]] = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.capture = capture
        self.executor = executor
        self.model = model
        self.verifier = verifier or Verifier(capture)
        self.max_steps = max_steps
        self.stop_event = stop_event
        self.on_step = on_step
        self.clock = clock

    def _stopped(self) -> Optional[str]:
        if self.stop_event is not None and self.stop_event.is_set():
            return "stop key pressed"
        return None

    def run(self, goal: str, dry_run: bool = False) -> RunReport:
        report = RunReport(goal=goal, dry_run=dry_run)
        if getattr(self.executor, "name", "") == "sim":
            report.mode = "simulated desktop (no real input)"
        started = self.clock()
        history: List[Dict[str, object]] = []
        failures = 0
        last_verdict: Optional[str] = None
        report.stopped = "max steps reached"

        for step in range(1, self.max_steps + 1):
            stop = self._stopped()
            if stop:
                report.stopped = stop
                break

            t0 = self.clock()
            frame = self.capture.grab()
            frame_ms = (self.clock() - t0) * 1000.0
            png = _png_bytes(frame)
            observation = Observation(
                goal=goal,
                step=step,
                frame_png=png,
                width=frame.width,
                height=frame.height,
                history=list(history),
                last_verdict=last_verdict,
            )
            decision: Decision = self.model.decide(observation)
            if isinstance(decision.action, Done):
                report.summary_text = decision.action.summary
                report.stopped = "done"
                report.final_frame = frame
                break

            expect = decision.expect.normalized(frame.width, frame.height)
            record = StepRecord(step, decision.thought, decision.action, expect, None, frame_ms, 0.0, 0.0)
            off_screen = _off_screen(decision.action, frame)
            if off_screen:
                record.rejected = off_screen
                failures += 1
            elif dry_run:
                self.executor.perform(decision.action)
            else:
                t1 = self.clock()
                try:
                    self.executor.perform(decision.action)
                except StopKeyTripped:
                    record.rejected = "stop key pressed during input"
                    report.steps.append(record)
                    report.stopped = "stop key pressed"
                    break
                except ExecutorBlocked as exc:
                    record.rejected = str(exc)
                    failures += 1
                else:
                    record.act_ms = (self.clock() - t1) * 1000.0
                    t2 = self.clock()
                    record.verdict = self.verifier.verify(frame, expect, self.stop_event)
                    record.verify_ms = (self.clock() - t2) * 1000.0
                    last_verdict = record.verdict.summary()
                    failures = 0 if record.verdict.ok else failures + 1
                    if failures >= MAX_CONSECUTIVE_FAILURES:
                        report.steps.append(record)
                        if self.on_step:
                            self.on_step(record)
                        report.stopped = f"{failures} steps in a row did not verify"
                        break

            report.steps.append(record)
            history.append(record.to_dict())
            if self.on_step:
                self.on_step(record)

        report.elapsed_ms = (self.clock() - started) * 1000.0
        if report.final_frame is None:
            try:
                report.final_frame = self.capture.grab()
            except Exception:  # noqa: BLE001 - a final snapshot is a nicety
                report.final_frame = None
        return report


def _off_screen(action: Action, frame: Frame) -> str:
    if isinstance(action, (Click, Scroll)):
        if not (0 <= action.x < frame.width and 0 <= action.y < frame.height):
            return f"target ({action.x}, {action.y}) is outside the {frame.width}x{frame.height} capture"
    return ""


def _png_bytes(frame: Frame) -> bytes:
    import tempfile, os

    handle, path = tempfile.mkstemp(suffix=".png")
    os.close(handle)
    try:
        write_png(frame, path)
        with open(path, "rb") as fh:
            return fh.read()
    finally:
        os.unlink(path)
