<p align="center"><img src="assets/logo.svg" alt="handglide" width="96" height="96"></p>

# handglide

An open-source computer-use agent for Windows: a desktop agent you can talk to that sees the screen and drives apps.

**An open-source alternative to tools like OpenAI's Skydive, built for Windows.** Skydive is OpenAI's product; this project is not affiliated with OpenAI and is not a copy of it.

## Status

Early, and it runs on Windows 11. Python 3.10+, standard library only: no third-party capture library, no UI automation framework, no SDK.

What exists today:

- screen capture through GDI at 1920x1080, measured at about 29 fps
- input through SendInput
- app control through Windows UI Automation
- an overlay that shows what the agent is doing
- F12 to stop it at any point
- voice recording for spoken instructions
- a model seam with a stub adapter and a local adapter, so a model can be swapped in

## What does not work yet

- DXGI capture is unproven outside a remote session
- UI Automation latency is high and is being tuned
- no vision model is wired in yet
- no installer and no releases

## Commands

| command | what it does |
| --- | --- |
| `check` | one line per capability, with the number that decided it; clicks nothing |
| `selftest` | capture speed and a screenshot, in more detail |
| `capture --out shot.png` | one screenshot |
| `plan --script steps.json --out plan.png` | draw where each step would land, click nothing |
| `run --goal "..."` | run the loop; dry run unless `--live` |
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
llama.cpp, vLLM), `gemini` (a key you supply), `openai` (any compatible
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
tests/              the test suite: python -m unittest discover -s tests -t .
docs/               design notes: architecture, uia, voice, models
```

## Limits worth knowing

- One monitor at a time, chosen with `--monitor`. The executor takes the
  capture's own origin, so clicks land on the captured monitor; the mapping is
  unit-tested but has not been run on a real two-screen setup.
- DXGI frames carry no mouse cursor; GDI capture does not include it either.
- Rotated displays are refused by the DXGI backend rather than captured sideways.
- UI Automation sees the foreground window and its descendants, on the control
  view, up to a depth and node cap.
- Verification proves the screen changed where the step said it would. It does
  not prove the change was the right one; that is the model's judgement on the
  next frame.
- Windows 10/11 for the real backends. Everything else runs anywhere.

## License

MIT. See [LICENSE](LICENSE).

The approach follows existing open-source computer-use projects; attribution is added as code from those approaches lands. Not affiliated with OpenAI or any other project.
