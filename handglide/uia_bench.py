"""Where UI Automation time actually goes, measured on the machine that runs it.

    python -m handglide uia-bench

The snapshot number in `check` is one call on a cold worker, so it hides the
split that decides what to fix: process startup, the first cross-process walk,
and the steady-state cost of a walk. This command separates them and prints
each one, plus a depth-limited walk so the cost of tree size is visible next
to the fixed overhead.
"""
from __future__ import annotations

import statistics
import time
from dataclasses import dataclass
from typing import List, Optional


@dataclass
class Phase:
    name: str
    ms: float
    note: str = ""


def _timed(fn):
    started = time.perf_counter()
    value = fn()
    return (time.perf_counter() - started) * 1000.0, value


def bench(provider, rounds: int = 3, shallow_depth: int = 3, shallow_nodes: int = 120) -> List[Phase]:
    """Time each phase of the provider in the order a real step hits them.

    `provider` is a PowerShellUiaProvider (or anything with the same ping and
    snapshot methods). The worker is started by the first ping, so that phase
    carries process creation and the script's one-time setup.
    """
    phases: List[Phase] = []
    rounds = max(1, int(rounds))

    start_ms, _ = _timed(provider.ping)
    phases.append(Phase("worker start", start_ms,
                        "process start plus one-time script setup, paid once per run"))

    ping_ms, _ = _timed(provider.ping)
    phases.append(Phase("ping round trip", ping_ms, "worker already awake: the floor for any call"))

    warm: List[float] = []
    for index in range(rounds):
        ms, elements = _timed(provider.snapshot)
        count = len(elements)
        if index == 0:
            phases.append(Phase("snapshot 1", ms, f"{count} controls, first walk after start"))
        else:
            warm.append(ms)
            phases.append(Phase(f"snapshot {index + 1}", ms, f"{count} controls"))
    if warm:
        phases.append(Phase("snapshot median", statistics.median(warm),
                            f"{len(warm)} warm walks, startup excluded"))

    shallow_ms, shallow = _timed(
        lambda: provider.snapshot(max_depth=shallow_depth, max_nodes=shallow_nodes))
    phases.append(Phase("snapshot shallow", shallow_ms,
                        f"{len(shallow)} controls, depth {shallow_depth} / {shallow_nodes} nodes"))
    return phases


def report(phases: List[Phase], window: Optional[str] = None) -> str:
    lines = []
    header = "uia bench"
    if window:
        header += f" (window {window!r})"
    lines.append(header)
    width = max(len(phase.name) for phase in phases)
    for phase in phases:
        lines.append(f"{phase.name:<{width}}  {phase.ms:7.1f} ms  {phase.note}")
    warm = next((phase.ms for phase in phases if phase.name == "snapshot median"), None)
    start = next((phase.ms for phase in phases if phase.name == "worker start"), None)
    if warm and start:
        share = 100.0 * start / (start + warm)
        lines.append("")
        lines.append(f"startup is {share:.0f}% of the first snapshot's total "
                     f"({start:.0f} ms once, then {warm:.0f} ms per walk)")
    return "\n".join(lines)
