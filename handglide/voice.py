"""Push-to-talk: speech in, the same text the typed loop takes.

Two interfaces, so nothing here needs a microphone or a model to be tested:

    AudioSource   record() -> WAV bytes
    Transcriber   transcribe(WAV bytes) -> text

The free, local path is a speech-to-text command already on the machine, such
as whisper.cpp's main.exe with a model file; there is no paid service here and
nothing is downloaded or signed up for by this code. If neither a microphone
nor a transcriber is present, voice reports itself unavailable and typing still
works.
"""
from __future__ import annotations

import io
import os
import shlex
import subprocess
import sys
import tempfile
import threading
import time
import wave
from dataclasses import dataclass
from typing import Callable, List, Optional, Protocol, Sequence, runtime_checkable

DEFAULT_MAX_SECONDS = 12.0
DEFAULT_SAMPLE_RATE = 16000


class VoiceError(RuntimeError):
    pass


class VoiceUnavailable(VoiceError):
    pass


@runtime_checkable
class AudioSource(Protocol):
    name: str

    @property
    def available(self) -> bool:
        ...

    def record(self, max_seconds: float = DEFAULT_MAX_SECONDS, stop_event=None) -> bytes:
        ...

    def close(self) -> None:
        ...


@runtime_checkable
class Transcriber(Protocol):
    name: str

    @property
    def available(self) -> bool:
        ...

    def transcribe(self, wav: bytes) -> str:
        ...


def silent_wav(seconds: float = 0.2, rate: int = DEFAULT_SAMPLE_RATE) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(rate)
        handle.writeframes(b"\x00\x00" * int(rate * seconds))
    return buffer.getvalue()


class StubAudioSource:
    """Plays back a canned recording; used by tests and by the demo."""

    name = "stub"

    def __init__(self, wav: Optional[bytes] = None) -> None:
        self.wav = wav if wav is not None else silent_wav()
        self.records = 0

    @property
    def available(self) -> bool:
        return True

    def record(self, max_seconds: float = DEFAULT_MAX_SECONDS, stop_event=None) -> bytes:
        self.records += 1
        return self.wav

    def close(self) -> None:
        return None


class StubTranscriber:
    name = "stub"

    def __init__(self, text: str = "open the notes window") -> None:
        self.text = text
        self.calls: List[bytes] = []

    @property
    def available(self) -> bool:
        return True

    def transcribe(self, wav: bytes) -> str:
        self.calls.append(wav)
        return self.text


class CommandTranscriber:
    """Runs a local speech-to-text command and returns its text.

    The template must contain {wav} (an input file path) and may contain {out}
    (a path the command should write the transcript to, which is how whisper.cpp
    is usually called). Everything stays on the machine: no network, no account,
    no key.

    Example:
        CommandTranscriber(["C:/tools/whisper/main.exe", "-m",
                            "C:/tools/whisper/ggml-base.en.bin", "-f", "{wav}",
                            "-otxt", "-of", "{out}", "-nt"])
    """

    name = "command"

    def __init__(self, template: Sequence[str], timeout_s: float = 120.0) -> None:
        self.template = list(template)
        self.timeout_s = timeout_s

    @property
    def available(self) -> bool:
        if not self.template:
            return False
        binary = self.template[0]
        if os.path.sep in binary or (os.path.altsep and os.path.altsep in binary):
            return os.path.exists(binary)
        from shutil import which

        return which(binary) is not None

    def transcribe(self, wav: bytes) -> str:
        if not self.available:
            raise VoiceUnavailable(
                "no local speech-to-text command is configured; set HANDGLIDE_STT_CMD "
                "to a whisper.cpp or similar command line"
            )
        with tempfile.TemporaryDirectory(prefix="handglide-voice-") as tmp:
            wav_path = os.path.join(tmp, "speech.wav")
            out_base = os.path.join(tmp, "transcript")
            with open(wav_path, "wb") as fh:
                fh.write(wav)
            command = [part.replace("{wav}", wav_path).replace("{out}", out_base) for part in self.template]
            try:
                completed = subprocess.run(command, capture_output=True, text=True, timeout=self.timeout_s)
            except FileNotFoundError as exc:
                raise VoiceUnavailable(f"the transcriber command was not found: {exc}") from exc
            except subprocess.TimeoutExpired as exc:
                raise VoiceError(f"the transcriber took longer than {self.timeout_s:.0f}s") from exc
            text = (completed.stdout or "").strip()
            for candidate in (out_base + ".txt", out_base):
                if os.path.exists(candidate):
                    with open(candidate, "r", encoding="utf-8", errors="replace") as fh:
                        text = fh.read().strip() or text
                    break
            if completed.returncode != 0 and not text:
                raise VoiceError(
                    f"the transcriber exited {completed.returncode}: {completed.stderr.strip()[:200]}"
                )
            return clean_text(text)


