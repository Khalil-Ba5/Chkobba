"""Two wording rules (locales/GLOSSARY.md): "table", never "room"; "Vs bots" for
every game against bots."""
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

    def test_vs_bots_label(self):
        from services.stats import label_key
        self.assertEqual(label_key("solo", "bot"), "mode.label.solo")
        self.assertEqual(label_key("2v2", "bot"), "mode.label.bot2v2")
        self.assertEqual(label_key("2v2", "online"), "mode.label.2v2")
        for lang, word in (("en", "Vs bots"), ("fr", "Contre les bots"), ("ar-TN", "ضدّ البوتات")):
            d = json.loads((ROOT / "locales" / f"{lang}.json").read_text(encoding="utf-8"))
            self.assertEqual(d["mode"]["label"]["solo"], word)
            self.assertTrue(d["mode"]["label"]["bot2v2"].startswith(word))
            self.assertEqual(d["stats"]["filter"]["bot"], word)
        self.assertFalse([t for t in texts("en") if "Vs computer" in t])


if __name__ == "__main__":
    unittest.main()
