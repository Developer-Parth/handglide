import unittest

from handglide.actions import ActionError, Click, Done
from handglide.model import ModelError, open_model
from handglide.model.base import Observation
from handglide.model.openai_compatible import OpenAICompatibleModel, _extract_json


def observation():
    return Observation(goal="save the file", step=1, frame_png=b"\x89PNG", width=800, height=600)


class StubModelTests(unittest.TestCase):
    def test_replays_the_script_then_finishes(self):
        model = open_model("stub", script=[{"action": {"type": "click", "x": 4, "y": 5}}])
        first = model.decide(observation())
        self.assertEqual(first.action, Click(4, 5))
        self.assertIsInstance(model.decide(observation()).action, Done)

    def test_unknown_adapter_is_reported(self):
        with self.assertRaises(ModelError):
            open_model("gpt-in-my-dreams")


class VisionAdapterTests(unittest.TestCase):
    def test_a_model_without_configuration_says_so(self):
        with self.assertRaises(ModelError):
            OpenAICompatibleModel("", "", "")

    def test_parses_a_json_step_out_of_fenced_prose(self):
        model = OpenAICompatibleModel("https://example.invalid/v1", "m", "k")
        text = '```json\n{"thought": "click save", "action": {"type": "click", "x": 3, "y": 4}}\n```'
        decision = model._parse(text)
        self.assertEqual(decision.action, Click(3, 4))
        self.assertEqual(decision.thought, "click save")

    def test_retries_once_when_the_reply_is_not_json(self):
        model = OpenAICompatibleModel("https://example.invalid/v1", "m", "k")
        replies = iter(["I would click the button", '{"action": {"type": "click", "x": 1, "y": 2}}'])
        model._post = lambda messages: next(replies)  # type: ignore[assignment]
        decision = model.decide(observation())
        self.assertEqual(decision.action, Click(1, 2))
        self.assertEqual(model.calls, 0)  # the real transport was never used

    def test_garbage_twice_is_an_error(self):
        model = OpenAICompatibleModel("https://example.invalid/v1", "m", "k")
        model._post = lambda messages: "still not json"  # type: ignore[assignment]
        with self.assertRaises(ActionError):
            model.decide(observation())

    def test_extract_json_rejects_empty_replies(self):
        with self.assertRaises(ActionError):
            _extract_json("")


if __name__ == "__main__":
    unittest.main()
