"""Build step (render.yaml): write VERSION ("<short hash> <commit date>") so the
running app knows its version even without .git (services/version.py).
Falls back to RENDER_GIT_COMMIT and today's date (the build date)."""
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from services.version import VERSION_FILE, from_git  # noqa: E402

got = from_git()
if not got:
    sha = (os.environ.get("RENDER_GIT_COMMIT") or "").strip()[:7]
    got = (sha, datetime.now(timezone.utc).strftime("%Y-%m-%d")) if sha else None
if got:
    VERSION_FILE.write_text(f"{got[0]} {got[1]}\n", encoding="utf-8")
    print("VERSION:", VERSION_FILE.read_text(encoding="utf-8").strip())
else:
    print("VERSION: unknown (no git, no RENDER_GIT_COMMIT)")
