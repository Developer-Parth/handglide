import unittest

from handglide.capture import open_capture
from handglide.execute import open_executor
from handglide.loop import AgentLoop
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


if __name__ == "__main__":
    unittest.main()
