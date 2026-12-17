<p align="center"><img src="assets/logo.svg" alt="handglide" width="96" height="96"></p>

# handglide

An open-source computer-use agent for Windows. You give it a goal in words, by
typing or by voice; it looks at the screen, decides one action at a time,
performs it with real mouse and keyboard input or through Windows UI
Automation, and then **checks that the screen actually changed the way the step
needed** before going on.

**An open-source alternative to tools like OpenAI's Skydive, built for Windows.** Skydive is OpenAI's product; this project is not affiliated with OpenAI and is not a copy of it.

Written from scratch: Python 3.10+, standard library only, no third-party
capture library, no UI automation framework, no SDK.

```
python -m handglide check                   # one command: what works here, in plain lines
python -m handglide plan --script examples/demo.json --out plan.png
python -m handglide run --goal "..."        # dry run
python -m handglide run --goal "..." --live # let it act
```

[QUICKSTART.md](QUICKSTART.md) has the exact commands in order.

## What works today, and what does not

| Part | State |
| --- | --- |
| Action schema, parsing and validation | works, covered by tests |
| Frame diff, region diff, change map | works, covered by tests |
| Settle + "did it change" verification | works, covered by tests |
| The loop: capture, decide, act, verify, stop | works, covered by tests on the simulated desktop |
| Dry-run planner + PNG preview of where each action lands | works, covered by tests |
| Simulated desktop (no Windows, no model, no key) | works, covered by tests |
| Stub model adapter | works, covered by tests |
| UI Automation: find and act on controls by name | logic, executor and timeouts covered by tests; on Windows 11 the foreground window's 12 controls, 5 of them named, were walked in 1744 ms cold, and the latency is being tuned |
| Voice: push-to-talk into the loop's text | orchestration and command transcriber covered by tests; on Windows 11 the winmm recorder and F9 waiter come up (check reports voice OK), no live transcription run yet |
| Model adapters: local server, Gemini, OpenAI-compatible | request and reply handling covered by tests; never called against a live endpoint |
| GDI BitBlt capture backend | works on Windows 11 at 1920x1080: frame p50 34.8 ms, p95 47.6 ms, about 29 fps |
| DXGI Desktop Duplication backend | written; still unproven outside a remote desktop session |
| SendInput executor (click, type, keys, scroll) | works on Windows 11: INPUT is 40 bytes, DPI awareness system |
| On-screen click-through overlay | works on Windows 11: the click-through layered window draws |
| Stop key (F12) | works on Windows 11: F12 is polled and stops a run |

The Windows pieces were proven on a real desktop. `python -m handglide check`
is the command that does the proving: it prints which capture backend worked,
the real frame time, whether SendInput is ready, whether UI Automation can see
the foreground window, and whether the overlay draws.

## Commands

| command | what it does |
| --- | --- |
| `check` | one line per capability, with the number that decided it; clicks nothing |
| `selftest` | capture speed and a screenshot, in more detail |
| `uia-bench` | time each UI Automation phase: worker start, first walk, warm walk, depth-limited walk |
| `capture --out shot.png` | one screenshot |
| `plan --script steps.json --out plan.png` | draw where each step would land, click nothing |
| `run --goal "..."` | run the loop; dry run unless `--live`; a script's own `goal` is used when `--goal` is absent |
| `run --voice --live` | take the goal by push-to-talk |
| `voice` | hear one instruction and print it |
| `sim` | the whole loop on a simulated desktop, no Windows and no model needed |

## How the loop works

```
frame ──> model ──> action ──> executor ──> settle wait ──> did it change? ──> next step
           ^                                                      |
           +------------ history + last verdict ------------------+
```

Verification is what decides whether the agent is working:

1. **Settle.** After the action, frames are grabbed until two consecutive ones
   differ by less than `settle_eps`, for at least `settle_ms`. That is what
   "wait for the UI to finish" means when all you have is pixels.
2. **Scoped change.** The step names the region that had to change and how much
   of it. A click that lands on the wrong window still changes the screen, so
   the check is "did this region change", not "did anything move".
3. **Feedback.** A failed step is recorded and fed back to the model; three
   failures in a row stop the run rather than clicking on blindly.

