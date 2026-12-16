"""Adapter for any OpenAI-compatible vision chat endpoint.

No account, key or card is created by handglide. You point it at whichever
provider you already pay for (or a local server that speaks the same
shape) with three environment variables:

    HANDGLIDE_BASE_URL   e.g. https://api.example.com/v1
    HANDGLIDE_MODEL      e.g. some-vision-model
    HANDGLIDE_API_KEY    your key

The prompt asks for exactly one JSON step in the schema the executor
performs, and a reply that does not parse is retried once with the error
text attached before the step is abandoned.
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request
from typing import Any, Dict, List

from ..actions import ActionError, parse_step
from .base import Decision, ModelError, Observation

SYSTEM_PROMPT = """You control a Windows desktop, one step at a time.

You get a screenshot and a goal. Reply with exactly one JSON object:

{"thought": "<one short sentence>",
 "action": {"type": "click", "x": 0, "y": 0, "button": "left", "clicks": 1}
           | {"type": "type", "text": "...", "submit": false}
           | {"type": "key", "keys": "ctrl+s"}
           | {"type": "scroll", "x": 0, "y": 0, "dy": 120}
           | {"type": "wait", "ms": 500}
           | {"type": "done", "summary": "..."},
 "expect": {"kind": "change", "region": [x, y, width, height], "min_ratio": 0.002}}

Coordinates are pixels in the screenshot you were given, origin top-left.
Always give expect: the region that must change for the step to have
worked, and how much of it (min_ratio, 0.002 is a small change like a
button highlight, 0.05 is a large one like a new window).
Never repeat a step that just failed; try a different target.
Reply with the JSON object only, no prose, no code fences."""


class OpenAICompatibleModel:
    name = "openai-compatible"

    def __init__(self, base_url: str, model: str, api_key: str, timeout_s: float = 90.0) -> None:
        if not base_url or not model:
            raise ModelError(
                "set HANDGLIDE_BASE_URL and HANDGLIDE_MODEL (and HANDGLIDE_API_KEY) to use a real model"
            )
        self.base_url = base_url.rstrip("/")
        self.model = model
        self.api_key = api_key
        self.timeout_s = timeout_s
        self.calls = 0

    def decide(self, observation: Observation) -> Decision:
        messages = self._messages(observation)
        text = self._post(messages)
        try:
            return self._parse(text)
        except ActionError as exc:
            messages.append({"role": "assistant", "content": text})
            messages.append({
                "role": "user",
                "content": f"That reply did not parse: {exc}. Reply with one valid JSON step only.",
            })
            text = self._post(messages)
            return self._parse(text)

    def _messages(self, observation: Observation) -> List[Dict[str, Any]]:
        history = ""
        if observation.history:
            lines = []
            for item in observation.history[-8:]:
                lines.append(f"step {item['step']}: {item['action']} -> {item.get('verdict', 'no check')}")
            history = "\nWhat happened so far:\n" + "\n".join(lines)
        content = [
            {
                "type": "text",
                "text": f"Goal: {observation.goal}\nScreen: {observation.width}x{observation.height}{history}",
            },
            {"type": "image_url", "image_url": {"url": observation.image_data_url()}},
        ]
        return [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": content},
        ]

    def _post(self, messages: List[Dict[str, Any]]) -> str:
        body = json.dumps({
            "model": self.model,
            "messages": messages,
            "temperature": 0,
            "max_tokens": 400,
        }).encode("utf-8")
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=body,
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"},
            method="POST",
        )
        self.calls += 1
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_s) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:400]
            raise ModelError(f"model HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise ModelError(f"model request failed: {exc}") from exc
        try:
            return payload["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ModelError(f"unexpected model response shape: {str(payload)[:300]}") from exc

    def _parse(self, text: str) -> Decision:
        raw = _extract_json(text)
        action, expect, thought = parse_step(raw)
        return Decision(thought, action, expect)


def _extract_json(text: str) -> Dict[str, Any]:
    text = (text or "").strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
    start = text.find("{")
    end = text.rfind("}")
    if start < 0 or end <= start:
        raise ActionError("reply contained no JSON object")
    try:
        raw = json.loads(text[start:end + 1])
    except json.JSONDecodeError as exc:
        raise ActionError(f"reply was not valid JSON: {exc}") from exc
    if not isinstance(raw, dict):
        raise ActionError("reply JSON was not an object")
    return raw
