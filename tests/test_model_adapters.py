import os
import unittest
from unittest import mock

from handglide.actions import Click
from handglide.model import ModelError, open_model
from handglide.model.base import Observation
from handglide.model.gemini import GeminiModel, build_request, parse_response
from handglide.model.local import CANDIDATE_BASES, LocalServerModel, detect_server


def observation(goal="save the file"):
    return Observation(goal=goal, step=1, frame_png=b"\x89PNG-fake", width=800, height=600)


class GeminiTests(unittest.TestCase):
    def test_a_missing_key_says_where_to_put_one(self):
        with self.assertRaises(ModelError) as caught:
            GeminiModel("")
        self.assertIn("HANDGLIDE_GEMINI_KEY", str(caught.exception))

    def test_request_carries_the_goal_and_the_image(self):
        body = build_request(observation("open the notes"))
        parts = body["contents"][0]["parts"]
        self.assertIn("open the notes", parts[0]["text"])
        self.assertEqual(parts[1]["inline_data"]["mime_type"], "image/png")
        self.assertTrue(parts[1]["inline_data"]["data"])
        self.assertEqual(body["generationConfig"]["temperature"], 0)

    def test_history_is_included(self):
        obs = observation()
        obs.history = [{"step": 1, "action": "click left at (10, 10)", "verdict": "OK"}]
        text = build_request(obs)["contents"][0]["parts"][0]["text"]
        self.assertIn("step 1: click left at (10, 10)", text)

    def test_response_parsing(self):
        payload = {"candidates": [{"content": {"parts": [{"text": '{"a": 1}'}]}}]}
        self.assertEqual(parse_response(payload), '{"a": 1}')
        with self.assertRaises(ModelError):
            parse_response({"candidates": []})
        with self.assertRaises(ModelError):
            parse_response({"candidates": [{"content": {"parts": [{"text": ""}]}}]})

    def test_decide_parses_a_step_and_retries_once(self):
        model = GeminiModel("test-key")
        replies = iter(["not json at all",
                        '{"thought": "click it", "action": {"type": "click", "x": 3, "y": 4}}'])
        model._post = lambda body: next(replies)
        decision = model.decide(observation())
        self.assertEqual(decision.action, Click(3, 4))
        self.assertEqual(decision.thought, "click it")

    def test_from_env_reads_the_key(self):
        with mock.patch.dict(os.environ, {"HANDGLIDE_GEMINI_KEY": "abc", "HANDGLIDE_GEMINI_MODEL": "m1"}):
            model = GeminiModel.from_env()
        self.assertEqual(model.api_key, "abc")
        self.assertEqual(model.model, "m1")

    def test_open_model_routes_to_gemini(self):
        with mock.patch.dict(os.environ, {"HANDGLIDE_GEMINI_KEY": "abc"}):
            self.assertEqual(open_model("gemini").name, "gemini")


class LocalServerTests(unittest.TestCase):
    def test_detect_skips_silent_ports_and_reports_the_first_answer(self):
        def probe(url, timeout):
            if "1234" in url:
                return {"data": [{"id": "llava:latest"}, {"id": "qwen2-vl"}]}
            return None

        found = detect_server(probe=probe)
        self.assertEqual(found["base_url"], "http://127.0.0.1:1234/v1")
        self.assertEqual(found["models"], ["llava:latest", "qwen2-vl"])

    def test_detect_returns_none_when_nothing_answers(self):
        self.assertIsNone(detect_server(probe=lambda url, timeout: None))

    def test_from_env_uses_the_detected_server_and_model(self):
        def probe(url, timeout):
            return {"data": [{"id": "llava:latest"}]} if "11434" in url else None

        model = LocalServerModel.from_env(probe=probe)
        self.assertEqual(model.base_url, "http://127.0.0.1:11434/v1")
        self.assertEqual(model.model, "llava:latest")

    def test_from_env_prefers_explicit_settings(self):
        with mock.patch.dict(os.environ, {"HANDGLIDE_LOCAL_URL": "http://127.0.0.1:9999/v1",
                                          "HANDGLIDE_LOCAL_MODEL": "mine"}):
            model = LocalServerModel.from_env(probe=lambda url, timeout: None)
        self.assertEqual(model.base_url, "http://127.0.0.1:9999/v1")
        self.assertEqual(model.model, "mine")

    def test_no_server_is_a_clear_error(self):
        with mock.patch.dict(os.environ, {"HANDGLIDE_LOCAL_URL": "", "HANDGLIDE_LOCAL_MODEL": ""}):
            with self.assertRaises(ModelError) as caught:
                LocalServerModel.from_env(probe=lambda url, timeout: None)
        self.assertIn(CANDIDATE_BASES[0], str(caught.exception))

    def test_a_server_with_no_models_is_a_clear_error(self):
        with mock.patch.dict(os.environ, {"HANDGLIDE_LOCAL_URL": "", "HANDGLIDE_LOCAL_MODEL": ""}):
            with self.assertRaises(ModelError) as caught:
                LocalServerModel.from_env(probe=lambda url, timeout: {"data": []})
        self.assertIn("HANDGLIDE_LOCAL_MODEL", str(caught.exception))

    def test_the_local_adapter_speaks_the_same_shape_as_the_generic_one(self):
        model = LocalServerModel("http://127.0.0.1:11434/v1", "llava")
        self.assertTrue(hasattr(model, "decide"))
        self.assertEqual(model.name, "local")


if __name__ == "__main__":
    unittest.main()
