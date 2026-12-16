"""Microphone capture on Windows through winmm waveIn.

Small, synchronous and dependency-free: open the default input device, hand it
one buffer, start it, poll until the talk key is released (or the cap is hit),
stop, and hand back WAV bytes. If the device cannot be opened the recorder
reports itself unavailable instead of failing the run.
"""
from __future__ import annotations

import ctypes
import io
import sys
import threading
import time
import wave
from ctypes import wintypes as w

if sys.platform != "win32":
    raise ImportError("handglide.voice_win is Windows-only")

winmm = ctypes.WinDLL("winmm", use_last_error=True)

WAVE_MAPPER = 0xFFFFFFFF
WAVE_FORMAT_PCM = 1
CALLBACK_NULL = 0
WHDR_DONE = 0x00000001
MMSYSERR_NOERROR = 0
SAMPLE_RATE = 16000
CHANNELS = 1
BITS = 16


class WAVEFORMATEX(ctypes.Structure):
    _fields_ = [("wFormatTag", w.WORD), ("nChannels", w.WORD), ("nSamplesPerSec", w.DWORD),
                ("nAvgBytesPerSec", w.DWORD), ("nBlockAlign", w.WORD), ("wBitsPerSample", w.WORD),
                ("cbSize", w.WORD)]


class WAVEHDR(ctypes.Structure):
    _fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", w.DWORD),
                ("dwBytesRecorded", w.DWORD), ("dwUser", ctypes.c_size_t),
                ("dwFlags", w.DWORD), ("dwLoops", w.DWORD),
                ("lpNext", ctypes.c_void_p), ("reserved", ctypes.c_size_t)]


class WindowsWaveInRecorder:
    name = "winmm"

    def __init__(self, sample_rate: int = SAMPLE_RATE) -> None:
        self.sample_rate = sample_rate
        self._device = ctypes.c_void_p()
        self._opened = False
        self._last_error = ""
        self._open()

    def _open(self) -> None:
        fmt = WAVEFORMATEX(
            wFormatTag=WAVE_FORMAT_PCM, nChannels=CHANNELS, nSamplesPerSec=self.sample_rate,
            nAvgBytesPerSec=self.sample_rate * CHANNELS * BITS // 8,
            nBlockAlign=CHANNELS * BITS // 8, wBitsPerSample=BITS, cbSize=0,
        )
        device = ctypes.c_void_p()
        result = winmm.waveInOpen(ctypes.byref(device), WAVE_MAPPER, ctypes.byref(fmt),
                                  None, None, CALLBACK_NULL)
        if result != MMSYSERR_NOERROR:
            self._last_error = f"waveInOpen returned {result}"
            return
        self._device = device
        self._opened = True

    @property
    def available(self) -> bool:
        return self._opened

    def record(self, max_seconds: float = 12.0, stop_event=None) -> bytes:
        if not self._opened:
            from .voice import VoiceUnavailable

            raise VoiceUnavailable(f"no microphone: {self._last_error or 'device not opened'}")
        block = CHANNELS * BITS // 8
        frames = int(self.sample_rate * max_seconds)
        buffer = ctypes.create_string_buffer(frames * block)
        header = WAVEHDR(lpData=ctypes.cast(buffer, ctypes.c_void_p), dwBufferLength=frames * block)
        winmm.waveInPrepareHeader(self._device, ctypes.byref(header), ctypes.sizeof(WAVEHDR))
        winmm.waveInAddBuffer(self._device, ctypes.byref(header), ctypes.sizeof(WAVEHDR))
        started = time.monotonic()
        winmm.waveInStart(self._device)
        try:
            while time.monotonic() - started < max_seconds:
                if stop_event is not None and stop_event.is_set():
                    break
                time.sleep(0.02)
        finally:
            winmm.waveInStop(self._device)
            winmm.waveInReset(self._device)
            winmm.waveInUnprepareHeader(self._device, ctypes.byref(header), ctypes.sizeof(WAVEHDR))
        recorded = int(header.dwBytesRecorded)
        audio = buffer.raw[:recorded]
        output = io.BytesIO()
        with wave.open(output, "wb") as handle:
            handle.setnchannels(CHANNELS)
            handle.setsampwidth(BITS // 8)
            handle.setframerate(self.sample_rate)
            handle.writeframes(audio)
        return output.getvalue()

    def close(self) -> None:
        if self._opened:
            try:
                winmm.waveInClose(self._device)
            except Exception:  # noqa: BLE001
                pass
            self._opened = False


class WindowsKeyWaiter:
    """Hold-to-talk key: F9 by default, polled through GetAsyncKeyState."""

    def __init__(self, vk: int = 0x78, poll_s: float = 0.02) -> None:
        from . import platform_win as pw

        self.pw = pw
        self.vk = vk  # 0x78 = F9
        self.poll_s = poll_s

    def _down(self) -> bool:
        return bool(self.pw.user32.GetAsyncKeyState(self.vk) & 0x8000)

    def wait_for_press(self, timeout: float = 10.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self._down():
                return True
            time.sleep(self.poll_s)
        return False

    def wait_for_release(self, timeout: float = 10.0) -> bool:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if not self._down():
                return True
            time.sleep(self.poll_s)
        return False
