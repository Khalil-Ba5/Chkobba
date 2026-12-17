"""The server's own life: background database work, and stopping gracefully.

Background database work (``later``)
    Writes that must not hold up a move (game results at the end of a match,
    a leaver's forfeit) run here, one after another in the order given, on a
    background worker. With CHKOBBA_WRITE_BEHIND=0 (the tests) they run at
    once. ``flush()`` waits until they are done.

Graceful shutdown (``drain``)
    On SIGTERM (Render stops the old instance after a deploy; SIGBREAK on
    Windows; ``POST /__test/drain`` in the test hooks):
      1. ``draining`` turns on: no new game starts and no move is taken here
         (the pages keep their move and send it again to the new instance);
      2. every page is told "server_restart" (it shows "Mise à jour du
         serveur, reconnexion…" and reconnects after a random 0.3-3 s);
      3. the rooms waiting to be saved and the background writes are flushed
         (the new instance loads each room from the database at first use);
      4. the sockets are closed and the process exits.
    It must finish within Render's 30 s.
"""
from __future__ import annotations

import logging
import os
import queue
import threading
import time

logger = logging.getLogger(__name__)

DRAIN_FLUSH_S = 15.0          # at most this long to save the rooms
_q: "queue.Queue" = queue.Queue()
_worker = None
_worker_lock = threading.Lock()
_busy = 0
draining = False
_drain_started = False


def _inline() -> bool:
    return os.environ.get("CHKOBBA_WRITE_BEHIND", "1") == "0"


def later(fn, *args, **kwargs) -> None:
    """Run fn(*args, **kwargs) on the background worker (in order)."""
    global _worker, _busy
    if _inline():
        fn(*args, **kwargs)
        return
    with _worker_lock:
        _busy += 1
        if _worker is None:
            _worker = threading.Thread(target=_work, name="db-later", daemon=True)
            _worker.start()
    _q.put((fn, args, kwargs))


def _work() -> None:
    global _busy
    while True:
        fn, args, kwargs = _q.get()
        try:
            fn(*args, **kwargs)
        except Exception:
            logger.exception("[lifecycle] background write failed: %s", getattr(fn, "__name__", fn))
        finally:
            with _worker_lock:
                _busy -= 1


def pending() -> int:
    with _worker_lock:
        return _busy


def flush(timeout: float = 10.0) -> bool:
    end = time.monotonic() + timeout
    while pending() and time.monotonic() < end:
        time.sleep(0.05)
    return pending() == 0


def drain(socketio, store, *, exit_process: bool = True, reason: str = "deploy") -> dict:
    """Stop this instance gracefully (see the module notes). Returns what it did."""
    global draining, _drain_started
    if _drain_started:
        return {"already": True}
    _drain_started = True
    draining = True
    t0 = time.monotonic()
    from services import conn_health
    conn_health.shutting_down()
    logger.warning("[lifecycle] stopping (%s): no new games or moves; saving %d room(s)",
                   reason, getattr(store, "pending", lambda: 0)())
    try:
        socketio.emit("server_restart", {"reason": reason, "retry_min_ms": 300, "retry_max_ms": 3000})
    except Exception:
        logger.exception("[lifecycle] could not tell the pages")
    socketio.sleep(0.3)                       # let the message leave before the sockets close
    saved = store.flush(DRAIN_FLUSH_S) if hasattr(store, "flush") else True
    later_done = flush(5.0)
    conn_health.flush()
    out = {"saved": saved, "background_done": later_done, "left": getattr(store, "pending", lambda: 0)(),
           "seconds": round(time.monotonic() - t0, 2)}
    logger.warning("[lifecycle] stopped: %s", out)
    try:
        srv = getattr(socketio, "server", None)
        if srv is not None:
            for sid in list(getattr(srv.eio, "sockets", {}).keys()):
                try:
                    srv.eio.disconnect(sid)
                except Exception:
                    pass
    except Exception:
        logger.exception("[lifecycle] could not close the sockets")
    # A clock or the computer may have moved since: save that too (a newer
    # save by the new instance wins anyway: the room versions).
    if hasattr(store, "flush"):
        store.flush(3.0)
    flush(2.0)
    # Hand the rooms over: the new instance takes them at once (no lease to wait out).
    if hasattr(store, "release"):
        store.release()
    if exit_process:
        for h in logging.getLogger().handlers:
            try:
                h.flush()
            except Exception:
                pass
        os._exit(0)
    return out


def install_signal_handlers(socketio, store) -> None:
    """SIGTERM (and SIGBREAK on Windows) start drain() on a background task."""
    import signal

    def handler(_signum, _frame):
        socketio.start_background_task(drain, socketio, store)

    for name in ("SIGTERM", "SIGBREAK"):
        sig = getattr(signal, name, None)
        if sig is not None:
            try:
                signal.signal(sig, handler)
            except (ValueError, OSError):
                pass


def reset_for_tests() -> None:
    global draining, _drain_started
    draining = False
    _drain_started = False
