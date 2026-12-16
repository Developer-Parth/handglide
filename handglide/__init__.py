"""handglide: an open-source computer-use agent for Windows.

The package is split so the parts that do not need Windows or a model can be
run and tested anywhere:

    actions.py    the JSON action schema
    frame.py      frame buffers, fast pixel diff, PNG writer
    capture/      screen capture backends (DXGI, GDI, simulated)
    execute/      action executors (dry-run, simulated, SendInput)
    overlay.py    where the next action would land, drawn
    verify.py     settle + did-it-change verification
    loop.py       capture -> decide -> act -> verify
    model/        the one seam a model plugs into
"""

__version__ = "0.1.0"
