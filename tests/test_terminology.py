"""Two wording rules (locales/GLOSSARY.md): "table", never "room"; "the computer",
never "bot", in player-facing texts ("Vs computer" for every game against it)."""
import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def texts(lang):
    def flat(x):
        for v in x.values():
            if isinstance(v, dict):
                yield from flat(v)
            else:
                yield str(v)
    return list(flat(json.loads((ROOT / "locales" / f"{lang}.json").read_text(encoding="utf-8"))))


class TerminologyTests(unittest.TestCase):
    def test_table_never_room(self):
        for lang, pattern in (("en", r"\brooms?\b"), ("fr", r"\bsalles?\b"), ("ar-TN", r"بيت")):
            bad = [t for t in texts(lang) if re.search(pattern, t, re.I)]
            self.assertEqual(bad, [], lang)

    def test_vs_computer_label(self):
        from services.stats import label_key
        self.assertEqual(label_key("solo", "bot"), "mode.label.solo")
        self.assertEqual(label_key("2v2", "bot"), "mode.label.bot2v2")
        self.assertEqual(label_key("2v2", "online"), "mode.label.2v2")
        for lang, word in (("en", "Vs computer"), ("fr", "Contre l’ordi"), ("ar-TN", "ضدّ الكمبيوتر")):
            d = json.loads((ROOT / "locales" / f"{lang}.json").read_text(encoding="utf-8"))
            self.assertEqual(d["mode"]["label"]["solo"], word)
            self.assertTrue(d["mode"]["label"]["bot2v2"].startswith(word))
            self.assertEqual(d["stats"]["filter"]["bot"], word)

    def test_never_bot_for_players(self):
        for lang, pattern in (("en", r"\bbots?\b"), ("fr", r"\bbots?\b"), ("ar-TN", r"بوت")):
            bad = [t for t in texts(lang) if re.search(pattern, t.replace("{{bot}}", ""), re.I)]
            self.assertEqual(bad, [], lang)

    def test_mode_tiles_name_the_action(self):
        for lang, friends, bots in (("en", ("With friends", "Private table"), ("Vs computer", "Practice · 3 levels")),
                                    ("fr", ("Avec tes amis", "Table privée"), ("Contre l’ordi", "Entraînement · 3 niveaux")),
                                    ("ar-TN", ("إلعب مع صحابك", "طاولة خاصّة"), ("إلعب ضدّ الكمبيوتر", "تدريب · 3 مستويات"))):
            m = json.loads((ROOT / "locales" / f"{lang}.json").read_text(encoding="utf-8"))["home"]["m"]
            self.assertEqual((m["friends"], m["friends_sub"]), friends, lang)
            self.assertEqual((m["bots"], m["bots_sub"]), bots, lang)

if __name__ == "__main__":
    unittest.main()
