# Voice: push-to-talk into the same text the loop takes

Voice produces a line of text. That line is the goal the loop runs on, exactly
as if it had been typed, so nothing downstream knows or cares where it came
from.

```
python -m handglide voice                     # hear one instruction, print it
python -m handglide run --voice --live        # take the goal by voice and act
python -m handglide voice --demo "do a thing" # print a canned transcript
```

## Two interfaces, so it can be tested without a microphone

| interface | job | real implementation | stand-in |
| --- | --- | --- | --- |
| `AudioSource` | record while the talk key is held, return WAV bytes | `voice_win.WindowsWaveInRecorder` (winmm `waveIn`) | `StubAudioSource` |
| `Transcriber` | WAV bytes to text | `voice.CommandTranscriber` (any local command) | `StubTranscriber` |

`PushToTalk` glues them: hold the key, speak, release, get an `Utterance`.
`ScriptedKeyWaiter` drives it in tests, `WindowsKeyWaiter` drives it with F9 on
a real machine.

## Free and local

The transcriber runs a command you point it at, and reads its stdout or the
`.txt` it writes. whisper.cpp is the obvious choice because it is free, runs on
the CPU and keeps everything on the machine:

```
set HANDGLIDE_STT_CMD=C:\tools\whisper\main.exe -m C:\tools\whisper\ggml-base.en.bin -f {wav} -otxt -of {out} -nt
```

handglide does not download it, install it, or sign anything up. If no command
is configured, `check` says voice is unavailable and typing still works.

## Details that matter

- Recording is capped (`max_seconds`, 12 s by default) so a stuck key cannot
  record forever.
- The transcript is flattened to one line and capped at 400 characters, so a
  stray recording cannot flood the loop.
- An empty transcript is not an utterance; the loop is not started with it.
