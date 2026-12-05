"""The translation files are complete, and the server picks the right texts."""
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tools import check_locales  # noqa: E402
from ui import i18n  # noqa: E402


class LocaleFilesTests(unittest.TestCase):
    def test_every_key_in_every_language(self):
        self.assertEqual(check_locales.check(), [])

    def test_checker_script_passes(self):
        ok = subprocess.run([sys.executable, str(ROOT / "tools" / "check_locales.py")],
                            capture_output=True, text=True)
        self.assertEqual(ok.returncode, 0, ok.stdout)


class TranslateTests(unittest.TestCase):
    def test_plural_forms_follow_each_language(self):
        self.assertEqual(i18n.translate("en", "options.points", count=1), "1 pt")
        self.assertEqual(i18n.translate("en", "options.points", count=21), "21 pts")
        self.assertEqual(i18n.translate("fr", "options.points", count=0), "0 pt")     # French: 0 is "one"
        self.assertEqual(i18n.translate("ar-TN", "lobby.to_points", count=2), "على زوز نقاط")
        self.assertEqual(i18n.translate("ar-TN", "options.points", count=5), "5 نقاط")       # few
        self.assertEqual(i18n.translate("ar-TN", "options.points", count=21), "21 نقطة")     # many

    def test_digits_stay_western(self):
        self.assertIn("11", i18n.translate("ar-TN", "account.level", level=11))

    def test_language_detection(self):
        self.assertEqual(i18n.negotiate([("fr-FR", 1)]), "fr")
        self.assertEqual(i18n.negotiate([("ar", 1)]), "ar-TN")
        self.assertEqual(i18n.negotiate([("de", 1), ("en-GB", 0.5)]), "en")
        self.assertEqual(i18n.negotiate([("de", 1)]), "en")
        self.assertEqual(i18n.text_dir("ar-TN"), "rtl")

    def test_unknown_key_falls_back_to_the_key(self):
        self.assertEqual(i18n.translate("fr", "no.such.key"), "no.such.key")


if __name__ == "__main__":
    unittest.main()
