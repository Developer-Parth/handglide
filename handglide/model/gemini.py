"""Adapter for Google's Generative Language API (the free tier exists).

No key is created here and nothing is signed up for: this reads a key you
already have from the environment. It is one of the two real adapters; the
other is a local server, which costs nothing at all.

    set HANDGLIDE_GEMINI_KEY=...
    set HANDGLIDE_GEMINI_MODEL=gemini-2.0-flash     (optional; that is the default)
    python -m handglide run --goal "..." --model gemini --live

Free tiers change. The model name is configuration, not a constant: if the
default is no longer offered on the free tier, set HANDGLIDE_GEMINI_MODEL to
whatever your account lists.
"""
from __future__ import annotations

import base64
import json
import os
import urllib.error
import urllib.request
from typing import Any, Dict, List

from ..actions import ActionError, parse_step
from .base import Decision, ModelError, Observation
from .openai_compatible import _extract_json

DEFAULT_MODEL = "gemini-2.0-flash"
DEFAULT_BASE = "https://generativelanguage.googleapis.com/v1beta"

INSTRUCTION = """You control a Windows desktop, one step at a time.

Reply with exactly one JSON object and nothing else:

{"thought": "<one short sentence>",
 "action": {"type": "click", "x": 0, "y": 0}
           | {"type": "type", "text": "..."}
           | {"type": "key", "keys": "ctrl+s"}
           | {"type": "scroll", "x": 0, "y": 0, "dy": 120}
           | {"type": "invoke", "target": {"name": "Save", "control_type": "Button"}}
           | {"type": "set_value", "target": {"name": "Search"}, "text": "..."}
           | {"type": "wait", "ms": 500}
           | {"type": "done", "summary": "..."},
 "expect": {"kind": "change", "region": [x, y, width, height], "min_ratio": 0.002}}

Prefer invoke/set_value when you can name the control; they are exact. Use
click coordinates only when you cannot name the control. Coordinates are
pixels in the screenshot, origin top-left. Always give expect."""


def build_request(observation: Observation, model: str = DEFAULT_MODEL) -> Dict[str, Any]:
    """The request body, kept pure so it can be checked without a network."""
    history = ""
    if observation.history:
        lines = [f"step {h['step']}: {h['action']} -> {h.get('verdict', 'no check')}"
                 for h in observation.history[-8:]]
        history = "\nWhat happened so far:\n" + "\n".join(lines)
    return {
        "contents": [{
            "role": "user",
            "parts": [
                {"text": f"{INSTRUCTION}\n\nGoal: {observation.goal}\n"
                         f"Screen: {observation.width}x{observation.height}{history}"},
                {"inline_data": {"mime_type": "image/png",
                                 "data": base64.b64encode(observation.frame_png).decode("ascii")}},
            ],
        }],
        "generationConfig": {"temperature": 0, "maxOutputTokens": 400},
    }


def parse_response(payload: Dict[str, Any]) -> str:
    """Pull the text out of a generateContent reply."""
    try:
        parts: List[Dict[str, Any]] = payload["candidates"][0]["content"]["parts"]
    except (KeyError, IndexError, TypeError) as exc:
        raise ModelError(f"unexpected Gemini response shape: {str(payload)[:300]}") from exc
    text = "".join(str(part.get("text", "")) for part in parts).strip()
    if not text:
        raise ModelError("Gemini returned no text")
    return text


class GeminiModel:
    name = "gemini"

    def __init__(self, api_key: str, model: str = DEFAULT_MODEL, base_url: str = DEFAULT_BASE,
                 timeout_s: float = 90.0) -> None:
        if not api_key:
            raise ModelError(
                "set HANDGLIDE_GEMINI_KEY to a key you already have; handglide never creates one"
            )
        self.api_key = api_key
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s
        self.calls = 0

    @classmethod
    def from_env(cls) -> "GeminiModel":
        return cls(
            api_key=os.environ.get("HANDGLIDE_GEMINI_KEY", "") or os.environ.get("GEMINI_API_KEY", ""),
            model=os.environ.get("HANDGLIDE_GEMINI_MODEL", DEFAULT_MODEL),
        )

    def decide(self, observation: Observation) -> Decision:
        text = self._post(build_request(observation, self.model))
        try:
            return self._parse(text)
        except ActionError:
            retry = build_request(observation, self.model)
            retry["contents"][0]["parts"].append({
                "text": "That was not a valid JSON step. Reply with the JSON object only.",
            })
            return self._parse(self._post(retry))

    def _post(self, body: Dict[str, Any]) -> str:
        url = f"{self.base_url}/models/{self.model}:generateContent?key={self.api_key}"
        request = urllib.request.Request(
            url, data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json"}, method="POST",
        )
        self.calls += 1
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_s) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:400]
            raise ModelError(f"Gemini HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError) as exc:
            raise ModelError(f"Gemini request failed: {exc}") from exc
        return parse_response(payload)

    def _parse(self, text: str) -> Decision:
        action, expect, thought = parse_step(_extract_json(text))
        return Decision(thought, action, expect)
