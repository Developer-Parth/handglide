"""Scripted adapter: replays a list of steps, then says done.

Used by the tests and by `--model stub`, so the capture -> decide -> act ->
verify loop can be run with no model key and no network.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from ..actions import Done, Expect, parse_step
from .base import Decision, Observation


class StubModel:
    name = "stub"

    def __init__(self, script: Optional[List[Dict[str, Any]]] = None) -> None:
        self.script: List[Dict[str, Any]] = list(script or [])
        self.seen: List[Observation] = []

    def decide(self, observation: Observation) -> Decision:
        self.seen.append(observation)
        if not self.script:
            return Decision("script finished", Done(summary="script finished"), Expect(kind="settle"))
        raw = self.script.pop(0)
        action, expect, thought = parse_step(raw)
        return Decision(thought, action, expect)
