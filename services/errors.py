"""Error tracking with Sentry, on only when SENTRY_DSN is set (docs/OPERATIONS.md).

What is sent: the error, its stack trace (without local variables), the
release (the deployed commit), the environment, the route and the browser
name. What is never sent: names, guest ids, tokens, chat text, e-mail
addresses, IP addresses, cookies, headers, request bodies or query strings.
``scrub`` enforces it on every event before it leaves the server, and the
browser side (partials/error_tracking.html) does the same.
"""
from __future__ import annotations

import logging
import os
import re

logger = logging.getLogger(__name__)

FILTERED = "[filtered]"
# Anything that could identify a player or open a door: e-mail addresses, IPv4
# and IPv6 addresses, UUIDs (guest ids) and long tokens (room ids, admin token).
_PATTERNS = [
    re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"),
    re.compile(r"\b(?:[0-9a-fA-F]{1,4}:){3,7}[0-9a-fA-F]{1,4}\b"),
    re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b"),
    re.compile(r"[A-Za-z0-9_-]{16,}"),
]
_KEEP_HEADERS = ("User-Agent",)


def dsn() -> str:
    return os.environ.get("SENTRY_DSN", "").strip()


def enabled() -> bool:
    return bool(dsn())


def environment() -> str:
    return os.environ.get("SENTRY_ENVIRONMENT") or ("production" if os.environ.get("RENDER") else "development")


def release() -> str:
    from services.admin_stats import version
    return f"chkobba@{version()}"


def scrub_text(s):
    if not isinstance(s, str):
        return s
    for rx in _PATTERNS:
        s = rx.sub(FILTERED, s)
    return s


def _scrub_deep(v, depth=0):
    if depth > 8:
        return FILTERED
    if isinstance(v, str):
        return scrub_text(v)
    if isinstance(v, dict):
        return {k: _scrub_deep(x, depth + 1) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_scrub_deep(x, depth + 1) for x in v]
    return v


def scrub(event, _hint=None):
    """before_send: keep what helps fix the bug, drop everything personal."""
    event.pop("user", None)
    event.pop("server_name", None)
    req = event.get("request")
    if isinstance(req, dict):
        headers = req.get("headers") or {}
        kept = {k: v for k, v in headers.items() if k in _KEEP_HEADERS} if isinstance(headers, dict) else {}
        event["request"] = {"method": req.get("method"), "url": scrub_text((req.get("url") or "").split("?")[0]),
                            "headers": kept}
    for key in ("message", "logentry", "exception", "breadcrumbs", "extra", "contexts", "tags", "transaction"):
        if key in event:
            event[key] = _scrub_deep(event[key])
    return event


def init_backend(transport=None) -> bool:
    """Start the Python SDK when SENTRY_DSN is set. Returns whether it is on.
    *transport*: tests only (catches the events instead of sending them)."""
    if not enabled():
        return False
    try:
        import sentry_sdk
        from sentry_sdk.integrations.flask import FlaskIntegration
        from sentry_sdk.integrations.logging import LoggingIntegration
        sentry_sdk.init(
            dsn=dsn(), release=release(), environment=environment(),
            send_default_pii=False, include_local_variables=False, max_request_body_size="never",
            traces_sample_rate=0.0, before_send=scrub, before_breadcrumb=_breadcrumb,
            transport=transport,
            integrations=[FlaskIntegration(),
                          # logger.exception/error become events; plain log lines are not kept.
                          LoggingIntegration(level=None, event_level=logging.ERROR)],
        )
        logger.info("error tracking: Sentry on (%s, %s)", environment(), release())
        return True
    except Exception:
        logger.exception("error tracking: Sentry could not start")
        return False


def _breadcrumb(crumb, _hint=None):
    crumb.pop("data", None)
    if "message" in crumb:
        crumb["message"] = scrub_text(crumb["message"])
    return crumb


def browser_config() -> dict | None:
    """What the page needs to start the browser SDK (None: off)."""
    if not enabled():
        return None
    return {"dsn": dsn(), "release": release(), "environment": environment()}


# ── Test errors (admin: Settings → "Send test error to Sentry", owner only) ──
# One server exception, sent now, and one browser error, thrown by a page the
# owner is sent to once (a one-time ticket, kept 5 minutes, in this process).
# Both carry the same short id, so they are easy to find in Sentry.

TEST_TICKET_TTL = 300
_tickets: dict[str, tuple[float, bool]] = {}


class SentryTestError(RuntimeError):
    """The server exception of the test (nothing is broken)."""


def warn(message: str, context: dict) -> bool:
    """Send a warning (not an error) with *context* (no names or ids: ``scrub``
    runs on it like on every event). False when Sentry is off or it failed."""
    if not enabled():
        return False
    try:
        import sentry_sdk
        with sentry_sdk.new_scope() as scope:
            scope.set_context("details", context)
            sentry_sdk.capture_message(message, level="warning")
        return True
    except Exception:
        logger.exception("[errors] could not send a warning")
        return False


def send_server_test(test_id: str) -> bool:
    """Raise one exception and report it to Sentry. False when Sentry is off."""
    if not enabled():
        return False
    import sentry_sdk
    try:
        raise SentryTestError(f"Chkobba Sentry test (server) {test_id}")
    except SentryTestError as e:
        sentry_sdk.capture_exception(e)
    sentry_sdk.flush(timeout=5)
    return True


def new_test(server_sent: bool) -> str:
    """A short id (8 hex: kept by scrub) that opens the browser test page once."""
    import secrets
    import time
    now = time.time()
    for k in [k for k, (exp, _) in _tickets.items() if exp < now]:
        _tickets.pop(k, None)
    test_id = secrets.token_hex(4)
    _tickets[test_id] = (now + TEST_TICKET_TTL, server_sent)
    return test_id


def take_test(test_id: str) -> tuple[bool, bool]:
    """(valid, server_sent) for the page; a ticket works once."""
    import time
    exp, sent = _tickets.pop(test_id, (0.0, False))
    return exp >= time.time(), sent
