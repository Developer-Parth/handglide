"""Windows UI Automation provider, driven through a PowerShell worker.

Why PowerShell rather than raw COM: the .NET UIAutomationClient assembly ships
with Windows, its API is documented, and driving it from a small script of our
own is far less fragile than hand-indexed COM vtables. The cost is process
startup, so one worker is started and kept alive: the script reads one JSON
request per line on stdin and writes one JSON response per line on stdout, and
every call carries a deadline on this side.

Protocol (one line each way):

    {"op": "snapshot", "max_depth": 6, "max_nodes": 400}
    {"op": "invoke", "path": "0/1/2"}
    {"op": "set_value", "path": "0/1", "text": "hello"}
    {"op": "focus", "path": "0/1"}
    {"op": "ping"}

    {"ok": true, "nodes": [{path, name, control_type, automation_id, rect,
                            enabled, offscreen, depth}, ...]}
    {"ok": false, "kind": "pattern_unavailable" | "not_found" | "error",
     "error": "..."}

Nothing here runs on a machine that is not Windows; the protocol half is
tested against a stand-in worker in tests/test_uia_win.py.
"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
from typing import Any, Dict, List, Optional, Sequence

from .uia import Element, ElementNotFound, PatternUnavailable, ProviderTimeout, UiaError

POWERSHELL_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type -TypeDefinition @"
using System;
using System.Runtime.InteropServices;
public static class HandglideNative {
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
}
"@

function Type-Name($controlType) {
  if ($null -eq $controlType) { return "" }
  $name = $controlType.ProgrammaticName
  if (-not $name) { return "" }
  return ($name -replace '^ControlType\.', '')
}

# One cache request, built once: it names exactly the properties the snapshot
# reports, so a walk fetches them alongside the tree instead of asking for each
# one separately. Asking for a property outside the cache is a round trip to the
# application, and a 12-control window was costing about 80 of them.
function New-CacheRequest {
  $cache = New-Object System.Windows.Automation.CacheRequest
  $properties = @(
    [System.Windows.Automation.AutomationElement]::NameProperty,
    [System.Windows.Automation.AutomationElement]::ControlTypeProperty,
    [System.Windows.Automation.AutomationElement]::AutomationIdProperty,
    [System.Windows.Automation.AutomationElement]::BoundingRectangleProperty,
    [System.Windows.Automation.AutomationElement]::IsEnabledProperty,
    [System.Windows.Automation.AutomationElement]::IsOffscreenProperty
  )
  foreach ($property in $properties) { $cache.Add($property) }
  $cache.TreeFilter = [System.Windows.Automation.Automation]::ControlViewCondition
  return $cache
}

$script:cache = New-CacheRequest

function Collect($maxDepth, $maxNodes) {
  $nodes = New-Object System.Collections.ArrayList
  $script:map = @{}
  $hwnd = [HandglideNative]::GetForegroundWindow()
  if ($hwnd -eq [IntPtr]::Zero) { return @{ nodes = $nodes; root = $null } }
  $walker = [System.Windows.Automation.TreeWalker]::ControlViewWalker
  $root = $null
  $script:cache.Push()
  try {
    $root = [System.Windows.Automation.AutomationElement]::FromHandle($hwnd)
    if ($null -eq $root) { return @{ nodes = $nodes; root = $null } }

    function Add-Node($el, $path, $depth) {
      if ($nodes.Count -ge $maxNodes) { return }
      $cached = $el.Cached
      $rect = $null
      try {
        $bounds = $cached.BoundingRectangle
        if (-not $bounds.IsEmpty) {
          $rect = @([int]$bounds.X, [int]$bounds.Y, [int]$bounds.Width, [int]$bounds.Height)
        }
      } catch { }
      $null = $nodes.Add([ordered]@{
        path = $path
        name = [string]$cached.Name
        control_type = (Type-Name $cached.ControlType)
        automation_id = [string]$cached.AutomationId
        rect = $rect
        enabled = [bool]$cached.IsEnabled
        offscreen = [bool]$cached.IsOffscreen
        depth = $depth
      })
      $script:map[$path] = $el
      if ($depth -ge $maxDepth) { return }
      $child = $walker.GetFirstChild($el, $script:cache)
      $index = 0
      while ($null -ne $child -and $nodes.Count -lt $maxNodes) {
        Add-Node $child ("$path/$index") ($depth + 1)
        $child = $walker.GetNextSibling($child, $script:cache)
        $index = $index + 1
      }
    }

    Add-Node $root "0" 0
  } finally {
    $script:cache.Pop()
  }
  return @{ nodes = $nodes; root = $root }
}

function Respond($payload) {
  Write-Output ($payload | ConvertTo-Json -Compress -Depth 8)
  [Console]::Out.Flush()
}

while ($true) {
  $line = [Console]::In.ReadLine()
  if ($null -eq $line) { break }
  if ($line.Trim() -eq "") { continue }
  try {
    $request = $line | ConvertFrom-Json
  } catch {
    Respond @{ ok = $false; kind = "error"; error = "bad request json" }
    continue
  }
  $op = [string]$request.op
  try {
    if ($op -eq "ping") { Respond @{ ok = $true; pid = $PID }; continue }
    $depth = 6
    $nodes = 400
    if ($request.max_depth) { $depth = [int]$request.max_depth }
    if ($request.max_nodes) { $nodes = [int]$request.max_nodes }
    if ($op -eq "snapshot") {
      $state = Collect $depth $nodes
      if ($null -eq $state.root) {
        Respond @{ ok = $false; kind = "error"; error = "no foreground window" }
        continue
      }
      Respond @{ ok = $true; nodes = @($state.nodes) }
      continue
    }
    # Invoking, setting a value or focusing reuses the tree the last snapshot
    # walked. Only an unknown path pays for a fresh walk, so an action after a
    # snapshot costs no tree traversal at all.
    $path = [string]$request.path
    if (-not $script:map.ContainsKey($path)) {
      $state = Collect $depth $nodes
      if ($null -eq $state.root) {
        Respond @{ ok = $false; kind = "error"; error = "no foreground window" }
        continue
      }
    }
    $element = $script:map[$path]
    if ($null -eq $element) {
      Respond @{ ok = $false; kind = "not_found"; error = "no control at $path" }
      continue
    }
    if ($op -eq "invoke") {
      $pattern = $element.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
      $pattern.Invoke()
      Respond @{ ok = $true }
      continue
    }
    if ($op -eq "set_value") {
      $pattern = $element.GetCurrentPattern([System.Windows.Automation.ValuePattern]::Pattern)
      $pattern.SetValue([string]$request.text)
      Respond @{ ok = $true }
      continue
    }
    if ($op -eq "focus") { $element.SetFocus(); Respond @{ ok = $true }; continue }
    Respond @{ ok = $false; kind = "error"; error = "unknown op $op" }
  } catch [System.InvalidOperationException] {
    Respond @{ ok = $false; kind = "pattern_unavailable"; error = $_.Exception.Message }
  } catch {
    Respond @{ ok = $false; kind = "error"; error = $_.Exception.Message }
  }
}
"""


