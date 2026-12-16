"""Command line entry point: python -m handglide <command>."""
from __future__ import annotations

import argparse
import json
import os
import platform
import statistics
import sys
import time
from typing import List, Optional

from . import __version__
from .actions import describe, parse_step
from . import coords
from .capture import CaptureError, open_capture
from .check import report as check_report
from .check import run as run_checks
from .execute.composite import CompositeExecutor
from .execute import open_executor
from .frame import change_ratio, write_png
from .hotkey import create_stop_key
from .loop import AgentLoop
from .model import ModelError, open_model
from .overlay import write_plan_png
from .voice import VoiceError, open_voice


def _load_script_data(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as fh:
        data = json.load(fh)
    return data if isinstance(data, dict) else {"steps": data}


def _load_script(path: str):
    return _load_script_data(path).get("steps", [])


def _script_goal(data: dict) -> str:
    goal = data.get("goal")
    return goal if isinstance(goal, str) else ""


def cmd_selftest(args: argparse.Namespace) -> int:
    out = {"handglide": __version__, "python": sys.version.split()[0], "platform": sys.platform,
           "machine": platform.machine(), "release": platform.release()}
    stop_key = create_stop_key(enabled=(sys.platform == "win32"))
    try:
        capture = open_capture(args.backend, monitor=args.monitor)
    except CaptureError as exc:
        print(f"capture failed: {exc}")
        return 2
    try:
        info = capture.describe()
        out["capture"] = info
        print(f"capture backend : {info.get('backend')}")
        print(f"captured size   : {info.get('width')}x{info.get('height')} (monitor {info.get('monitor')})")
        if info.get("note"):
            print(f"note            : {info['note']}")
        times: List[float] = []
        frames = []
        for _ in range(max(2, args.frames)):
            t0 = time.perf_counter()
            frame = capture.grab()
            times.append((time.perf_counter() - t0) * 1000.0)
            if len(frames) < 3:
                frames.append(frame)
        ordered = sorted(times)
        p50 = statistics.median(times)
        p95 = ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))]
        out["capture_ms"] = {"frames": len(times), "min": round(min(times), 2), "p50": round(p50, 2),
                             "p95": round(p95, 2), "max": round(max(times), 2),
                             "fps_p50": round(1000.0 / p50, 1) if p50 else None}
        print(f"frame time      : p50 {p50:.1f} ms  p95 {p95:.1f} ms  "
              f"(min {min(times):.1f}, max {max(times):.1f}, {1000.0 / p50:.1f} fps)")
        t0 = time.perf_counter()
        ratio = change_ratio(frames[0], frames[1])
        diff_ms = (time.perf_counter() - t0) * 1000.0
        out["diff_ms"] = round(diff_ms, 2)
        print(f"frame diff      : {diff_ms:.1f} ms for a {frames[0].width}x{frames[0].height} compare "
              f"(change {ratio:.5f})")
        if args.out:
            t0 = time.perf_counter()
            write_png(frames[-1], args.out)
            png_ms = (time.perf_counter() - t0) * 1000.0
            out["png_ms"] = round(png_ms, 2)
            out["png_path"] = args.out
            print(f"png write       : {png_ms:.1f} ms -> {args.out} ({os.path.getsize(args.out)} bytes)")
        out["stop_key"] = stop_key.name
        print(f"stop key        : {stop_key.name if stop_key.name != 'none' else 'not available on this platform'}")
        if args.json:
            print(json.dumps(out, indent=2))
        return 0
    finally:
        capture.close()
        stop_key.stop()


def cmd_capture(args: argparse.Namespace) -> int:
    capture = open_capture(args.backend, monitor=args.monitor)
    try:
        frame = capture.grab()
        write_png(frame, args.out)
        print(f"{frame.width}x{frame.height} -> {args.out}")
        return 0
    finally:
        capture.close()


def cmd_plan(args: argparse.Namespace) -> int:
    steps = [parse_step(raw) for raw in _load_script(args.script)]
    capture = open_capture(args.backend, monitor=args.monitor)
    try:
        frame = capture.grab()
        out = args.out or "handglide-plan.png"
        write_plan_png(frame, [(a, e) for a, e, _t in steps], out)
        print(f"plan drawn on {frame.width}x{frame.height} -> {out}")
        for i, (action, expect, thought) in enumerate(steps, start=1):
            where = f" verify {expect.kind}"
            if expect.region:
                where += f" in {expect.region}"
            print(f"  {i}. {describe(action)}{where}")
            if thought:
                print(f"     why: {thought}")
        print("nothing was clicked: this only draws where each action would land")
        return 0
    finally:
        capture.close()


def cmd_check(args: argparse.Namespace) -> int:
    lines = run_checks(args.backend, args.monitor)
    print(check_report(lines))
    if args.json:
        print(json.dumps([line.__dict__ for line in lines], indent=2))
    return 0 if all(line.status != "FAIL" for line in lines) else 1


