import io
import os
import sys
import unittest
from contextlib import redirect_stdout
from unittest import mock

from handglide.cli import main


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

    def test_voice_demo_prints_a_transcript(self):
        code, out = run_cli(["voice", "--demo", "open the notes"])
        self.assertEqual(code, 0)
        self.assertIn("open the notes", out)


if __name__ == "__main__":
    unittest.main()
