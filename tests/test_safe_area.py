"""The installed iPhone app: nothing a player needs sits under the status bar /
Dynamic Island or the home indicator (tools/perf/safe_area_check.py).

Real browser: Playwright in the installed Google Chrome, an iPhone 15 viewport
in standalone mode with safe-area insets of 59 px (top) and 34 px (bottom).
Skipped where Playwright or Chrome is not installed.
"""
import os
import sys

import pytest

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
sys.path.insert(0, os.path.join(ROOT, "tools", "perf"))

playwright = pytest.importorskip("playwright.sync_api")
CHROME = os.environ.get("CHROME", r"C:\Program Files\Google\Chrome\Application\chrome.exe")
pytestmark = pytest.mark.skipif(not os.path.exists(CHROME), reason="Google Chrome is not installed")


@pytest.mark.parametrize("lang", ["fr", "ar-TN"])
def test_nothing_under_the_status_bar_or_home_indicator(lang):
    import safe_area_check as S
    res = S.run(lang)
    assert {"home", "game_1v1", "game_1v1_banner", "game_2v2", "game_2v2_banner", "game_2v2_practice"} <= set(res)
    found = S.problems(res)
    assert not found, "\n".join(found)
    # The leave button exists in every game page and starts below the inset.
    for name in ("game_1v1", "game_2v2", "game_2v2_practice"):
        assert res[name]["leave"] and res[name]["leave"]["top"] >= S.TOP
