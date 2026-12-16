"""SendInput executor: real mouse and keyboard events on Windows.

Coordinates from the model are pixels in the captured frame. They are
mapped to the virtual desktop in absolute normalized units, so a click on
the second monitor, or under DPI scaling, lands where the model saw it.
Every event is preceded by a stop-key check, so F12 stops input inside an
action rather than after it.
"""
from __future__ import annotations

import ctypes
import shutil
import subprocess
import sys
import time
from ctypes import wintypes as w

from .. import coords
from ..actions import Action, Click, Done, Key, Launch, Scroll, Type, Wait

if sys.platform != "win32":
    raise ImportError("handglide.execute.sendinput is Windows-only")

user32 = ctypes.WinDLL("user32", use_last_error=True)

INPUT_MOUSE, INPUT_KEYBOARD = 0, 1
KEYEVENTF_KEYUP, KEYEVENTF_UNICODE, KEYEVENTF_EXTENDEDKEY = 0x0002, 0x0004, 0x0001
MOUSEEVENTF_MOVE, MOUSEEVENTF_ABSOLUTE, MOUSEEVENTF_VIRTUALDESK = 0x0001, 0x8000, 0x4000
MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP = 0x0002, 0x0004
MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP = 0x0008, 0x0010
MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP = 0x0020, 0x0040
MOUSEEVENTF_WHEEL, MOUSEEVENTF_HWHEEL = 0x0800, 0x1000
WHEEL_DELTA = 120


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", w.LONG), ("dy", w.LONG), ("mouseData", w.DWORD),
                ("dwFlags", w.DWORD), ("time", w.DWORD), ("dwExtraInfo", ctypes.c_void_p)]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", w.WORD), ("wScan", w.WORD), ("dwFlags", w.DWORD),
                ("time", w.DWORD), ("dwExtraInfo", ctypes.c_void_p)]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [("uMsg", w.DWORD), ("wParamL", w.WORD), ("wParamH", w.WORD)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT), ("hi", HARDWAREINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", w.DWORD), ("union", _INPUTUNION)]


class SendInputExecutor:
    name = "sendinput"
    live = True

    def __init__(self, stop_key=None, origin=(0, 0), screen=None, settle_s: float = 0.0) -> None:
        from .. import platform_win as pw

        self.pw = pw
        self.stop_key = stop_key
        self.origin = origin
        self.settle_s = settle_s
        self.dpi_mode = pw.set_dpi_aware()
        self.virtual = pw.virtual_screen()
        self.sent = 0

    # ---- safety ---------------------------------------------------------
    def _check_stop(self) -> None:
        if self.stop_key is not None and getattr(self.stop_key, "event", None) is not None:
            if self.stop_key.event.is_set():
                from .base import StopKeyTripped

                raise StopKeyTripped("stop key is down; no further input was sent")

    def _send(self, events) -> None:
        self._check_stop()
        array = (INPUT * len(events))(*events)
        sent = user32.SendInput(len(events), ctypes.byref(array), ctypes.sizeof(INPUT))
        if sent != len(events):
            raise ctypes.WinError(ctypes.get_last_error())
        self.sent += len(events)

    # ---- coordinate mapping --------------------------------------------
    def _absolute(self, x: int, y: int):
        # frame pixels -> virtual desktop, through the one shared mapping
        return coords.to_absolute(x, y, self.origin, self.virtual)

    def _mouse(self, flags: int, x: int = 0, y: int = 0, data: int = 0) -> INPUT:
        event = INPUT(type=INPUT_MOUSE)
        event.union.mi = MOUSEINPUT(x, y, data, flags, 0, None)
        return event

    def _move(self, x: int, y: int) -> INPUT:
        nx, ny = self._absolute(x, y)
        return self._mouse(MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK, nx, ny)

    # ---- actions --------------------------------------------------------
    def perform(self, action: Action) -> None:
        if isinstance(action, Done):
            return
        if isinstance(action, Launch):
            self._launch(action)
            return
        if isinstance(action, Wait):
            time.sleep(action.ms / 1000.0)
            return
        if isinstance(action, Click):
            down, up = {
                "left": (MOUSEEVENTF_LEFTDOWN, MOUSEEVENTF_LEFTUP),
                "right": (MOUSEEVENTF_RIGHTDOWN, MOUSEEVENTF_RIGHTUP),
                "middle": (MOUSEEVENTF_MIDDLEDOWN, MOUSEEVENTF_MIDDLEUP),
            }[action.button]
            self._send([self._move(action.x, action.y)])
            for _ in range(max(1, action.clicks)):
                self._send([self._mouse(down), self._mouse(up)])
                time.sleep(0.02)
            return
        if isinstance(action, Scroll):
            self._send([self._move(action.x, action.y)])
            events = []
            if action.dy:
                events.append(self._mouse(MOUSEEVENTF_WHEEL, data=action.dy))
            if action.dx:
                events.append(self._mouse(MOUSEEVENTF_HWHEEL, data=action.dx))
            if events:
                self._send(events)
            return
        if isinstance(action, Type):
            self._type_text(action.text)
            if action.submit:
                self.perform(Key("enter"))
            return
        if isinstance(action, Key):
            self._press_keys(action.keys)
            return

    def _launch(self, action: Launch) -> None:
        """Start a program without going through the Start menu."""
        if sys.platform != "win32":
            raise RuntimeError("launching an application needs Windows")
        executable = shutil.which(action.app) or action.app
        subprocess.Popen([executable, *action.args], close_fds=True)
        time.sleep(0.4)

    def _type_text(self, text: str) -> None:
        for char in text:
            self._check_stop()
            units = char.encode("utf-16-le")  # astral chars become two code units
            for i in range(0, len(units), 2):
                scan = int.from_bytes(units[i:i + 2], "little")
                down = INPUT(type=INPUT_KEYBOARD)
                down.union.ki = KEYBDINPUT(0, scan, KEYEVENTF_UNICODE, 0, None)
                up = INPUT(type=INPUT_KEYBOARD)
                up.union.ki = KEYBDINPUT(0, scan, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP, 0, None)
                self._send([down, up])
                time.sleep(0.002)

    def _press_keys(self, keys: str) -> None:
        parts = keys.split("+")
        codes = [self.pw.key_code(p) for p in parts]
        downs = []
        for code in codes:
            event = INPUT(type=INPUT_KEYBOARD)
            event.union.ki = KEYBDINPUT(code, 0, 0, 0, None)
            downs.append(event)
        ups = []
        for code in reversed(codes):
            event = INPUT(type=INPUT_KEYBOARD)
            event.union.ki = KEYBDINPUT(code, 0, KEYEVENTF_KEYUP, 0, None)
            ups.append(event)
        self._send(downs)
        time.sleep(0.01)
        self._send(ups)

    def close(self) -> None:
        return None
