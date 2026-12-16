"""One command that says what works on this machine, in plain lines.

    python -m handglide check

Each line is a capability, a verdict and the number that decided it. Nothing
here moves the mouse, types, or clicks; the overlay is shown for a second and
closed.
"""
from __future__ import annotations

import platform
import statistics
import sys
import time
from dataclasses import dataclass
from typing import List, Optional

OK, FAIL, SKIP = "OK", "FAIL", "SKIP"


@dataclass
class Line:
    name: str
    status: str
    detail: str


def _platform_line() -> Line:
    return Line("platform", OK, f"{platform.system()} {platform.release()} / python {sys.version.split()[0]}")


def _capture_line(backend: str, monitor: int) -> Line:
    from .capture import CaptureError, open_capture

    try:
        capture = open_capture(backend, monitor=monitor)
    except CaptureError as exc:
        return Line("capture", FAIL, str(exc)[:150])
    except Exception as exc:  # noqa: BLE001 - the point is to report it
        return Line("capture", FAIL, f"{type(exc).__name__}: {exc}"[:150])
    try:
        times = []
        frame = None
        for _ in range(30):
            started = time.perf_counter()
            frame = capture.grab()
            times.append((time.perf_counter() - started) * 1000.0)
        ordered = sorted(times)
        p50 = statistics.median(times)
        p95 = ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))]
        info = capture.describe()
        note = f" ({info['note']})" if info.get("note") else ""
        return Line(
            "capture", OK,
            f"{info.get('backend')} {frame.width}x{frame.height} monitor {info.get('monitor')}, "
            f"frame p50 {p50:.1f} ms p95 {p95:.1f} ms{note}",
        )
    except Exception as exc:  # noqa: BLE001
        return Line("capture", FAIL, f"grab failed: {exc}"[:150])
    finally:
        capture.close()


def _sendinput_line() -> Line:
    if sys.platform != "win32":
        return Line("sendinput", SKIP, "Windows only")
    try:
        from .execute.sendinput import INPUT, SendInputExecutor

        executor = SendInputExecutor()
        return Line("sendinput", OK, f"ready, INPUT {len(bytes(INPUT()))} bytes, dpi {executor.dpi_mode}")
    except Exception as exc:  # noqa: BLE001
        return Line("sendinput", FAIL, str(exc)[:150])


def _uia_line() -> Line:
    if sys.platform != "win32":
        return Line("uia", SKIP, "Windows only")
    try:
        from .uia_win import PowerShellUiaProvider

        provider = PowerShellUiaProvider(timeout_s=6.0)
        try:
            started = time.perf_counter()
            elements = provider.snapshot()
            elapsed = (time.perf_counter() - started) * 1000.0
        finally:
            provider.close()
        if not elements:
            return Line("uia", FAIL, "the foreground window exposed no controls")
        window = elements[0].name or "(unnamed window)"
        named = sum(1 for element in elements if element.name)
        return Line("uia", OK, f"{len(elements)} controls, {named} named, {elapsed:.0f} ms, window {window!r}")
    except Exception as exc:  # noqa: BLE001
        return Line("uia", FAIL, f"{type(exc).__name__}: {exc}"[:150])


def _overlay_line(monitor: int) -> Line:
    if sys.platform != "win32":
        return Line("overlay", SKIP, "Windows only; the PNG preview works everywhere")
    try:
        from . import platform_win as pw
        from .actions import Click
        from .overlay import render_overlay
        from .overlay_win import WindowsOverlay

        rect = pw.monitor_rect(monitor)
        overlay = WindowsOverlay(origin=rect[:2], size=rect[2:], duration_s=1.0).start()
        try:
            overlay.show(render_overlay(rect[2], rect[3],
                                        [(Click(rect[2] // 2, rect[3] // 2), None)]))
            time.sleep(1.2)
        finally:
            overlay.close()
        return Line("overlay", OK, f"drawn on monitor {monitor} for 1 s, then closed")
    except Exception as exc:  # noqa: BLE001
        return Line("overlay", FAIL, f"{type(exc).__name__}: {exc}"[:150])


def _stop_key_line() -> Line:
    try:
        from .hotkey import create_stop_key

        watcher = create_stop_key(enabled=sys.platform == "win32")
        time.sleep(0.05)
        armed = watcher.name != "none" and not watcher.event.is_set()
        watcher.stop()
        if watcher.name == "none":
            return Line("stop key", SKIP, "Windows only; F12 stops a live run")
        return Line("stop key", OK if armed else FAIL, f"{watcher.name} armed")
    except Exception as exc:  # noqa: BLE001
        return Line("stop key", FAIL, str(exc)[:150])


def _voice_line() -> Line:
    try:
        from .voice import open_voice

        talk = open_voice()
        detail = talk.describe()
        if talk.using_stubs:
            return Line("voice", SKIP,
                        detail + " (needs a microphone and HANDGLIDE_STT_CMD set to a local "
                                 "speech-to-text command, e.g. whisper.cpp)")
        status = OK if talk.available else SKIP
        return Line("voice", status, detail)
    except Exception as exc:  # noqa: BLE001
        return Line("voice", FAIL, str(exc)[:150])


def _models_line() -> Line:
    import os

    from .model.local import detect_server

    ready: List[str] = ["stub"]
    if os.environ.get("HANDGLIDE_GEMINI_KEY") or os.environ.get("GEMINI_API_KEY"):
        ready.append("gemini")
    found = detect_server()
    if found:
        ready.append(f"local:{found['base_url']}")
    if os.environ.get("HANDGLIDE_BASE_URL") and os.environ.get("HANDGLIDE_MODEL"):
        ready.append("openai-compatible")
    detail = "ready: " + ", ".join(ready)
    if "gemini" not in ready and not found:
        detail += " (no key set and no local server; stub needs neither)"
    return Line("model", OK, detail)


def run(backend: str = "auto", monitor: int = 0) -> List[Line]:
    return [
        _platform_line(),
        _capture_line(backend, monitor),
        _sendinput_line(),
        _uia_line(),
        _overlay_line(monitor),
        _stop_key_line(),
        _voice_line(),
        _models_line(),
    ]


def report(lines: List[Line]) -> str:
    width = max(len(line.name) for line in lines)
    rendered = [f"{line.name:<{width}}  {line.status:<4}  {line.detail}" for line in lines]
    failures = [line for line in lines if line.status == FAIL]
    rendered.append("")
    if failures:
        rendered.append(f"{len(failures)} check(s) failed: " + ", ".join(line.name for line in failures))
    else:
        rendered.append("everything available on this machine is working")
    return "\n".join(rendered)
