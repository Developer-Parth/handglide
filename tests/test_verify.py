import unittest

from handglide.actions import Expect
from handglide.capture import open_capture
from handglide.execute import open_executor
from handglide.simdesktop import SimDesktop
from handglide.verify import Verifier


def harness():
    desktop = SimDesktop()
    capture = open_capture("sim", desktop=desktop)
    executor = open_executor("sim", desktop=desktop)
    return desktop, capture, executor, Verifier(capture, poll_s=0.005)


class VerifierTests(unittest.TestCase):
    def test_settles_after_an_animated_change(self):
        desktop, capture, executor, verifier = harness()
        before = capture.grab()
        executor.perform(_click_save(desktop))
        verdict = verifier.verify(before, Expect(kind="change", region=(1130, 446, 150, 46), min_ratio=0.005))
        self.assertTrue(verdict.ok, verdict.summary())
        self.assertTrue(verdict.settled)
        self.assertGreaterEqual(verdict.waited_ms, 100)
        self.assertEqual(desktop.status, "SAVED #1")

    def test_change_in_the_wrong_place_fails(self):
        desktop, capture, executor, verifier = harness()
        before = capture.grab()
        executor.perform(_click_save(desktop))
        verdict = verifier.verify(before, Expect(kind="change", region=(100, 700, 100, 100), min_ratio=0.01))
        self.assertFalse(verdict.ok)
        self.assertIn("needed", verdict.note)

    def test_no_change_expectation_holds_when_nothing_happens(self):
        desktop, capture, executor, verifier = harness()
        before = capture.grab()
        verdict = verifier.verify(before, Expect(kind="no_change", region=(0, 0, 200, 200)))
        self.assertTrue(verdict.ok, verdict.summary())

    def test_no_change_expectation_fails_when_screen_changed(self):
        desktop, capture, executor, verifier = harness()
        before = capture.grab()
        executor.perform(_click_save(desktop))
        verdict = verifier.verify(before, Expect(kind="no_change", region=(1130, 446, 150, 46), min_ratio=0.001))
        self.assertFalse(verdict.ok)

    def test_settle_expectation_reports_settled(self):
        desktop, capture, executor, verifier = harness()
        before = capture.grab()
        executor.perform(_click_save(desktop))
        verdict = verifier.verify(before, Expect(kind="settle", timeout_ms=2000))
        self.assertTrue(verdict.ok)
        self.assertTrue(verdict.settled)

    def test_short_timeout_reports_not_settled(self):
        capture = _RestlessCapture()
        verifier = Verifier(capture, poll_s=0.001)
        before = capture.grab()
        verdict = verifier.verify(before, Expect(kind="change", timeout_ms=60, settle_ms=20))
        self.assertFalse(verdict.settled)
        self.assertLess(verdict.waited_ms, 400)


class _RestlessCapture:
    """A screen that never stops changing, so settle can never succeed."""

    name = "restless"

    def __init__(self):
        from handglide.frame import blank

        self.n = 0
        self.base = blank(64, 64)

    def grab(self):
        from handglide.frame import Frame

        self.n += 1
        pixels = bytearray(self.base.bgra)
        for i in range(0, len(pixels), 4):
            pixels[i] = (self.n * 7 + i) % 256
        return Frame(64, 64, bytes(pixels))

    def describe(self):
        return {"backend": self.name, "width": 64, "height": 64, "monitor": 0}

    def close(self):
        return None


def _click_save(desktop):
    from handglide.actions import Click

    x, y, w, h = desktop.save_button
    return Click(x + w // 2, y + h // 2)


if __name__ == "__main__":
    unittest.main()
