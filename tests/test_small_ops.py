"""Branch small-ops, part 1: bots' names are reserved, bottom sheets close with
a swipe down, and "Continue your game" is also on the desktop home."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)
from services.names import RESERVED_BOT_NAMES, is_reserved

ROOT = Path(__file__).resolve().parents[1]


class ReservedNameTests(unittest.TestCase):
    def test_every_bot_name_in_the_code_is_reserved(self):
        from ui.app import BOT_NAMES, TEAM_SEAT_NAMES
        for name in list(BOT_NAMES) + [n for n in TEAM_SEAT_NAMES.values() if n]:
            self.assertIn(name, RESERVED_BOT_NAMES)
            self.assertTrue(is_reserved(name), name)

    def test_any_case_accents_and_spacing(self):
        for name in ("sidi daoued", "SIDI DAOUED", "Sidi-Daoued", "  sidi   daoued ", "SidiDaoued",
                     "Khalti Aicha", "khalti aïcha", "KHALTI AÏCHA", "Houcine el Kahwagi",
                     "houcine-el-kahwagi", "salah", "Sàlah", "KARIM", "Karím", "sahbi", "Brahim", "YOUSSEF"):
            self.assertTrue(is_reserved(name), name)

    def test_ar_tn_spellings(self):
        for name in ("سيدي داود", "خالتي عيشة", "خالتي عيشه", "خالتي عائشة", "حسين القهواجي",
                     "براهيم", "إبراهيم", "ابراهيم", "يوسف", "يُوسُف", "صالح", "صحبي", "كريم", "كـريم"):
            self.assertTrue(is_reserved(name), name)

    def test_other_names_are_free(self):
        for name in ("Karima", "Salah Eddine", "Brahim 27", "Sidi Bou Said", "Khalil", "Youssra", "#0427",
                     "كريمة", "صالحة"):
            self.assertFalse(is_reserved(name), name)


class ReservedNameApiTests(WebTestCase):
    def test_a_bot_name_is_refused_with_its_own_message(self):
        p = Player()
        r = p.post("/api/profile/name", name="khalti aicha")
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.get_json()["error"], "name_reserved")
        self.assertEqual(p.post("/api/profile/name", name="كريم").get_json()["error"], "name_reserved")
        self.assertEqual(p.post("/api/profile/name", name="Karima").status_code, 200)

    def test_the_message_is_translated(self):
        for lang in ("en", "fr", "ar-TN"):
            d = json.loads((ROOT / f"locales/{lang}.json").read_text(encoding="utf-8"))
            self.assertTrue(d["errors"]["name_reserved"], lang)


class SwipeSheetTests(WebTestCase):
    def test_each_sheet_has_a_drag_handle(self):
        html = Player().http.get("/").get_data(as_text=True)
        self.assertEqual(html.count('<div class="m-sheet-handle" aria-hidden="true"></div>'), 2)

    def test_swipe_down_closes_and_respects_reduced_motion(self):
        html = Player().http.get("/").get_data(as_text=True)
        self.assertIn("modes.addEventListener('touchmove'", html)
        self.assertIn("matchMedia('(prefers-reduced-motion: reduce)')", html)
        self.assertIn("if(still.matches){ closeSheet(); return; }", html)
        css = (ROOT / "ui/static/css/ux.css").read_text(encoding="utf-8")
        self.assertIn("main.home .play-card.sheet-on .m-sheet-handle {", css)


class DesktopCardsTests(unittest.TestCase):
    def test_the_sheet_close_button_stays_hidden_on_desktop(self):
        css = (ROOT / "ui/static/css/ux.css").read_text(encoding="utf-8")
        top = css[:css.index("@media (max-width: 820px)")]
        self.assertIn("main.home .m-sheet-close { display: none; }", top)        # beats .play-card-icon-btn
        self.assertIn("main.home .play-card.sheet-on .m-sheet-close { display: inline-flex;", css)


class DesktopContinueTests(WebTestCase):
    def test_the_card_is_at_the_top_outside_the_phone_block(self):
        p = Player()
        p.http.post("/team/start", data={"target_score": 11, "_csrf_token": p.csrf})
        html = p.http.get("/").get_data(as_text=True)
        self.assertEqual(html.count('id="m-continue"'), 1)
        at = html.index('id="m-continue"')
        self.assertLess(at, html.index('class="home-hero"'))
        self.assertLess(at, html.index('class="m-home"'))

    def test_desktop_shows_it(self):
        css = (ROOT / "ui/static/css/ux.css").read_text(encoding="utf-8")
        top = css[:css.index("@media (max-width: 820px) {\n    main.home { padding-top")]
        self.assertIn(".m-continue {\n    position: relative;", top)


if __name__ == "__main__":
    unittest.main()
