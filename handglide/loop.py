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


class DeadlineGate:
    """A stop signal that is set by the stop key or by the run's time limit.

    The verifier polls this while it waits for the screen to settle, so a time
    limit lands inside a settle wait instead of after it.
    """

    def __init__(self, deadline: Optional[float], clock: Callable[[], float],
                 stop_event=None) -> None:
        self.deadline = deadline
        self.clock = clock
        self.stop_event = stop_event

    def is_set(self) -> bool:
        if self.stop_event is not None and self.stop_event.is_set():
            return True
        return self.deadline is not None and self.clock() >= self.deadline

    def expired(self) -> bool:
        return self.deadline is not None and self.clock() >= self.deadline


def point_region(point: Tuple[int, int], size: Tuple[int, int] = (280, 180)) -> Rect:
    """A verification box centred on a click target."""
    x, y = point
    w, h = size
    return (max(0, x - w // 2), max(0, y - h // 2), w, h)


@dataclass
class StepRecord:
    index: int
    thought: str
    action: Optional[Action]
    expect: Optional[Expect]
    verdict: Optional[Verdict]
    frame_ms: float
    act_ms: float
    verify_ms: float
    rejected: str = ""
    error: str = ""

    def verdict_text(self) -> str:
        """What this step came to: a verdict, an exception, a rejection or none."""
        if self.verdict is not None:
            return self.verdict.summary()
        if self.error:
            return f"failed: {self.error}"
        if self.rejected:
            return f"rejected: {self.rejected}"
        return "no check"

    def to_dict(self) -> Dict[str, object]:
        return {
            "step": self.index,
            "thought": self.thought,
            "action": describe(self.action) if self.action is not None else "no action",
            "expect": self.expect.kind if self.expect is not None else "none",
            "verdict": self.verdict_text(),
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
    error: str = ""
    final_frame: Optional[Frame] = None

    @property
    def verified(self) -> int:
        return sum(1 for s in self.steps if s.verdict and s.verdict.ok)

    @property
    def failed(self) -> int:
        return sum(1 for s in self.steps if s.verdict and not s.verdict.ok)

    @property
    def rejected(self) -> int:
        return sum(1 for s in self.steps if s.rejected)

    @property
    def outcome(self) -> str:
        return "ok" if self.failed == 0 and not self.error else "not ok"

    @property
    def nothing_landed(self) -> bool:
        """True when every step was refused before any input was sent."""
        return bool(self.steps) and self.verified == 0 and self.rejected == len(self.steps)

    def lines(self) -> List[str]:
        out = [
            f"goal: {self.goal}",
            f"mode: {self.mode or ('dry run (nothing clicked)' if self.dry_run else 'live')}",
            f"stopped: {self.stopped}",
            f"steps: {len(self.steps)}  verified: {self.verified}  failed: {self.failed}  "
            f"rejected: {self.rejected}  elapsed: {self.elapsed_ms:.0f} ms",
            self.verdict_line(),
        ]
        for s in self.steps:
            out.append(f"  {s.index}. {describe(s.action) if s.action is not None else 'no action'}"
                       f"  [{s.frame_ms:.1f}+{s.act_ms:.1f}+{s.verify_ms:.1f} ms]")
            out.append(f"     {s.verdict_text()}")
        if self.error:
            out.append(f"error: {self.error}")
        if self.summary_text:
            out.append(f"done: {self.summary_text}")
        return out

    def verdict_line(self) -> str:
        line = f"verdict: {self.outcome}"
        if self.nothing_landed:
            line += f" (nothing landed: all {len(self.steps)} steps were rejected)"
        return line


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
        max_seconds: Optional[float] = None,
    ) -> None:
        self.capture = capture
        self.executor = executor
        self.model = model
        self.verifier = verifier or Verifier(capture)
        self.max_steps = max_steps
        self.stop_event = stop_event
        self.on_step = on_step
        self.clock = clock
        self.max_seconds = max_seconds

    def _stopped(self) -> Optional[str]:
        if self.stop_event is not None and self.stop_event.is_set():
            return "stop key pressed"
        return None

    def run(self, goal: str, dry_run: bool = False) -> RunReport:
        """Run the loop. Whatever happens, the report says how the run ended."""
        report = RunReport(goal=goal, dry_run=dry_run)
        if getattr(self.executor, "name", "") == "sim":
            report.mode = "simulated desktop (no real input)"
        started = self.clock()
        deadline = started + self.max_seconds if self.max_seconds else None
        gate = DeadlineGate(deadline, self.clock, self.stop_event)
        history: List[Dict[str, object]] = []
        failures = 0
        last_verdict: Optional[str] = None
        report.stopped = "max steps reached"

        for step in range(1, self.max_steps + 1):
            stop = self._stopped()
            if stop:
                report.stopped = stop
                break
            if gate.expired():
                report.stopped = self._time_limit(len(report.steps))
                break

            record = StepRecord(step, "", None, None, None, 0.0, 0.0, 0.0)
            stop_reason = ""
            try:
                t0 = self.clock()
                frame = self.capture.grab()
                record.frame_ms = (self.clock() - t0) * 1000.0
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
                record.thought = decision.thought
                record.action = decision.action
                record.expect = decision.expect.normalized(frame.width, frame.height)
                if isinstance(decision.action, Done):
                    report.summary_text = decision.action.summary
                    report.stopped = "done"
                    report.final_frame = frame
                    break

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
                        if self.on_step:
                            self.on_step(record)
                        break
                    except ExecutorBlocked as exc:
                        record.rejected = str(exc)
                        failures += 1
                    else:
                        record.act_ms = (self.clock() - t1) * 1000.0
                        t2 = self.clock()
                        record.verdict = self.verifier.verify(frame, record.expect, gate)
                        record.verify_ms = (self.clock() - t2) * 1000.0
                        last_verdict = record.verdict.summary()
                        failures = 0 if record.verdict.ok else failures + 1
                if failures >= MAX_CONSECUTIVE_FAILURES:
                    stop_reason = f"{failures} steps in a row did not verify"
            except Exception as exc:  # noqa: BLE001 - a run must always end with a reason
                record.error = f"{type(exc).__name__}: {exc}"
                report.error = f"step {step} raised {record.error}"
                report.steps.append(record)
                report.stopped = report.error
                if self.on_step:
                    self.on_step(record)
                break

            report.steps.append(record)
            history.append(record.to_dict())
            if self.on_step:
                self.on_step(record)
            if stop_reason:
                report.stopped = stop_reason
                break
            if gate.expired():
                report.stopped = self._time_limit(len(report.steps))
                break

        report.elapsed_ms = (self.clock() - started) * 1000.0
        if report.final_frame is None:
            try:
                report.final_frame = self.capture.grab()
            except Exception:  # noqa: BLE001 - a final snapshot is a nicety
                report.final_frame = None
        return report

    def _time_limit(self, steps: int) -> str:
        return f"time limit of {self.max_seconds:g}s reached after {steps} steps"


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