def cmd_voice(args: argparse.Namespace) -> int:
    talk = open_voice(args.stt_cmd)
    if args.demo:
        from .voice import PushToTalk, StubAudioSource, StubTranscriber

        talk = PushToTalk(StubAudioSource(), StubTranscriber(args.demo))
    print(talk.describe())
    if not talk.available or (talk.using_stubs and not args.demo):
        print("voice is not available here (no microphone or no local speech-to-text command); "
              "typing still works. Set HANDGLIDE_STT_CMD, or try --demo to see the flow.")
        return 2
    waiter = None
    if sys.platform == "win32" and not args.demo:
        try:
            from .voice_win import WindowsKeyWaiter

            waiter = WindowsKeyWaiter()
        except Exception:  # noqa: BLE001 - timing out instead is fine
            waiter = None
    utterance = talk.listen_once(key_waiter=waiter, on_state=lambda message: print("  " + message))
    if utterance is None:
        print("nothing was recognised")
        return 1
    print(f"heard: {utterance.text}  ({utterance.seconds:.1f}s)")
    return 0


def build_uia_executor(input_executor):
    """UI Automation where it exists, None everywhere else."""
    if sys.platform != "win32":
        return None
    try:
        from .execute.uia import UiaExecutor
        from .uia_win import default_provider

        return UiaExecutor(default_provider(), input_executor=input_executor)
    except Exception:  # noqa: BLE001 - no UIA is a fallback, not a failure
        return None


def build_executor(capture, live: bool, stop_key=None, out_dir=None, overlay=None, factory=None,
                   with_uia: bool = True):
    """Pick the executor and give it the capture's own coordinate space.

    The click space and the capture space have to be the same thing by
    construction, not because both happen to start at 0,0: the SendInput
    executor is built with the origin the capture reports, so a click at a
    frame pixel lands at that same pixel of that same monitor.
    """
    factory = factory or open_executor
    if live:
        input_executor = factory("sendinput", stop_key=stop_key, origin=coords.origin_of(capture))
        if not with_uia:
            return input_executor
        uia = build_uia_executor(input_executor)
        return CompositeExecutor(input_executor, uia) if uia is not None else input_executor
    return factory("dryrun", capture=capture, out_dir=out_dir, overlay=overlay)


def cmd_run(args: argparse.Namespace) -> int:
    capture = open_capture(args.backend, monitor=args.monitor)
    script_data = _load_script_data(args.script) if args.script else {}
    script = script_data.get("steps", [])
    try:
        model = open_model(args.model, script=script)
    except ModelError as exc:
        print(f"model {args.model!r} is not ready: {exc}")
        capture.close()
        return 2
    live = bool(args.live)
    stop_key = create_stop_key(enabled=live)
    goal = args.goal or _script_goal(script_data)
    if args.voice:
        talk = open_voice()
        if not talk.available or talk.using_stubs:
            print("voice is not available here (no microphone or no local speech-to-text command); "
                  "pass --goal instead")
            return 2
        utterance = talk.listen_once(on_state=lambda message: print("  " + message))
        if utterance is None:
            print("nothing was recognised")
            return 1
        goal = utterance.text
        print(f"goal from voice: {goal}")
    overlay = None
    if live:
        try:
            executor = build_executor(capture, live=True, stop_key=stop_key, with_uia=not args.no_uia)
        except Exception as exc:  # noqa: BLE001 - report, do not traceback at the user
            print(f"cannot send real input here: {exc}")
            capture.close()
            return 2
    else:
        if args.overlay:
            if sys.platform == "win32":
                from . import platform_win as pw
                from .overlay_win import WindowsOverlay

                rect = pw.monitor_rect(args.monitor)
                overlay = WindowsOverlay(origin=rect[:2], size=rect[2:]).start()
            else:
                print("--overlay draws on Windows only; writing PNG previews instead")
        executor = open_executor("dryrun", capture=capture, out_dir=args.out, overlay=overlay)
    try:
        if not live:
            print("DRY RUN: nothing will be clicked. Add --live to perform input.")
        loop = AgentLoop(
            capture, executor, model, max_steps=args.max_steps,
            max_seconds=args.max_seconds or None,
            stop_event=stop_key.event if live else None,
            on_step=lambda rec: print("  " + " | ".join(str(v) for v in rec.to_dict().values()),
                                      flush=True),
        )
        report = loop.run(goal or "no goal given", dry_run=not live)
        print("\n".join(report.lines()), flush=True)
        if report.final_frame is not None:
            out = os.path.join(args.out or ".", "final.png")
            write_png(report.final_frame, out)
            print(f"final screen -> {out}")
        return 0 if report.outcome == "ok" else 1
    finally:
        capture.close()
        executor.close()
        stop_key.stop()


DEFAULT_SIM_SCRIPT = [
    {
        "thought": "Click Save in the browser window.",
        "action": {"type": "click", "x": 1205, "y": 469},
        "expect": {"kind": "change", "region": [1130, 446, 150, 46], "min_ratio": 0.01},
    },
    {
        "thought": "Click into the notes body so typing lands there.",
        "action": {"type": "click", "x": 300, "y": 210},
        "expect": {"kind": "change", "region": [200, 130, 300, 200]},
    },
    {
        "thought": "Type the new line.",
        "action": {"type": "type", "text": "EGGS"},
        "expect": {"kind": "change", "region": [96, 134, 528, 360], "min_ratio": 0.0005},
    },
]