def _startup_kwargs() -> Dict[str, Any]:
    """Keep the worker's console off the user's screen.

    A PowerShell started from a console application can bring up its own
    console window. On a machine someone is using that is a black box flashing
    on every call, and it can take focus, which would also spoil any timing
    measured while it is up. CREATE_NO_WINDOW starts the worker with no console
    at all; it is a Windows-only flag, so nothing is added elsewhere.
    """
    if sys.platform != "win32":
        return {}
    return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}


class PowerShellUiaProvider:
    """UiTree over one long-lived PowerShell worker."""

    name = "uia-powershell"

    def __init__(self, command=None, script=None, timeout_s: float = 4.0) -> None:
        self.timeout_s = timeout_s
        self._script = script if script is not None else POWERSHELL_SCRIPT
        self._script_path = None
        if command is None:
            if sys.platform != "win32":
                raise UiaError("UI Automation through PowerShell needs Windows")
            self._script_path = self._write_script()
            command = ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy",
                       "Bypass", "-File", self._script_path]
        self.command = list(command)
        self._process = None
        self._lines = queue.Queue()
        self._stderr = []
        self._lock = threading.Lock()

    def _write_script(self) -> str:
        handle, path = tempfile.mkstemp(prefix="handglide-uia-", suffix=".ps1")
        with os.fdopen(handle, "w", encoding="utf-8") as fh:
            fh.write(self._script)
        return path

    def _start(self) -> None:
        self._process = subprocess.Popen(
            self.command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, encoding="utf-8", bufsize=1,
            **_startup_kwargs(),
        )
        threading.Thread(target=self._read_stdout, args=(self._process,), daemon=True).start()
        threading.Thread(target=self._read_stderr, args=(self._process,), daemon=True).start()

    def _read_stdout(self, process) -> None:
        try:
            for line in process.stdout:
                self._lines.put(line)
        except (ValueError, OSError):
            return  # the pipe was closed under us while stopping

    def _read_stderr(self, process) -> None:
        try:
            for line in process.stderr:
                self._stderr.append(line.rstrip())
                del self._stderr[:-20]
        except (ValueError, OSError):
            return

    def _stop(self) -> None:
        process = self._process
        self._process = None
        if process is None:
            return
        try:
            process.stdin.close()
        except Exception:  # noqa: BLE001
            pass
        try:
            process.kill()
        except Exception:  # noqa: BLE001
            pass
        try:
            process.wait(timeout=1.0)
        except Exception:  # noqa: BLE001
            pass
        for stream in (process.stdout, process.stderr):
            try:
                stream.close()
            except Exception:  # noqa: BLE001
                pass

    def last_stderr(self) -> str:
        return "\n".join(self._stderr[-5:])

    def _request(self, payload, timeout_s=None):
        deadline = self.timeout_s if timeout_s is None else timeout_s
        with self._lock:
            if self._process is None or self._process.poll() is not None:
                self._start()
            process = self._process
            assert process is not None and process.stdin is not None
            try:
                process.stdin.write(json.dumps(payload) + "\n")
                process.stdin.flush()
            except (BrokenPipeError, OSError) as exc:
                self._stop()
                raise UiaError(f"the UI Automation worker died: {exc}") from exc
            line = ""
            while not line.strip():
                try:
                    line = self._lines.get(timeout=deadline)
                except queue.Empty:
                    self._stop()  # a stuck worker is replaced, never waited on
                    raise ProviderTimeout(
                        f"UI Automation did not answer within {deadline:.2f}s") from None
        try:
            return json.loads(line)
        except json.JSONDecodeError as exc:
            raise UiaError(f"the UI Automation worker replied with junk: {line[:120]!r}") from exc

    def _call(self, payload, timeout_s=None):
        response = self._request(payload, timeout_s)
        if not response.get("ok"):
            kind = response.get("kind", "error")
            message = str(response.get("error", "UI Automation failed"))
            if kind == "pattern_unavailable":
                raise PatternUnavailable(message)
            if kind == "not_found":
                raise ElementNotFound(message)
            raise UiaError(message)
        return response

    @staticmethod
    def _element(raw):
        rect = raw.get("rect")
        path = str(raw.get("path") or "")
        try:
            index = int(path.split("/")[-1])
        except ValueError:
            index = 0
        return Element(
            name=str(raw.get("name") or ""),
            control_type=str(raw.get("control_type") or ""),
            automation_id=str(raw.get("automation_id") or ""),
            rect=tuple(rect) if rect else None,
            enabled=bool(raw.get("enabled", True)),
            offscreen=bool(raw.get("offscreen", False)),
            depth=int(raw.get("depth") or 0),
            index=index,
            path=path,
        )

    def snapshot(self, max_depth: int = 6, max_nodes: int = 400):
        response = self._call({"op": "snapshot", "max_depth": max_depth, "max_nodes": max_nodes})
        return [self._element(raw) for raw in response.get("nodes", [])]

    def invoke(self, element) -> None:
        self._call({"op": "invoke", "path": element.path})

    def set_value(self, element, text: str) -> None:
        self._call({"op": "set_value", "path": element.path, "text": text})

    def focus(self, element) -> None:
        self._call({"op": "focus", "path": element.path})

    def ping(self) -> bool:
        return bool(self._call({"op": "ping"}).get("ok"))

    def close(self) -> None:
        self._stop()
        if self._script_path:
            try:
                os.unlink(self._script_path)
            except OSError:
                pass
            self._script_path = None


def default_provider(timeout_s: float = 4.0):
    """The provider a Windows run should use: PowerShell worker, timeouts on."""
    from .uia import ThreadedProvider

    return ThreadedProvider(PowerShellUiaProvider(timeout_s=timeout_s), timeout_s=timeout_s)
