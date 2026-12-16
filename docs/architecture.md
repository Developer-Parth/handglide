# handglide design notes

Short notes on the decisions that are not obvious from the code.

## Frames

A frame is `width x height x 4` bytes of BGRA, rows top-down. That is exactly
what a DXGI staging texture hands back once the row pitch is stripped, and it
is what GDI `GetDIBits` gives with a negative `biHeight`. One buffer format
means the diff code, the PNG writer and the overlay never care which backend
produced the frame.

## Comparing frames without being slow

A per-pixel Python loop over 1920x1080 is about 2 million iterations, roughly a
second. The diff instead compares the buffers with `==` first (identical frames,
the common case in a settle loop, cost a memcmp) and otherwise XORs them as
Python big integers and counts zero 32-bit words with `array.count(0)`.

Measured on one Linux dev box, 1920x1080:

| operation | p50 |
| --- | --- |
| diff, frames identical | 0.6 ms |
| diff, full frame changed | 25 ms |
| diff, 300x200 region | 0.9 ms |
| 16x16 change map | 16 ms |
| PNG encode for the model | 44 ms |

So the per-step cost is dominated by the PNG the model looks at, not by the
verification maths.

```python
x = int.from_bytes(a, "little") ^ int.from_bytes(b, "little")
arr = array.array("I"); arr.frombytes(x.to_bytes(n, "little"))
changed = len(arr) - arr.count(0)
```

`change_ratio` returns changed pixels over total pixels for a rectangle, and
`change_blocks` runs the same thing over a 16x16 grid so a failed step can say
*where* the screen changed instead of only *that* it did.

## Settle

After an action, frames are grabbed until two consecutive frames differ by less
than `settle_eps`, and have stayed that way for `settle_ms`. This is the only
way to know a UI finished animating when all you have is pixels. The cost is
that a deliberately slow animation can look settled between frames; raising
`settle_ms` fixes that at the price of latency.

## Verification is scoped

A click that lands on the wrong window still changes the screen, so "did
anything change" is not a useful check. Every step carries the region that had
to change and the fraction of it (`min_ratio`). A step passes only if that
region changed that much. `no_change` is the inverse and is how a step asserts
that a dialog did *not* appear.

Three failures in a row stop the run. Nothing about that is model-specific: the
loop counts verdicts, not opinions.

## Coordinates and DPI

`set_dpi_aware()` runs before any window is created, per-monitor-v2 first. The
captured frame is therefore in physical pixels for the chosen monitor, and
SendInput maps frame coordinates to the virtual desktop in absolute normalized
units (`MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_VIRTUALDESK`). Without the DPI call
every coordinate drifts on a scaled display.

## One coordinate space, not two

A frame's pixels start at (0,0) at the top-left of the captured monitor; the
screen's pixels start at (0,0) at the top-left of the virtual desktop. Those are
the same point only when the captured monitor is the primary one. Rather than
let both sides assume zero, `handglide/coords.py` owns the conversion and the
executor is built with the origin the capture reports (`origin_of(capture)`), so
a click at frame pixel (100, 50) lands at origin + (100, 50) on whatever monitor
was captured. The mapping is pure arithmetic with no ctypes in it, which is why
a fake capture with a non-zero origin can test it on any machine.

## DXGI through raw vtables

ctypes has no COM support, so the duplication path calls vtable slots
directly. A wrong slot does not raise, it calls a different method, so every
slot is written out with the interface it belongs to and the ordering it came
from:

- `ID3D11DeviceContext`: Map 14, Unmap 15, CopyResource 47 (d3d11.h declaration
  order, as published in vtable dumps and in the go-mswin/d3d11 slot table)
- `ID3D11Device`: CreateTexture2D 5, and the immediate context comes straight
  out of `D3D11CreateDevice`, so its slot is never needed
- `ID3D11Texture2D`: GetDesc 10 (IUnknown 0-2, DeviceChild 3-6, Resource 7-9)
- `IDXGIOutput1`: DuplicateOutput 19 (after IDXGIOutput's 12 methods)
- `IDXGIOutputDuplication`: GetDesc 7, AcquireNextFrame 8, ReleaseFrame 11

`handglide selftest --backend dxgi` is the check on real hardware. GDI exists
precisely so a wrong guess there costs a flag, not a day.

## The overlay draws the same pixels as the preview

`overlay.render_overlay` returns a transparent-background frame with the
markers on it. The Windows overlay blits that buffer with
`UpdateLayeredWindow` and `ULW_ALPHA`; the PNG preview composites the same
drawing onto a screenshot. So the drawing code that is tested on a Linux box is
the drawing code that runs on screen, and the preview is not an approximation
of the overlay.

## Safety

- `run` is a dry run unless `--live` is passed.
- Off-frame targets are rejected before input is sent.
- F12 is checked before every input event.
- The overlay window is `WS_EX_TRANSPARENT`, so clicks pass through it; it can
  never swallow the click the agent is about to make.
- The model adapter never creates accounts, keys or payments.
- Every Win32 function a Windows module calls has its `restype` and `argtypes`
  declared once, next to the structs. Handles are pointer-sized on 64-bit
  Windows, and a function left on ctypes' default of C int either truncates the
  handle it returns or refuses the handle it is given. `tests/test_win_prototypes.py`
  reads the Windows modules' source on any platform and fails if a call has no
  full prototype, so the gap cannot come back unnoticed.

## A run always ends with a verdict

`AgentLoop.run` returns a report whatever happens. `stopped` is never empty,
and every step carries a verdict, a rejection, or the name of the exception
that ended it, so a run cannot go quiet with nothing to show. An exception
inside the loop is recorded against its step as `RuntimeError: ...` and ends
the run with that reason instead of escaping as a traceback. Steps refused
before input are counted separately as `rejected`, next to `failed`, and a run
where every step was rejected says so on its verdict line; it still counts as
success, because a person pressing F12 has not had a failure. `--max-seconds`
(300 s by default) is the ceiling: it is checked between steps and passed into
the settle wait, so a screen that keeps changing ends the run with
"time limit of 300s reached" rather than waiting on the step cap.
