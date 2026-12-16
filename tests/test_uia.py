import unittest

from handglide.actions import Click, Type, parse_action
from handglide.execute.base import ExecutorBlocked
from handglide.execute.composite import CompositeExecutor
from handglide.execute.uia import UiaExecutor
from handglide.uia import (
    Element, ElementNotFound, FakeProvider, PatternUnavailable, ProviderTimeout, Selector,
    ThreadedProvider, UiaError, best, rank,
)

TREE = [
    Element(name="Untitled - Notepad", control_type="Window", rect=(0, 0, 900, 600), depth=0),
    Element(name="", control_type="Edit", automation_id="15", rect=(10, 60, 880, 500), depth=1),
    Element(name="Save", control_type="Button", rect=(700, 10, 80, 30), depth=1),
    Element(name="Save as", control_type="Button", rect=(790, 10, 90, 30), depth=1),
    Element(name="Cancel", control_type="Button", rect=(600, 10, 80, 30), depth=1, enabled=False),
]


class RecordingInput:
    """Stands in for the SendInput executor."""

    name = "recording"
    live = True

    def __init__(self):
        self.performed = []

    def perform(self, action):
        self.performed.append(action)

    def close(self):
        return None


class SelectorTests(unittest.TestCase):
    def test_parse_accepts_dict_and_string(self):
        self.assertEqual(Selector.parse("Save").name, "Save")
        self.assertEqual(Selector.parse({"name": "Save", "control_type": "Button"}).control_type, "Button")
        with self.assertRaises(UiaError):
            Selector.parse({"nmae": "typo"})
        with self.assertRaises(UiaError):
            Selector.parse(42)

    def test_exact_and_contains_matching(self):
        self.assertTrue(Selector(name="Save").matches(TREE[2]))
        self.assertFalse(Selector(name="Save").matches(TREE[3]))
        self.assertTrue(Selector(name="Save", contains=True).matches(TREE[3]))
        self.assertTrue(Selector(control_type="button").matches(TREE[2]))
        self.assertFalse(Selector(name="Save", control_type="Edit").matches(TREE[2]))

    def test_rank_prefers_the_exact_name(self):
        ranked = rank(TREE, Selector(name="Save", contains=True))
        self.assertEqual(ranked[0].name, "Save")
        self.assertEqual(ranked[1].name, "Save as")

    def test_best_raises_when_nothing_matches(self):
        with self.assertRaises(ElementNotFound):
            best(TREE, Selector(name="Nonexistent"))

    def test_element_centre(self):
        self.assertEqual(TREE[2].centre(), (740, 25))
        self.assertIsNone(Element(name="no rect").centre())


class FakeProviderTests(unittest.TestCase):
    def test_snapshot_invoke_and_set_value(self):
        provider = FakeProvider(TREE)
        self.assertEqual(len(provider.snapshot()), 5)
        provider.invoke(TREE[2])
        provider.set_value(TREE[1], "eggs")
        self.assertEqual(provider.calls, [("invoke", "Button 'Save'"), ("set_value", "Edit '15'")])
        self.assertEqual(provider.values["15"], "eggs")

    def test_depth_and_node_limits(self):
        provider = FakeProvider(TREE)
        self.assertEqual(len(provider.snapshot(max_depth=0)), 1)
        self.assertEqual(len(provider.snapshot(max_nodes=2)), 2)

    def test_unsupported_patterns_raise(self):
        provider = FakeProvider(TREE)
        provider.supports_invoke = False
        with self.assertRaises(PatternUnavailable):
            provider.invoke(TREE[2])


class ThreadedProviderTests(unittest.TestCase):
    def test_calls_run_on_the_worker_and_return(self):
        provider = ThreadedProvider(FakeProvider(TREE), timeout_s=1.0)
        self.assertEqual(len(provider.snapshot()), 5)
        provider.close()

    def test_a_hung_call_times_out_and_the_next_call_still_works(self):
        fake = FakeProvider(TREE)
        fake.snapshot_delay_s = 0.4
        provider = ThreadedProvider(fake, timeout_s=0.05)
        with self.assertRaises(ProviderTimeout):
            provider.snapshot()
        self.assertEqual(provider.abandoned, 1)
        fake.snapshot_delay_s = 0.0
        self.assertEqual(len(provider.snapshot()), 5)
        provider.close()

    def test_errors_come_back_as_the_providers_own_error(self):
        fake = FakeProvider(TREE)
        fake.supports_invoke = False
        provider = ThreadedProvider(fake, timeout_s=1.0)
        with self.assertRaises(PatternUnavailable):
            provider.invoke(TREE[2])
        provider.close()


