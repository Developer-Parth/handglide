import unittest

from handglide.capture import open_capture
from handglide.execute import open_executor
from handglide.loop import AgentLoop, DeadlineGate
from handglide.model import open_model
from handglide.simdesktop import SimDesktop

GOOD_SCRIPT = [
    {"action": {"type": "click", "x": 1205, "y": 469},
     "expect": {"kind": "change", "region": [1130, 446, 150, 46], "min_ratio": 0.005}},
    {"action": {"type": "click", "x": 300, "y": 210},
     "expect": {"kind": "change", "region": [200, 130, 300, 200]}},
    {"action": {"type": "type", "text": "EGGS"},
     "expect": {"kind": "change", "region": [96, 134, 528, 360], "min_ratio": 0.0005}},
]


def harness(script):
    desktop = SimDesktop()
    capture = open_capture("sim", desktop=desktop)
    executor = open_executor("sim", desktop=desktop)
    model = open_model("stub", script=script)
    return desktop, AgentLoop(capture, executor, model), model


NOTEPAD_SHAPED = [
    {"action": {"type": "click", "x": 300, "y": 210},
     "expect": {"kind": "change", "region": [200, 130, 300, 200]}},
    {"action": {"type": "type", "text": "handglide typed this sentence."},
     "expect": {"kind": "change", "region": [96, 134, 528, 360], "min_ratio": 0.0005}},
    {"action": {"type": "click", "x": 1205, "y": 469},
     "expect": {"kind": "change", "region": [1130, 446, 150, 46], "min_ratio": 0.005}},
]


class LoopTests(unittest.TestCase):
    def test_a_notepad_shaped_task_runs_end_to_end(self):
        """The shape of the Windows Notepad task: click, type a sentence, save."""
        desktop, loop, model = harness(NOTEPAD_SHAPED)
        report = loop.run("open the editor, type a sentence and save it")
        self.assertEqual(report.stopped, "done")
        self.assertEqual(report.failed, 0)
        self.assertEqual(report.verified, 3)
        self.assertIn("handglide typed this sentence.", " ".join(desktop.lines))
        self.assertEqual(desktop.saves, 1)

    def test_every_step_is_verified_and_the_run_completes(self):
        desktop, loop, model = harness(GOOD_SCRIPT)
        report = loop.run("add eggs to the notes")
        self.assertEqual(report.stopped, "done")
        self.assertEqual(len(report.steps), 3)
        self.assertEqual(report.verified, 3)
        self.assertEqual(report.failed, 0)
        self.assertIn("EGGS", desktop.lines[-1])
        self.assertEqual(desktop.saves, 1)
        self.assertEqual(len(model.seen), 4)  # three steps plus the final done

    def test_the_model_sees_the_screen_and_the_history(self):
        desktop, loop, model = harness(GOOD_SCRIPT)
        loop.run("add eggs")
        first = model.seen[0]
        self.assertTrue(first.frame_png.startswith(b"\x89PNG"))
        self.assertEqual((first.width, first.height), (1440, 900))
        self.assertEqual(first.history, [])
        self.assertEqual(len(model.seen[1].history), 1)

    def test_a_step_that_changes_nothing_fails_and_three_in_a_row_stop_the_run(self):
        bad = [
            {"action": {"type": "wait", "ms": 1},
             "expect": {"kind": "change", "region": [0, 0, 300, 300], "min_ratio": 0.01}}
            for _ in range(4)
        ]
        desktop, loop, model = harness(bad)
        report = loop.run("do something impossible")
        self.assertEqual(report.failed, 3)
        self.assertEqual(len(report.steps), 3)
        self.assertIn("did not verify", report.stopped)

    def test_off_screen_targets_are_rejected_without_input(self):
        script = [{"action": {"type": "click", "x": 5000, "y": 5000}}]
        desktop, loop, model = harness(script)
        report = loop.run("click nowhere")
        self.assertEqual(len(report.steps), 1)
        self.assertIn("outside", report.steps[0].rejected)
        self.assertEqual(desktop.log, [])

    def test_stop_event_ends_the_run_before_any_input(self):
        import threading

        desktop, loop, model = harness(GOOD_SCRIPT)
        event = threading.Event()
        event.set()
        loop.stop_event = event
        report = loop.run("anything")
        self.assertEqual(report.stopped, "stop key pressed")
        self.assertEqual(desktop.log, [])

    def test_dry_run_performs_no_input(self):
        desktop = SimDesktop()
        capture = open_capture("sim", desktop=desktop)
        dry = open_executor("dryrun", capture=capture)
        loop = AgentLoop(capture, dry, open_model("stub", script=GOOD_SCRIPT))
        report = loop.run("add eggs", dry_run=True)
        self.assertTrue(report.dry_run)
        self.assertEqual(desktop.log, [])
        self.assertEqual(len(dry.performed), 3)
        self.assertEqual(report.failed, 0)  # nothing to verify in a dry run


class ExplodingModel:
    """A model that fails the way a network adapter can."""

    name = "exploding"

    def decide(self, observation):
        raise ValueError("the model went wrong")


class ExplodingExecutor:
    """An executor that fails the way a driver call can."""

    name = "exploding"
    live = True

    def perform(self, action) -> None:
        raise RuntimeError("the executor exploded")

    def close(self) -> None:
        return None


def sim_harness(script, model=None):
    desktop = SimDesktop()
    capture = open_capture("sim", desktop=desktop)
    executor = open_executor("sim", desktop=desktop)
    return desktop, AgentLoop(capture, executor, model or open_model("stub", script=script))


