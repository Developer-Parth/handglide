# UI Automation: acting on controls, not pixels

Pixel clicks are the fallback. Windows already knows what is on screen, what it
is called and what type it is, so a step can name a control:

```json
{"type": "invoke", "target": {"name": "Save", "control_type": "Button"}}
{"type": "set_value", "target": {"name": "Search"}, "text": "eggs"}
```

## The pieces

| file | what it is | runs where |
| --- | --- | --- |
| `handglide/uia.py` | `Element`, `Selector`, the `UiTree` interface, an in-memory provider, and `ThreadedProvider` | everywhere |
| `handglide/uia_win.py` | the Windows provider: a long-lived PowerShell worker speaking one JSON line per call | Windows |
| `handglide/execute/uia.py` | the executor: act through the control, click its rectangle only if the pattern is missing | everywhere |
| `handglide/execute/composite.py` | routes automation actions to UIA and everything else to real input | everywhere |

## Why PowerShell instead of COM from Python

The .NET `UIAutomationClient` assembly ships with Windows and its API is
documented. Calling it from a small script of our own avoids hand-indexed COM
vtables, where a wrong slot calls a different method instead of failing. The
cost is process startup, so one worker is kept alive and fed one request per
line.

## Timeouts

A UI Automation call to a busy application can block for seconds. Every call
has a deadline: `ThreadedProvider` runs calls on a worker thread, and the
PowerShell provider reads its reply with a timeout and replaces a worker that
does not answer. A stuck call costs one timeout, never the run.

## Fallbacks, in order

1. The control is found and supports the pattern: act through it.
2. The control is found, the pattern is missing: click the control's own
   rectangle (and type into it for `set_value`).
3. The tree is empty or nothing matches: the step is refused with a message
   that tells the model to use coordinates. It never clicks a stale position.

## Cost, and where it goes

`python -m handglide uia-bench` times each phase on the machine that will run
it: worker start (process plus the one-time assembly load), a warm round trip,
the first walk after start, warm walks, and a depth-limited walk. `check` only
reports one cold call, which cannot tell startup apart from the walk.

Two things keep the walk cheap:

- One cache request names the six properties a snapshot reports, and the walk
  uses the `TreeWalker.GetFirstChild` / `GetNextSibling` overloads that take a
  `CacheRequest`, so those properties arrive with the tree instead of one round trip each. Reading a
  property outside the cache is a separate call into the application.
- An action reuses the tree the last snapshot walked. Only a path the map does
  not already know pays for a fresh walk, so acting after a snapshot costs no
  traversal at all.

The worker starts with no console window (`CREATE_NO_WINDOW`), so it never
flashes a black box on the screen and never takes focus away from the app being
driven.
