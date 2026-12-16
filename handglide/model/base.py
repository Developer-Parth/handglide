"""Model adapter interface.

Everything above this line is model-agnostic: the loop only ever asks an
adapter for the next Decision given an Observation. A stub adapter replays
a script, which is how the loop is tested end to end with no key, no
network and no cost.
"""
from __future__ import annotations

import base64
import os
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Protocol, runtime_checkable

from ..actions import Action, Expect


class ModelError(RuntimeError):
    pass


@dataclass
class Observation:
    goal: str
    step: int
    frame_png: bytes
    width: int
    height: int
    history: List[Dict[str, Any]] = field(default_factory=list)
    last_verdict: Optional[str] = None
    screen_note: str = ""

    def image_data_url(self) -> str:
        return "data:image/png;base64," + base64.b64encode(self.frame_png).decode("ascii")


@dataclass
class Decision:
    thought: str
    action: Action
    expect: Expect


@runtime_checkable
class ModelAdapter(Protocol):
    name: str

    def decide(self, observation: Observation) -> Decision:
        ...


def open_model(name: str = "stub", **kwargs) -> ModelAdapter:
    name = (name or "stub").lower()
    if name in ("stub", "fake", "script"):
        from .stub import StubModel

        return StubModel(kwargs.get("script") or [])
    if name == "gemini":
        from .gemini import GeminiModel

        return GeminiModel.from_env()
    if name in ("local", "local-server", "ollama"):
        from .local import LocalServerModel

        return LocalServerModel.from_env()
    if name in ("openai", "openai-compatible", "vision"):
        from .openai_compatible import OpenAICompatibleModel

        return OpenAICompatibleModel(
            base_url=kwargs.get("base_url") or os.environ.get("HANDGLIDE_BASE_URL", ""),
            model=kwargs.get("model") or os.environ.get("HANDGLIDE_MODEL", ""),
            api_key=kwargs.get("api_key") or os.environ.get("HANDGLIDE_API_KEY", ""),
            timeout_s=float(kwargs.get("timeout_s", 90)),
        )
    raise ModelError(f"unknown model adapter {name!r}; use stub or openai")
