import os
import tempfile
import unittest

from handglide.actions import Click, Done, Expect, Key, Scroll, Type, Wait
from handglide.overlay import markers_for, render_overlay, render_plan, write_plan_png
from handglide.simdesktop import SimDesktop


class OverlayTests(unittest.TestCase):
    def test_every_action_gets_a_marker(self):
        cases = [Click(10, 10), Type("hello"), Key("ctrl+s"), Scroll(5, 5, 120), Wait(100), Done("ok")]
        for index, action in enumerate(cases, start=1):
            with self.subTest(action=action):
                markers = markers_for(action, index)
                self.assertEqual(len(markers), 1)
                self.assertEqual(markers[0].index, index)
                self.assertIn(str(index), markers[0].label)

    def test_plan_draws_on_the_screen_and_changes_it(self):
        frame = SimDesktop().render()
        steps = [(Click(1205, 469), Expect()), (Key("ctrl+s"), Expect())]
        drawn = render_plan(frame, steps)
        self.assertEqual((drawn.width, drawn.height), (frame.width, frame.height))
        self.assertNotEqual(drawn.bgra, frame.bgra)
        # the click crosshair lands on the click point
        x, y = 1205, 469
        before = frame.bgra[(y * frame.width + x) * 4:(y * frame.width + x) * 4 + 4]
        after = drawn.bgra[(y * frame.width + x) * 4:(y * frame.width + x) * 4 + 4]
        self.assertNotEqual(before, after)

    def test_overlay_is_transparent_where_nothing_was_drawn(self):
        steps = [(Click(100, 100), Expect())]
        overlay = render_overlay(400, 300, steps)
        alpha_corner = overlay.bgra[3]
        alpha_at_marker = overlay.bgra[(100 * 400 + 100) * 4 + 3]
        self.assertEqual(alpha_corner, 0)
        self.assertEqual(alpha_at_marker, 255)

    def test_plan_png_is_written(self):
        frame = SimDesktop().render()
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "plan.png")
            write_plan_png(frame, [(Click(700, 300), Expect())], path)
            self.assertTrue(os.path.getsize(path) > 1000)


if __name__ == "__main__":
    unittest.main()
