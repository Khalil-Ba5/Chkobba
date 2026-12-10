"""The app version: the git short hash and the commit date ("a1b2c3d ·
2026-12-10"). Shown small on the profile (Settings), sent with feedback and
bug reports, and in /health and Sentry (the hash).

Where it comes from:
- the hash: RENDER_GIT_COMMIT / APP_VERSION when set (the deployed commit),
  else git, else the VERSION file the build writes (tools/write_version.py);
- the date: from git or the VERSION file, when they are about that same
  commit (else none).
Read once per process: a deploy restarts it.
"""
from __future__ import annotations

import os
import re
import subprocess
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
VERSION_FILE = ROOT / "VERSION"
_LINE = re.compile(r"^([0-9a-f]{4,40})(?:\s+(\d{4}-\d{2}-\d{2}))?$")


def _parse(text: str) -> tuple[str, str] | None:
    m = _LINE.match((text or "").strip())
    return (m.group(1)[:7], m.group(2) or "") if m else None


def from_git() -> tuple[str, str] | None:
    try:
        out = subprocess.run(["git", "log", "-1", "--format=%h %cs"], cwd=ROOT, capture_output=True,
                             text=True, timeout=3).stdout
    except Exception:
        return None
    return _parse(out)


def _from_file() -> tuple[str, str] | None:
    try:
        return _parse(VERSION_FILE.read_text(encoding="utf-8"))
    except OSError:
        return None


@lru_cache(maxsize=1)
def info() -> dict:
    """{"hash": "a1b2c3d", "date": "2026-12-10"} ("" when unknown)."""
    env = (os.environ.get("RENDER_GIT_COMMIT") or os.environ.get("APP_VERSION") or "").strip()
    found = [g for g in (from_git(), _from_file()) if g]
    if env:
        sha = env[:7]
        date = next((d for h, d in found if h and sha.startswith(h[:7])), "")
        return {"hash": sha, "date": date}
    if found:
        return {"hash": found[0][0], "date": found[0][1]}
    return {"hash": "unknown", "date": ""}


def label() -> str:
    """"a1b2c3d · 2026-12-10" (or the hash alone)."""
    v = info()
    return f"{v['hash']} · {v['date']}" if v["date"] else v["hash"]
