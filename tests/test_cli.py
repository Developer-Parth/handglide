import io
import os
import sys
import unittest
from contextlib import redirect_stdout
from unittest import mock

from handglide.cli import main


EXAMPLES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "examples")


class ExamplePlanTests(unittest.TestCase):
    def test_the_windows_notepad_plan_parses(self):
        import json

        from handglide.actions import parse_step

        path = os.path.join(EXAMPLES, "notepad-save.json")
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        steps = data["steps"]
        self.assertTrue(steps)
        parsed = [parse_step(raw) for raw in steps]
        self.assertEqual(parsed[-1][0].type, "done")

    def test_the_notepad_plan_clicks_nothing_and_checks_the_whole_frame(self):
        import json

        path = os.path.join(EXAMPLES, "notepad-save.json")
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        for raw in data["steps"]:
            with self.subTest(step=raw["action"]["type"]):
                self.assertNotEqual(raw["action"]["type"], "click")
                self.assertNotIn("region", raw.get("expect") or {})

    def test_the_notepad_plan_gives_notepad_its_own_file(self):
        import json

        path = os.path.join(EXAMPLES, "notepad-save.json")
        with open(path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
        launch = [raw for raw in data["steps"] if raw["action"]["type"] == "launch"]
        self.assertEqual(len(launch), 1)
        args = launch[0]["action"].get("args") or []
        self.assertTrue(args, "launch must name a file, or Notepad reuses an open tab")
        self.assertTrue(args[0].lower().endswith(".txt"))

    def test_the_demo_plan_parses(self):
        import json

        from handglide.actions import parse_step

        with open(os.path.join(EXAMPLES, "demo.json"), "r", encoding="utf-8") as fh:
            data = json.load(fh)
        for raw in data["steps"]:
            parse_step(raw)


def write_script(directory, name, goal, steps):
    import json

    path = os.path.join(directory, name)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump({"goal": goal, "steps": steps}, fh)
    return path


WAIT_STEP = {"action": {"type": "wait", "ms": 1}, "expect": {"kind": "settle"}}


def run_cli(argv):
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        code = main(argv)
    return code, buffer.getvalue()


class CliTests(unittest.TestCase):
    def test_check_reports_lines_and_exits_zero(self):
        code, out = run_cli(["check"])
        self.assertEqual(code, 0)
        for name in ("platform", "capture", "sendinput", "uia", "overlay", "voice", "model"):
            self.assertIn(name, out)

    def test_plan_draws_and_never_clicks(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            out_path = os.path.join(tmp, "plan.png")
            code, out = run_cli(["plan", "--script", "examples/demo.json", "--out", out_path])
            self.assertEqual(code, 0)
            self.assertIn("nothing was clicked", out)
            self.assertTrue(os.path.getsize(out_path) > 1000)

    def test_a_model_without_its_key_is_a_clean_message(self):
        with mock.patch.dict(os.environ, {"HANDGLIDE_GEMINI_KEY": "", "GEMINI_API_KEY": ""}):
            code, out = run_cli(["run", "--goal", "x", "--model", "gemini"])
        self.assertEqual(code, 2)
        self.assertIn("HANDGLIDE_GEMINI_KEY", out)
        self.assertNotIn("Traceback", out)

    @unittest.skipIf(sys.platform == "win32", "on Windows this really would try to send input")
    def test_a_live_run_off_windows_explains_itself(self):
        code, out = run_cli(["run", "--goal", "x", "--live"])
        self.assertEqual(code, 2)
        self.assertIn("Windows-only", out)
        self.assertNotIn("Traceback", out)

    def test_voice_without_a_microphone_or_transcriber_says_so(self):
        with mock.patch.dict(os.environ, {"HANDGLIDE_STT_CMD": ""}):
            code, out = run_cli(["voice"])
        self.assertEqual(code, 2)
        self.assertIn("not available here", out)

    def test_a_script_goal_is_reported_without_the_goal_flag(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = write_script(tmp, "task.json", "write the shopping list", [WAIT_STEP])
            code, out = run_cli(["run", "--script", path, "--max-seconds", "30"])
        self.assertEqual(code, 0)
        self.assertIn("goal: write the shopping list", out)
        self.assertNotIn("no goal given", out)

    def test_the_goal_flag_wins_over_the_script_goal(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = write_script(tmp, "task.json", "write the shopping list", [WAIT_STEP])
            code, out = run_cli(["run", "--script", path, "--goal", "from the flag",
                                 "--max-seconds", "30"])
        self.assertEqual(code, 0)
        self.assertIn("goal: from the flag", out)
        self.assertNotIn("write the shopping list", out)

    def test_the_sim_command_uses_the_script_goal(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = write_script(tmp, "task.json", "type into the notes", [WAIT_STEP])
            code, out = run_cli(["sim", "--script", path, "--out", tmp])
        self.assertEqual(code, 0)
        self.assertIn("goal: type into the notes", out)

    def test_a_run_that_raised_exits_non_zero(self):
        import tempfile

        with tempfile.TemporaryDirectory() as tmp:
            path = write_script(tmp, "bad.json", "click nowhere",
                                [{"action": {"type": "click"}}])
            code, out = run_cli(["run", "--script", path, "--max-seconds", "30"])
        self.assertEqual(code, 1)
        self.assertIn("ActionError", out)
        self.assertIn("verdict: not ok", out)

    def test_a_run_takes_a_time_limit(self):
        from handglide.cli import build_parser

        args = build_parser().parse_args(["run", "--goal", "x", "--max-seconds", "12.5"])
        self.assertEqual(args.max_seconds, 12.5)
        default = build_parser().parse_args(["run", "--goal", "x"])
        self.assertEqual(default.max_seconds, 300.0)

    def test_voice_demo_prints_a_transcript(self):
        code, out = run_cli(["voice", "--demo", "open the notes"])
        self.assertEqual(code, 0)
        self.assertIn("open the notes", out)


if __name__ == "__main__":
    unittest.main()