class RunAlwaysEndsTests(unittest.TestCase):
    """A run has to come back with a verdict and the reason it stopped."""

    def test_an_exception_from_the_model_ends_the_run_with_its_name(self):
        _, loop = sim_harness([], model=ExplodingModel())
        report = loop.run("anything")
        self.assertIn("ValueError", report.stopped)
        self.assertIn("the model went wrong", report.stopped)
        self.assertEqual(report.error, report.stopped)
        self.assertEqual(len(report.steps), 1)
        self.assertIn("ValueError", report.steps[0].verdict_text())
        self.assertIn("verdict: not ok", "\n".join(report.lines()))

    def test_an_exception_from_the_executor_ends_the_run_with_its_name(self):
        desktop = SimDesktop()
        capture = open_capture("sim", desktop=desktop)
        loop = AgentLoop(capture, ExplodingExecutor(), open_model("stub", script=GOOD_SCRIPT))
        report = loop.run("add eggs")
        self.assertIn("RuntimeError", report.stopped)
        self.assertIn("the executor exploded", report.stopped)
        self.assertEqual(len(report.steps), 1)

    def test_a_raising_step_is_still_reported_as_it_completes(self):
        seen = []
        _, loop = sim_harness([], model=ExplodingModel())
        loop.on_step = seen.append
        loop.run("anything")
        self.assertEqual([record.index for record in seen], [1])

    def test_every_live_step_ends_with_a_verdict_or_a_reason(self):
        bad = [
            {"action": {"type": "wait", "ms": 1},
             "expect": {"kind": "change", "min_ratio": 0.01}}
            for _ in range(3)
        ]
        _, loop = sim_harness(bad)
        report = loop.run("do something impossible")
        self.assertTrue(report.steps)
        for record in report.steps:
            text = record.verdict_text()
            self.assertTrue(text.startswith(("OK", "FAILED", "rejected:", "failed:")), text)
        self.assertTrue(report.stopped)

    def test_the_time_limit_ends_the_run_with_a_reason(self):
        _, loop = sim_harness(GOOD_SCRIPT)
        ticks = [0.0]

        def tick():
            ticks[0] += 0.5
            return ticks[0]

        loop.clock = tick
        loop.max_seconds = 1.0
        report = loop.run("add eggs")
        self.assertTrue(report.stopped.startswith("time limit of 1s"), report.stopped)
        self.assertLessEqual(len(report.steps), 2)
        self.assertIn("time limit", "\n".join(report.lines()))

    def test_the_report_always_says_why_it_stopped(self):
        _, loop = sim_harness(GOOD_SCRIPT)
        loop.max_steps = 1
        report = loop.run("add eggs")
        self.assertEqual(report.stopped, "max steps reached")
        self.assertIn("stopped: max steps reached", "\n".join(report.lines()))


class RejectedStepTests(unittest.TestCase):
    """Rejected steps are counted and named, and still do not fail the run."""

    def test_a_run_where_nothing_landed_says_so_and_still_exits_zero(self):
        script = [{"action": {"type": "click", "x": 5000, "y": 5000}}]
        _, loop = sim_harness(script)
        report = loop.run("click nowhere")
        self.assertEqual(report.rejected, 1)
        self.assertTrue(report.nothing_landed)
        self.assertEqual(report.outcome, "ok")
        text = "\n".join(report.lines())
        self.assertIn("rejected: 1", text)
        self.assertIn("nothing landed", text)

    def test_a_run_with_one_rejected_step_and_one_landed_does_not_claim_nothing_landed(self):
        script = [
            {"action": {"type": "click", "x": 1205, "y": 469},
             "expect": {"kind": "change", "region": [1130, 446, 150, 46], "min_ratio": 0.005}},
            {"action": {"type": "click", "x": 5000, "y": 5000}},
        ]
        _, loop = sim_harness(script)
        report = loop.run("click one thing and one nowhere")
        self.assertEqual(report.rejected, 1)
        self.assertEqual(report.verified, 1)
        self.assertFalse(report.nothing_landed)
        text = "\n".join(report.lines())
        self.assertIn("rejected: 1", text)
        self.assertNotIn("nothing landed", text)

    def test_a_stop_key_stop_is_counted_as_rejected_and_not_as_a_failure(self):
        from handglide.execute.base import StopKeyTripped

        class TrippingExecutor:
            name = "tripping"
            live = True

            def perform(self, action) -> None:
                raise StopKeyTripped("stop key is down; no further input was sent")

            def close(self) -> None:
                return None

        desktop = SimDesktop()
        capture = open_capture("sim", desktop=desktop)
        loop = AgentLoop(capture, TrippingExecutor(), open_model("stub", script=GOOD_SCRIPT))
        report = loop.run("stop during the first action")
        self.assertEqual(report.stopped, "stop key pressed")
        self.assertEqual(report.rejected, 1)
        self.assertEqual(report.failed, 0)
        self.assertEqual(report.outcome, "ok")


class DeadlineGateTests(unittest.TestCase):
    def test_the_gate_closes_when_the_time_limit_passes(self):
        now = [0.0]
        gate = DeadlineGate(1.0, lambda: now[0], None)
        self.assertFalse(gate.is_set())
        self.assertFalse(gate.expired())
        now[0] = 1.5
        self.assertTrue(gate.expired())
        self.assertTrue(gate.is_set())

    def test_the_gate_is_also_the_stop_key(self):
        import threading

        event = threading.Event()
        gate = DeadlineGate(None, lambda: 0.0, event)
        self.assertFalse(gate.is_set())
        event.set()
        self.assertTrue(gate.is_set())
        self.assertFalse(gate.expired())


if __name__ == "__main__":
    unittest.main()
