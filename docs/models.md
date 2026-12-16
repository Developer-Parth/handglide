# Models: one seam, four adapters

Everything above the adapter is model-agnostic. The loop only asks
`ModelAdapter.decide(observation)` for the next `Decision`, so the same code
runs against a script, a local server, or a hosted model.

| `--model` | class | what it needs | cost |
| --- | --- | --- | --- |
| `stub` | `model/stub.py` | a JSON script via `--script` | free, no network |
| `local` | `model/local.py` | a server on localhost: Ollama (11434), LM Studio (1234), llama.cpp (8080) or vLLM (8000) | free, offline |
| `gemini` | `model/gemini.py` | `HANDGLIDE_GEMINI_KEY`, a key you already have | free tier exists |
| `openai` | `model/openai_compatible.py` | `HANDGLIDE_BASE_URL`, `HANDGLIDE_MODEL`, `HANDGLIDE_API_KEY` | whatever you pay |

handglide never creates a key, an account or a card, and never signs anything
up. If no adapter is configured, `stub` is always available: that is how the
loop is tested end to end with no key and no network.

## What every adapter must produce

One JSON object per step: a `thought`, one `action` from the schema, and an
`expect` that says which region has to change and by how much. A reply that
does not parse is retried once with the parse error attached, then abandoned
rather than guessed at.

## Local first

`--model local` is the cheapest real option: it costs nothing, works offline,
and keeps the screen on your machine. Set `HANDGLIDE_LOCAL_MODEL` if the server
serves more than one model, or `HANDGLIDE_LOCAL_URL` and `HANDGLIDE_LOCAL_MODEL`
to skip discovery. Any vision-capable model the server has pulled will do.

## Gemini

The free tier exists but changes. The model name is configuration, not a
constant:

```
set HANDGLIDE_GEMINI_KEY=...
set HANDGLIDE_GEMINI_MODEL=gemini-2.0-flash
python -m handglide run --goal "..." --model gemini --live
```

If the default model is no longer offered on the free tier, set the env var to
whatever your account lists.
