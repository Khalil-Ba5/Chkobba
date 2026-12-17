"""Run CPU-heavy work (the computer's move search) off the event loop.

Under eventlet (serve.py patches threads) every green thread shares one OS
thread: a pure-Python search that never yields stops every socket on the
instance while it runs. Measured at 0.5 CPU, a "hard" computer move held the
loop for p95 178 ms, up to 357 ms (REPORT.md, Part 5).

``run`` hands the call to eventlet's pool of real OS threads (``tpool``) and
waits for it as a green thread, so other players keep being served. Two
settings matter, both measured at 0.5 CPU with 4 computer games at once
(worst event-loop lag):
- on the loop: 463 ms; in a thread: 260 ms. The search still holds the GIL,
  and the loop gets it back only every 5 ms (Python's switch interval);
- switch interval 1 ms: 69 ms;
- and **one search at a time**: 46 ms, and computer moves are also quicker
  (p95 131 ms instead of 402). Searches side by side only split the same CPU
  and take the GIL from the loop more often.

Without eventlet's patching (tests, ``python ui/app.py`` on Windows) the call
is made directly, as before.

The caller passes a private copy of what the search reads (``state.clone()``):
the real thread must never see the game change under it.
"""
from __future__ import annotations

import sys
from typing import Any, Callable

SWITCH_INTERVAL_S = 0.001
_one_at_a_time = None


def _patched() -> bool:
    try:
        from eventlet import patcher
    except ImportError:
        return False
    return patcher.is_monkey_patched("thread")


def run(fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
    """``fn(*args, **kwargs)`` in a real thread under eventlet, else directly.
    Exceptions are raised here, in the caller's green thread."""
    global _one_at_a_time
    if not _patched():
        return fn(*args, **kwargs)
    from eventlet import semaphore, tpool
    if _one_at_a_time is None:
        sys.setswitchinterval(SWITCH_INTERVAL_S)
        _one_at_a_time = semaphore.Semaphore(1)
    with _one_at_a_time:
        return tpool.execute(fn, *args, **kwargs)