def clean_text(text: str) -> str:
    """One line, no stray whitespace, capped so a stray recording cannot flood the loop."""
    return " ".join((text or "").split())[:400]


@dataclass
class Utterance:
    text: str
    seconds: float


class PushToTalk:
    """Hold a key, speak, release: the result is a line of text.

    key_waiter decides when recording starts and stops, so the Windows hotkey
    and a test script can both drive it.
    """

    def __init__(self, source: AudioSource, transcriber: Transcriber,
                 max_seconds: float = DEFAULT_MAX_SECONDS) -> None:
        self.source = source
        self.transcriber = transcriber
        self.max_seconds = max_seconds

    @property
    def available(self) -> bool:
        return bool(self.source.available and self.transcriber.available)

    @property
    def using_stubs(self) -> bool:
        return self.source.name == "stub" and self.transcriber.name == "stub"

    def describe(self) -> str:
        return f"audio={self.source.name} stt={self.transcriber.name} ready={self.available}"

    def listen_once(self, key_waiter=None, on_state: Optional[Callable[[str], None]] = None) -> Optional[Utterance]:
        if not self.available:
            raise VoiceUnavailable(
                "voice needs a microphone and a local speech-to-text command; typing still works"
            )
        state = on_state or (lambda _message: None)
        started = time.monotonic()
        stop_event = threading.Event()
        if key_waiter is not None:
            state("hold the talk key")
            if not key_waiter.wait_for_press(timeout=self.max_seconds + 5):
                state("no key press, nothing recorded")
                return None
            state("listening")

            def watch_release() -> None:
                key_waiter.wait_for_release(timeout=self.max_seconds)
                stop_event.set()

            threading.Thread(target=watch_release, name="handglide-ptt", daemon=True).start()
        else:
            state("listening")
            timer = threading.Timer(self.max_seconds, stop_event.set)
            timer.daemon = True  # never hold the process open for the full cap
            timer.start()
        wav = self.source.record(max_seconds=self.max_seconds, stop_event=stop_event)
        state("transcribing")
        text = clean_text(self.transcriber.transcribe(wav))
        seconds = time.monotonic() - started
        if not text:
            state("nothing recognised")
            return None
        return Utterance(text=text, seconds=seconds)

    def loop(self, on_text: Callable[[Utterance], None], key_waiter=None,
             should_stop: Optional[Callable[[], bool]] = None,
             on_state: Optional[Callable[[str], None]] = None) -> int:
        count = 0
        while should_stop is None or not should_stop():
            utterance = self.listen_once(key_waiter=key_waiter, on_state=on_state)
            if utterance is None:
                # a waiter that has run out of key presses means "stop asking"
                if key_waiter is not None and getattr(key_waiter, "exhausted", False):
                    break
                continue
            on_text(utterance)
            count += 1
        return count


class ScriptedKeyWaiter:
    """For tests and demos: a fixed sequence of press outcomes."""

    def __init__(self, presses: Optional[List[bool]] = None, release_after_s: float = 0.0) -> None:
        self.presses = list(presses or [True])
        self.release_after_s = release_after_s

    @property
    def exhausted(self) -> bool:
        return not self.presses

    def wait_for_press(self, timeout: float = 10.0) -> bool:
        return self.presses.pop(0) if self.presses else False

    def wait_for_release(self, timeout: float = 10.0) -> bool:
        if self.release_after_s:
            time.sleep(self.release_after_s)
        return True


def open_voice(command_template: Optional[Sequence[str]] = None) -> PushToTalk:
    """Build the best push-to-talk setup this machine can offer."""
    if sys.platform == "win32":
        from .voice_win import WindowsWaveInRecorder

        source: AudioSource = WindowsWaveInRecorder()
    else:
        source = StubAudioSource()
    template = list(command_template or [])
    if not template:
        env = os.environ.get("HANDGLIDE_STT_CMD", "").strip()
        if env:
            template = shlex.split(env, posix=(sys.platform != "win32"))
    transcriber: Transcriber = CommandTranscriber(template) if template else StubTranscriber()
    return PushToTalk(source, transcriber)
