"""Screen capture backends behind one interface."""
from __future__ import annotations

import sys

from .base import Capture, CaptureError, open_capture

__all__ = ["Capture", "CaptureError", "open_capture"]