## Acting on controls, not guesses

Windows already knows what is on screen. A step can name a control instead of
guessing a pixel:

```json
{"type": "invoke", "target": {"name": "Save", "control_type": "Button"}}
{"type": "set_value", "target": {"name": "Search"}, "text": "eggs"}
```

If the control exists but has no Invoke or Value pattern, the executor clicks
the control's own rectangle instead. If the tree is empty or nothing matches,
the step is refused with a message telling the model to use coordinates, never
performed at a stale position. Details: [docs/uia.md](docs/uia.md).

## Voice

Push-to-talk turns speech into the same text the typed loop takes, through two
interfaces (`AudioSource`, `Transcriber`) so it can be stubbed and tested. The
transcriber runs any local speech-to-text command, for example whisper.cpp:
free, on the machine, nothing downloaded or signed up for by handglide.
Details: [docs/voice.md](docs/voice.md).

## Models

One interface, four adapters: `stub` (a script), `local` (Ollama, LM Studio,
llama.cpp, vLLM), `gemini` (a key you already have), `openai` (any compatible
endpoint). handglide never creates a key, an account or a card. Details:
[docs/models.md](docs/models.md).

## The stop key

**F12** stops a run. It is polled on a background thread and checked before
every single input event, so a stop lands inside an action rather than after it.

## Layout

```
handglide/
  actions.py        the JSON action schema and its validation
  frame.py          BGRA frames, fast pixel diff, PNG writer
  canvas.py         3x5 text, rects, lines, circles
  capture/          screen capture: dxgi.py, gdi.py, sim.py
  execute/          actions: sendinput.py, uia.py, composite.py, dryrun.py, sim.py
  uia.py            elements, selectors, providers, per-call timeouts
  uia_win.py        the PowerShell UIA worker
  voice.py          push-to-talk, audio and transcriber interfaces
  voice_win.py      winmm recording and the F9 talk key
  model/            the one seam a model plugs into
  overlay.py        markers and where they land; PNG and on-screen overlay
  overlay_win.py    the click-through layered window
  verify.py         settle + scoped change verification
  loop.py           capture, decide, act, verify
  coords.py         frame pixels <-> screen pixels, in one place
  check.py          the one-command self check
  simdesktop.py     a fake desktop so all of the above runs anywhere
  cli.py            command line
tests/              149 tests: python -m unittest discover -s tests -t .
docs/               design notes: architecture, uia, voice, models
```

## Limits worth knowing

- One monitor at a time, chosen with `--monitor`. The executor takes the
  capture's own origin, so clicks land on the captured monitor; the mapping is
  unit-tested but has not been run on a real two-screen setup.
- DXGI frames carry no mouse cursor; GDI capture does not include it either.
- Rotated displays are refused by the DXGI backend rather than captured sideways.
- UI Automation sees the foreground window and its descendants, on the control
  view, up to a depth and node cap. Measured on Windows 11: a warm snapshot of
  17 controls takes 38.4 ms, the first snapshot after the worker starts takes
  193.5 ms, and the worker start itself is 910 ms, paid once per run. The
  1744 ms that `check` used to report was that startup, not the walk.
- Driving this over a remote desktop garbles the odd keystroke: in testing,
  "join-path" arrived as "9oin-path". Type a command, read the line back, and
  only then press Enter.
- Verification proves the screen changed where the step said it would. It does
  not prove the change was the right one; that is the model's judgement on the
  next frame.
- A run always ends with a verdict and the reason it stopped: `done`, the step
  cap, the stop key, the name of the exception that ended it, or the
  `--max-seconds` ceiling (300 s by default, `0` turns it off). The ceiling is
  checked between steps and inside the settle wait, so a screen that keeps
  moving ends the run instead of hanging. A call that blocks inside a model
  adapter or inside Windows itself is not interrupted.
- Windows 10/11 for the real backends. Everything else runs anywhere.

## License

MIT. See [LICENSE](LICENSE).

The approach follows existing open-source computer-use projects; attribution is added as code from those approaches lands. Not affiliated with OpenAI or any other project.
