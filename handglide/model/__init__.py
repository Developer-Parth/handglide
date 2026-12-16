"""The one seam between the agent loop and whatever model drives it."""
from __future__ import annotations

from .base import Decision, ModelAdapter, ModelError, Observation, open_model

__all__ = ["Decision", "ModelAdapter", "ModelError", "Observation", "open_model"]
