"""Action executors: dry-run (clicks nothing), simulated, and SendInput."""
from __future__ import annotations

from .base import Executor, ExecutorBlocked, StopKeyTripped, open_executor

__all__ = ["Executor", "ExecutorBlocked", "StopKeyTripped", "open_executor"]
