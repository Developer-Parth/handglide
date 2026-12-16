import unittest

from handglide.actions import (
    ActionError, Click, Done, Expect, Key, Scroll, Type, Wait, default_expect,
    describe, landing_point, normalize_keys, parse_action, parse_expect, parse_step,
)


class ActionSchemaTests(unittest.TestCase):
    def test_parses_every_action_type(self):
        self.assertEqual(parse_action({"type": "click", "x": 10, "y": 20}), Click(10, 20))
        self.assertEqual(parse_action({"type": "type", "text": "hi"}), Type("hi"))
        self.assertEqual(parse_action({"type": "key", "keys": "Ctrl+S"}), Key("ctrl+s"))
        self.assertEqual(parse_action({"type": "scroll", "x": 1, "y": 2, "dy": 120}), Scroll(1, 2, 120))
        self.assertEqual(parse_action({"type": "wait", "ms": 250}), Wait(250))
        self.assertEqual(parse_action({"type": "done", "summary": "ok"}), Done("ok"))

    def test_rejects_bad_actions(self):
        bad = [
            {"type": "click", "x": "10", "y": 20},
            {"type": "click", "x": 10, "y": -5},
            {"type": "click", "x": 10, "y": 20, "button": "fourth"},
            {"type": "type", "text": ""},
            {"type": "key", "keys": "ctrl+shift+s+t"},
            {"type": "key", "keys": "ctrl+notakey"},
            {"type": "fly"},
            "click at 10,20",
        ]
        for raw in bad:
            with self.subTest(raw=raw), self.assertRaises(ActionError):
                parse_action(raw)

    def test_key_normalization_orders_modifiers(self):
        self.assertEqual(normalize_keys("shift+ctrl+a"), "ctrl+shift+a")
        self.assertEqual(normalize_keys("f12"), "f12")
        self.assertEqual(normalize_keys("enter"), "enter")

    def test_expect_parsing_and_clamping(self):
        expect = parse_expect({"kind": "change", "region": [10, 10, 50, 50], "min_ratio": 0.01})
        self.assertEqual(expect.kind, "change")
        self.assertEqual(expect.region, (10, 10, 50, 50))
        clamped = expect.normalized(40, 40)
        self.assertEqual(clamped.region, (10, 10, 30, 30))
        with self.assertRaises(ActionError):
            parse_expect({"kind": "maybe"})
        with self.assertRaises(ActionError):
            parse_expect({"region": [1, 2, 3]})

    def test_default_expect_targets_the_click(self):
        expect = default_expect(Click(100, 100), region_for_point=lambda p: (0, 0, 10, 10))
        self.assertEqual(expect.kind, "change")
        self.assertEqual(expect.region, (0, 0, 10, 10))
        self.assertEqual(default_expect(Done()).kind, "settle")

    def test_parse_step_and_describe(self):
        action, expect, thought = parse_step({
            "thought": "press save",
            "action": {"type": "key", "keys": "ctrl+s"},
            "expect": {"kind": "change", "region": [0, 0, 20, 20]},
        })
        self.assertEqual(thought, "press save")
        self.assertEqual(describe(action), "press ctrl+s")
        self.assertEqual(expect.region, (0, 0, 20, 20))
        self.assertIsNone(landing_point(action))
        self.assertEqual(landing_point(Click(5, 6)), (5, 6))


if __name__ == "__main__":
    unittest.main()


class LaunchTests(unittest.TestCase):
    def test_a_launch_step_parses(self):
        from handglide.actions import Launch, parse_action

        action = parse_action({"type": "launch", "app": "notepad"})
        self.assertIsInstance(action, Launch)
        self.assertEqual(action.app, "notepad")
        self.assertEqual(action.args, ())

    def test_launch_takes_arguments(self):
        from handglide.actions import parse_action

        action = parse_action({"type": "launch", "app": "notepad", "args": ["notes.txt"]})
        self.assertEqual(action.args, ("notes.txt",))

    def test_launch_needs_an_app(self):
        from handglide.actions import ActionError, parse_action

        with self.assertRaises(ActionError):
            parse_action({"type": "launch", "app": "  "})

    def test_a_launch_verifies_by_settling(self):
        from handglide.actions import Launch, default_expect

        self.assertEqual(default_expect(Launch(app="notepad")).kind, "settle")

    def test_the_simulated_desktop_records_the_launch(self):
        from handglide.actions import Launch
        from handglide.execute.sim import SimExecutor
        from handglide.simdesktop import SimDesktop

        desktop = SimDesktop()
        SimExecutor(desktop).perform(Launch(app="notepad"))
        self.assertIn("launch notepad", desktop.log)


class DescribeTests(unittest.TestCase):
    def test_every_action_type_describes_itself_without_raising(self):
        from handglide.actions import parse_action, describe

        raw = [
            {"type": "launch", "app": "notepad"},
            {"type": "click", "x": 10, "y": 20},
            {"type": "type", "text": "hi"},
            {"type": "key", "keys": "ctrl+s"},
            {"type": "wait", "ms": 100},
            {"type": "done", "summary": "finished"},
            {"type": "done"},
        ]
        for item in raw:
            action = parse_action(item)
            self.assertIsInstance(describe(action), str)

    def test_a_done_action_keeps_its_summary_in_the_description(self):
        from handglide.actions import parse_action, describe

        self.assertEqual(describe(parse_action({"type": "done", "summary": "saved it"})),
                         "done: saved it")
