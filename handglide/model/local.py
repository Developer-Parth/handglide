"""Adapter for a model server running on this machine: free, offline, no key.

Ollama, LM Studio, llama.cpp's server and vLLM all speak the OpenAI chat
completions shape on localhost, so this reuses that adapter and only adds
discovery: find which port is listening and which model it serves.

    ollama serve                      # then pull a vision model you like
    python -m handglide run --goal "..." --model local --live

Nothing is downloaded, installed or started by handglide, and nothing leaves
the machine.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import Callable, Dict, List, Optional

from .base import ModelError
from .openai_compatible import OpenAICompatibleModel

CANDIDATE_BASES = (
    "http://127.0.0.1:11434/v1",   # Ollama
    "http://127.0.0.1:1234/v1",    # LM Studio
    "http://127.0.0.1:8080/v1",    # llama.cpp server
    "http://127.0.0.1:8000/v1",    # vLLM
)

Probe = Callable[[str, float], Optional[Dict[str, object]]]


def _http_json(url: str, timeout_s: float = 1.5) -> Optional[Dict[str, object]]:
    try:
        with urllib.request.urlopen(url, timeout=timeout_s) as response:
            return json.loads(response.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, OSError):
        return None


def detect_server(bases=CANDIDATE_BASES, probe: Probe = _http_json,
                  timeout_s: float = 1.5) -> Optional[Dict[str, object]]:
    """Return {base_url, models} for the first local server that answers."""
    for base in bases:
        payload = probe(f"{base}/models", timeout_s)
        if not payload:
            continue
        models: List[str] = []
        data = payload.get("data")
        if isinstance(data, list):
            models = [str(item.get("id", "")) for item in data if isinstance(item, dict)]
        return {"base_url": base, "models": [m for m in models if m]}
    return None


class LocalServerModel(OpenAICompatibleModel):
    name = "local"

    def __init__(self, base_url: str, model: str, api_key: str = "local",
                 timeout_s: float = 180.0) -> None:
        super().__init__(base_url=base_url, model=model, api_key=api_key, timeout_s=timeout_s)

    @classmethod
    def from_env(cls, probe: Probe = _http_json) -> "LocalServerModel":
        base = os.environ.get("HANDGLIDE_LOCAL_URL", "").strip()
        model = os.environ.get("HANDGLIDE_LOCAL_MODEL", "").strip()
        if base and model:
            return cls(base_url=base, model=model)
        found = detect_server(probe=probe)
        if not found:
            raise ModelError(
                "no local model server answered on " + ", ".join(CANDIDATE_BASES)
                + "; start one (for example `ollama serve`) or set HANDGLIDE_LOCAL_URL and "
                  "HANDGLIDE_LOCAL_MODEL"
            )
        chosen = model or (found["models"][0] if found["models"] else "")
        if not chosen:
            raise ModelError(
                f"a server answered at {found['base_url']} but listed no models; "
                "set HANDGLIDE_LOCAL_MODEL to one you have pulled"
            )
        return cls(base_url=str(found["base_url"]), model=chosen)
