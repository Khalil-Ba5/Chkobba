"""Phones held sideways get a "turn your phone upright" screen (css/rotate.css,
js/rotate.js); tablets and desktops never do, and the game is not touched."""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from team_helpers import web  # noqa: F401  (sets up the app)

ROOT = Path(__file__).resolve().parent.parent
CSS = (ROOT / "ui/static/css/rotate.css").read_text(encoding="utf-8")
JS = (ROOT / "ui/static/js/rotate.js").read_text(encoding="utf-8")


class RotateOverlayTests(unittest.TestCase):
    def test_only_short_landscape_touch_screens(self):
        self.assertRegex(CSS, r"#chk-rotate\s*\{\s*display:\s*none;")
        q = re.search(r"@media\s*([^{]*max-height[^{]*)\{", CSS).group(1)
        for part in ("orientation: landscape", "max-height: 500px", "hover: none", "pointer: coarse"):
            self.assertIn(part, q)
        self.assertIn("max-height: 500px", JS, "the script uses the same query")

    def test_the_game_is_never_paused_or_disconnected(self):
        for word in ("disconnect", "socket", "close(", "pause"):
            self.assertNotIn(word, JS.replace("nothing is paused or disconnected", ""))

    def test_every_player_page_includes_it(self):
        app = web.app
        c = app.test_client()
        for path in ("/", "/lobby", "/profile", "/team"):
            html = c.get(path, follow_redirects=True).get_data(as_text=True)
            self.assertIn("css/rotate.css", html, path)
            self.assertIn("js/rotate.js", html, path)

    def test_text_in_every_language(self):
        for lang in ("en", "fr", "ar-TN"):
            d = json.loads((ROOT / "locales" / f"{lang}.json").read_text(encoding="utf-8"))
            self.assertTrue(d["rotate"]["title"].strip() and d["rotate"]["body"].strip(), lang)


if __name__ == "__main__":
    unittest.main()
