# handglide quickstart

Python 3.10 or newer. Nothing to install: standard library only.

```
cd handglide
```

## 1. See what works on this machine

```
python -m handglide check
```

Plain lines, one per capability: which capture backend worked and how fast a
frame was, whether SendInput is ready, whether UI Automation can see the
foreground window, whether the overlay draws, whether the stop key is armed,
whether voice is available, and which models are configured. Nothing is clicked.

## 2. See where it would act, without acting

```
python -m handglide plan --script examples/demo.json --out plan.png
```

Draws numbered markers where each step would land and writes the picture to
`plan.png`. Nothing is clicked. On Windows add `--overlay` to a run to see the
same markers on the screen itself.

## 3. Let it act

```
python -m handglide run --goal "open Notepad and type hello" --live
```

Without `--live` the same command is a dry run. **F12 stops a live run**: it is
checked before every single input event.

## 4. Talk to it

```
set HANDGLIDE_STT_CMD=C:\tools\whisper\main.exe -m C:\tools\whisper\ggml-base.en.bin -f {wav} -otxt -of {out} -nt
python -m handglide voice
python -m handglide run --voice --live
```

`{wav}` is filled with the recording, `{out}` with a path the command writes
`.txt` to. Any local speech-to-text command works; nothing is downloaded, no
account is created and nothing is sent anywhere.

## 5. Pick a model

| flag | what it needs | cost |
| --- | --- | --- |
| `--model stub` | a script (`--script examples/demo.json`) | free, no network |
| `--model local` | a local server: Ollama, LM Studio, llama.cpp or vLLM | free, offline |
| `--model gemini` | `HANDGLIDE_GEMINI_KEY`, a key you already have | free tier exists |
| `--model openai` | `HANDGLIDE_BASE_URL`, `HANDGLIDE_MODEL`, `HANDGLIDE_API_KEY` | whatever you pay |

handglide never creates a key, an account or a card.

## 6. Tests

```
python -m unittest discover -s tests -t .
```