def cmd_sim(args: argparse.Namespace) -> int:
    """Full loop on the simulated desktop, with no Windows and no model key."""
    from .simdesktop import SimDesktop

    desktop = SimDesktop()
    capture = open_capture("sim", desktop=desktop)
    executor = open_executor("sim", desktop=desktop)
    script_data = _load_script_data(args.script) if args.script else {}
    script = script_data.get("steps") or DEFAULT_SIM_SCRIPT
    model = open_model("stub", script=script)
    out_dir = args.out or "."
    os.makedirs(out_dir, exist_ok=True)
    first = capture.grab()
    steps = [parse_step(raw) for raw in script]
    plan_path = os.path.join(out_dir, "plan.png")
    write_plan_png(first, [(a, e) for a, e, _t in steps], plan_path)
    goal = args.goal or _script_goal(script_data) or "add eggs to the notes and save it"
    report = AgentLoop(capture, executor, model).run(goal)
    write_png(report.final_frame, os.path.join(out_dir, "final.png"))
    print("\n".join(report.lines()))
    print(f"plan  -> {plan_path}")
    print(f"final -> {os.path.join(out_dir, 'final.png')}")
    print("sim desktop actions: " + " | ".join(desktop.log))
    return 0 if report.outcome == "ok" else 1


def cmd_uia_bench(args: argparse.Namespace) -> int:
    if sys.platform != "win32":
        print("uia-bench measures the Windows provider; this machine is not Windows")
        return 2
    from .uia_bench import bench, report
    from .uia_win import PowerShellUiaProvider

    provider = PowerShellUiaProvider(timeout_s=10.0)
    try:
        phases = bench(provider, rounds=max(1, args.rounds))
        window = ""
        try:
            elements = provider.snapshot()
            if elements:
                window = elements[0].name
        except Exception:  # noqa: BLE001 - the bench already ran; the name is a nicety
            pass
    finally:
        provider.close()
    if args.json:
        print(json.dumps({"phases": [{"name": p.name, "ms": round(p.ms, 1), "note": p.note}
                                     for p in phases], "window": window}, indent=2))
        return 0
    print(report(phases, window or None))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="handglide", description="An open-source computer-use agent for Windows.")
    parser.add_argument("--version", action="version", version=f"handglide {__version__}")
    sub = parser.add_subparsers(dest="command", required=True)

    def add_common(p: argparse.ArgumentParser) -> None:
        p.add_argument("--backend", default="auto", choices=["auto", "dxgi", "gdi", "sim"],
                       help="capture backend (auto tries DXGI then GDI; sim needs no Windows)")
        p.add_argument("--monitor", type=int, default=0, help="monitor index to capture")

    p = sub.add_parser("selftest", help="measure capture speed and report what works on this machine")
    add_common(p)
    p.add_argument("--frames", type=int, default=60)
    p.add_argument("--out", default="")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_selftest)

    p = sub.add_parser("capture", help="save one screenshot")
    add_common(p)
    p.add_argument("--out", required=True)
    p.set_defaults(func=cmd_capture)

    p = sub.add_parser("plan", help="draw where a plan would act, clicking nothing")
    add_common(p)
    p.add_argument("--script", required=True)
    p.add_argument("--out", default="")
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("run", help="run the loop (dry run unless --live)")
    add_common(p)
    p.add_argument("--goal", default="")
    p.add_argument("--model", default="stub", choices=["stub", "openai", "gemini", "local"])
    p.add_argument("--script", default="")
    p.add_argument("--live", action="store_true", help="actually move the mouse and type")
    p.add_argument("--overlay", action="store_true", help="draw the plan on screen while dry running")
    p.add_argument("--voice", action="store_true", help="take the goal from push-to-talk instead of --goal")
    p.add_argument("--no-uia", action="store_true", help="do not use UI Automation, only pixels")
    p.add_argument("--out", default="")
    p.add_argument("--max-steps", type=int, default=25)
    p.add_argument("--max-seconds", type=float, default=300.0,
                   help="end the run after this many seconds, with a verdict; 0 means no limit")
    p.set_defaults(func=cmd_run)

    p = sub.add_parser("check", help="one command: what works on this machine, in plain lines")
    add_common(p)
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("uia-bench", help="time each UI Automation phase on this machine")
    p.add_argument("--rounds", type=int, default=3, help="warm snapshots to time")
    p.add_argument("--json", action="store_true")
    p.set_defaults(func=cmd_uia_bench)

    p = sub.add_parser("voice", help="push-to-talk: hear one instruction and print it")
    p.add_argument("--demo", default="", help="print a canned transcript instead of using a microphone")
    p.add_argument("--stt-cmd", default=None, nargs="*", help="local speech-to-text command; {wav} and {out} are filled in")
    p.set_defaults(func=cmd_voice)

    p = sub.add_parser("sim", help="run the whole loop on the simulated desktop")
    p.add_argument("--script", default="")
    p.add_argument("--goal", default="")
    p.add_argument("--out", default="")
    p.set_defaults(func=cmd_sim)
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
