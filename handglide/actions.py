"""The action schema the model emits and the executor performs.

One JSON object per step. The same schema is used by the stub model, the
real model adapter, the dry-run planner and the live executor, so a plan
that validates here is the plan that runs.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple, Union

Rect = Tuple[int, int, int, int]

BUTTONS = ("left", "right", "middle")

NAMED_KEYS = {
    "enter", "tab", "esc", "escape", "space", "backspace", "delete", "insert",
    "home", "end", "pageup", "pagedown", "up", "down", "left", "right",
    "ctrl", "control", "alt", "shift", "win", "meta", "capslock",
    "printscreen", "pause", "menu", "plus", "minus",
}
NAMED_KEYS |= {f"f{i}" for i in range(1, 25)}


class ActionError(ValueError):
    """Raised when a model step does not match the schema."""


@dataclass(frozen=True)
class Click:
    x: int
    y: int
    button: str = "left"
    clicks: int = 1
    type: str = field(default="click", init=False)


@dataclass(frozen=True)
class Type:
    text: str
    submit: bool = False
    type: str = field(default="type", init=False)


@dataclass(frozen=True)
class Key:
    keys: str
    type: str = field(default="key", init=False)


@dataclass(frozen=True)
class Scroll:
    x: int
    y: int
    dy: int  # wheel units: 120 = one notch down, -120 = one notch up
    dx: int = 0
    type: str = field(default="scroll", init=False)


@dataclass(frozen=True)
class Invoke:
    """Press a control by name, through UI Automation, not by pixel."""

    target: Dict[str, Any]
    type: str = field(default="invoke", init=False)


@dataclass(frozen=True)
class SetValue:
    """Put text into a control by name, through UI Automation."""

    target: Dict[str, Any]
    text: str
    type: str = field(default="set_value", init=False)


@dataclass(frozen=True)
class Launch:
    """Start an application by name, the way a person would open it.

    Clicking the Start menu and typing an app name works, but it is three
    steps that can each land somewhere unexpected. Starting the program
    directly is one step, and the window it opens is verified like any other.
    """

    app: str
    args: Tuple[str, ...] = ()
    type: str = field(default="launch", init=False)


@dataclass(frozen=True)
class Wait:
    ms: int
    type: str = field(default="wait", init=False)


@dataclass(frozen=True)
class Done:
    summary: str = ""
    type: str = field(default="done", init=False)


Action = Union[Click, Type, Key, Scroll, Wait, Done, Invoke, SetValue, Launch]


def _int(value: Any, name: str, minimum: Optional[int] = None) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ActionError(f"{name} must be a number, got {value!r}")
    number = int(value)
    if number != value:
        raise ActionError(f"{name} must be a whole number, got {value!r}")
    if minimum is not None and number < minimum:
        raise ActionError(f"{name} must be >= {minimum}, got {number}")
    return number


def normalize_keys(keys: str) -> str:
    """Lower-case, order modifiers predictably, reject unknown key names."""
    if not isinstance(keys, str) or not keys.strip():
        raise ActionError("keys must be a non-empty string like 'ctrl+s'")
    parts = [p.strip().lower() for p in keys.replace(" ", "").split("+") if p.strip()]
    if not parts:
        raise ActionError("keys must be a non-empty string like 'ctrl+s'")
    for part in parts:
        if len(part) == 1:
            continue
        if part not in NAMED_KEYS:
            raise ActionError(f"unknown key name {part!r}")
    order = {"ctrl": 0, "control": 0, "alt": 1, "shift": 2, "win": 3, "meta": 3}
    mods = [p for p in parts if p in order]
    rest = [p for p in parts if p not in order]
    if len(rest) != 1:
        raise ActionError(f"keys must name exactly one non-modifier key, got {keys!r}")
    mods.sort(key=lambda p: order[p])
    return "+".join(mods + rest)


def parse_action(raw: Any) -> Action:
    if not isinstance(raw, dict):
        raise ActionError("an action must be a JSON object")
    kind = raw.get("type")
    if kind == "click":
        button = str(raw.get("button", "left")).lower()
        if button not in BUTTONS:
            raise ActionError(f"button must be one of {BUTTONS}")
        return Click(
            x=_int(raw.get("x"), "x", 0),
            y=_int(raw.get("y"), "y", 0),
            button=button,
            clicks=_int(raw.get("clicks", 1), "clicks", 1),
        )
    if kind == "type":
        text = raw.get("text")
        if not isinstance(text, str) or text == "":
            raise ActionError("type needs a non-empty text string")
        return Type(text=text, submit=bool(raw.get("submit", False)))
    if kind == "key":
        return Key(keys=normalize_keys(raw.get("keys")))
    if kind == "scroll":
        return Scroll(
            x=_int(raw.get("x"), "x", 0),
            y=_int(raw.get("y"), "y", 0),
            dy=_int(raw.get("dy", 0), "dy"),
            dx=_int(raw.get("dx", 0), "dx"),
        )
    if kind in ("invoke", "set_value"):
        target = raw.get("target", {"name": raw.get("name", "")})
        if not isinstance(target, dict):
            raise ActionError("target must be an object like {\"name\": \"Save\"}")
        if kind == "invoke":
            return Invoke(target=dict(target))
        text = raw.get("text")
        if not isinstance(text, str) or text == "":
            raise ActionError("set_value needs a non-empty text string")
        return SetValue(target=dict(target), text=text)
    if kind == "launch":
        app = raw.get("app")
        if not isinstance(app, str) or not app.strip():
            raise ActionError("launch needs a non-empty app string, like \"notepad\"")
        args = raw.get("args", [])
        if not isinstance(args, list) or any(not isinstance(a, str) for a in args):
            raise ActionError("launch.args must be a list of strings")
        return Launch(app=app.strip(), args=tuple(args))
    if kind == "wait":
        return Wait(ms=_int(raw.get("ms", 500), "ms", 0))
    if kind == "done":
        summary = raw.get("summary", "")
        if not isinstance(summary, str):
            raise ActionError("done.summary must be a string")
        return Done(summary=summary)
    raise ActionError(
        "unknown action type {!r}; expected click, type, key, scroll, invoke, set_value, launch, wait or done".format(kind)
    )


def to_dict(action: Action) -> Dict[str, Any]:
    out: Dict[str, Any] = {"type": action.type}
    for name in ("x", "y", "button", "clicks", "text", "submit", "keys", "dy", "dx", "ms", "summary"):
        if hasattr(action, name):
            out[name] = getattr(action, name)
    return out


def _target_text(target: Dict[str, Any]) -> str:
    bits = []
    if target.get("control_type"):
        bits.append(str(target["control_type"]))
    if target.get("name"):
        bits.append(repr(target["name"]))
    if target.get("automation_id"):
        bits.append(f"id={target['automation_id']}")
    return " ".join(bits) or "control"


def landing_point(action: Action) -> Optional[Tuple[int, int]]:
    """Where on screen this action lands, or None when it lands nowhere."""
    if isinstance(action, (Click, Scroll)):
        return (action.x, action.y)
    return None


def describe(action: Action) -> str:
    if isinstance(action, Click):
        times = "double-" if action.clicks >= 2 else ""
        return f"{times}click {action.button} at ({action.x}, {action.y})"
    if isinstance(action, Type):
        shown = action.text if len(action.text) <= 48 else action.text[:45] + "..."
        tail = " then Enter" if action.submit else ""
        return f'type "{shown}"{tail}'
    if isinstance(action, Key):
        return f"press {action.keys}"
    if isinstance(action, Scroll):
        return f"scroll at ({action.x}, {action.y}) dy={action.dy} dx={action.dx}"
    if isinstance(action, Invoke):
        return f"invoke {_target_text(action.target)}"
    if isinstance(action, SetValue):
        return f'set {_target_text(action.target)} to "{action.text[:40]}"'
    if isinstance(action, Wait):
        return f"wait {action.ms} ms"
    if isinstance(action, Launch):
        return f"launch {action.app}"
    if isinstance(action, Done):
        return f"done: {action.summary}" if action.summary else "done"
    return type(action).__name__


@dataclass(frozen=True)
class Expect:
    """What the screen must show after an action for it to count as done."""

    kind: str = "change"          # change | no_change | settle
    region: Optional[Rect] = None
    min_ratio: float = 0.002
    timeout_ms: int = 4000
    settle_ms: int = 120
    settle_eps: float = 0.0004

    def normalized(self, width: int, height: int) -> "Expect":
        if self.region is None:
            return self
        x, y, w, h = self.region
        x = max(0, min(int(x), width - 1))
        y = max(0, min(int(y), height - 1))
        w = max(1, min(int(w), width - x))
        h = max(1, min(int(h), height - y))
        return Expect(self.kind, (x, y, w, h), self.min_ratio, self.timeout_ms,
                      self.settle_ms, self.settle_eps)


def parse_expect(raw: Any, default: Optional[Expect] = None) -> Expect:
    base = default or Expect()
    if raw is None:
        return base
    if not isinstance(raw, dict):
        raise ActionError("expect must be a JSON object")
    kind = str(raw.get("kind", raw.get("type", base.kind))).lower()
    if kind not in ("change", "no_change", "settle"):
        raise ActionError("expect.kind must be change, no_change or settle")
    region = raw.get("region", base.region)
    if region is not None:
        if not isinstance(region, (list, tuple)) or len(region) != 4:
            raise ActionError("expect.region must be [x, y, width, height]")
        region = tuple(_int(v, "expect.region", 0) for v in region)  # type: ignore[assignment]
        if region[2] == 0 or region[3] == 0:
            raise ActionError("expect.region width and height must be positive")
    return Expect(
        kind=kind,
        region=region,  # type: ignore[arg-type]
        min_ratio=float(raw.get("min_ratio", base.min_ratio)),
        timeout_ms=_int(raw.get("timeout_ms", base.timeout_ms), "expect.timeout_ms", 1),
        settle_ms=_int(raw.get("settle_ms", base.settle_ms), "expect.settle_ms", 0),
        settle_eps=float(raw.get("settle_eps", base.settle_eps)),
    )


def default_expect(action: Action, region_for_point=lambda p: None) -> Expect:
    """A sane expectation when the model did not state one."""
    if isinstance(action, Done):
        return Expect(kind="settle")
    if isinstance(action, (Wait, Launch)):
        return Expect(kind="settle")
    point = landing_point(action)
    if point is not None:
        return Expect(kind="change", region=region_for_point(point))
    return Expect(kind="change", region=None)


def parse_step(raw: Any, default_region=None) -> Tuple[Action, Expect, str]:
    """Parse a model step {thought, action, expect} into (action, expect, thought)."""
    if not isinstance(raw, dict):
        raise ActionError("a step must be a JSON object")
    action = parse_action(raw.get("action", raw))
    expect = parse_expect(raw.get("expect"), default_expect(action, default_region or (lambda p: None)))
    thought = raw.get("thought", "")
    if not isinstance(thought, str):
        thought = str(thought)
    return action, expect, thought