class UiaExecutorTests(unittest.TestCase):
    def test_invoke_acts_through_the_control(self):
        fake = FakeProvider(TREE)
        input_executor = RecordingInput()
        executor = UiaExecutor(fake, input_executor=input_executor)
        executor.perform(parse_action({"type": "invoke", "target": {"name": "Save", "control_type": "Button"}}))
        self.assertEqual(fake.calls, [("invoke", "Button 'Save'")])
        self.assertEqual(input_executor.performed, [])

    def test_missing_pattern_falls_back_to_clicking_the_control_rect(self):
        fake = FakeProvider(TREE)
        fake.supports_invoke = False
        input_executor = RecordingInput()
        executor = UiaExecutor(fake, input_executor=input_executor)
        executor.perform(parse_action({"type": "invoke", "target": {"name": "Save"}}))
        self.assertEqual(input_executor.performed, [Click(740, 25)])
        self.assertIn("clicked", executor.last_fallback)

    def test_empty_tree_refuses_and_says_to_use_coordinates(self):
        executor = UiaExecutor(FakeProvider([]), input_executor=RecordingInput())
        with self.assertRaises(ExecutorBlocked) as caught:
            executor.perform(parse_action({"type": "invoke", "target": {"name": "Save"}}))
        self.assertIn("coordinates", str(caught.exception))

    def test_unknown_control_suggests_a_fallback(self):
        executor = UiaExecutor(FakeProvider(TREE), input_executor=RecordingInput())
        with self.assertRaises(ExecutorBlocked) as caught:
            executor.perform(parse_action({"type": "invoke", "target": {"name": "Publish"}}))
        self.assertIn("fall back to a click", str(caught.exception))

    def test_set_value_uses_the_value_pattern(self):
        fake = FakeProvider(TREE)
        input_executor = RecordingInput()
        executor = UiaExecutor(fake, input_executor=input_executor)
        executor.perform(parse_action({"type": "set_value", "target": {"control_type": "Edit"}, "text": "eggs"}))
        self.assertEqual(fake.values["15"], "eggs")
        self.assertEqual(input_executor.performed, [])

    def test_set_value_without_a_value_pattern_clicks_then_types(self):
        fake = FakeProvider(TREE)
        fake.supports_value = False
        input_executor = RecordingInput()
        executor = UiaExecutor(fake, input_executor=input_executor)
        executor.perform(parse_action({"type": "set_value", "target": {"control_type": "Edit"}, "text": "eggs"}))
        self.assertEqual(input_executor.performed[0], Click(450, 310))
        self.assertEqual(input_executor.performed[1], Type("eggs"))

    def test_without_an_input_executor_a_missing_pattern_is_a_blocker(self):
        fake = FakeProvider(TREE)
        fake.supports_invoke = False
        executor = UiaExecutor(fake)
        with self.assertRaises(ExecutorBlocked):
            executor.perform(parse_action({"type": "invoke", "target": {"name": "Save"}}))


class CompositeExecutorTests(unittest.TestCase):
    def test_routes_by_action_type(self):
        fake = FakeProvider(TREE)
        input_executor = RecordingInput()
        composite = CompositeExecutor(input_executor, UiaExecutor(fake, input_executor))
        composite.perform(parse_action({"type": "click", "x": 5, "y": 6}))
        composite.perform(parse_action({"type": "invoke", "target": {"name": "Save"}}))
        self.assertEqual(input_executor.performed, [Click(5, 6)])
        self.assertEqual(fake.calls, [("invoke", "Button 'Save'")])

    def test_without_uia_the_automation_action_is_refused(self):
        composite = CompositeExecutor(RecordingInput())
        with self.assertRaises(ExecutorBlocked):
            composite.perform(parse_action({"type": "invoke", "target": {"name": "Save"}}))


class LoopIntegrationTests(unittest.TestCase):
    def test_the_loop_performs_an_invoke_step_and_verifies_it(self):
        from handglide.capture import open_capture
        from handglide.loop import AgentLoop
        from handglide.model import open_model
        from handglide.simdesktop import SimDesktop

        desktop = SimDesktop()
        capture = open_capture("sim", desktop=desktop)
        fake = FakeProvider(TREE)
        executor = CompositeExecutor(RecordingInput(), UiaExecutor(fake))
        script = [{
            "thought": "press Save by name",
            "action": {"type": "invoke", "target": {"name": "Save", "control_type": "Button"}},
            "expect": {"kind": "settle"},
        }]
        report = AgentLoop(capture, executor, open_model("stub", script=script)).run("save by name")
        self.assertEqual(report.stopped, "done")
        self.assertEqual(report.verified, 1)
        self.assertEqual(fake.calls, [("invoke", "Button 'Save'")])


if __name__ == "__main__":
    unittest.main()
