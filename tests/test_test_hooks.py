"""The test-only deal rigging keeps the 40 cards and is off unless asked for."""
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from engine.game_state import create_initial_state  # noqa: E402
from ui import test_hooks  # noqa: E402


class RigTests(unittest.TestCase):
    def test_rig_moves_cards_and_keeps_the_deck(self):
        st = create_initial_state(seed=7)
        before = sorted(map(str, st.deck + st.table_cards + [c for p in st.players for c in p.hand]))
        want = [test_hooks.parse("7♦"), test_hooks.parse("3♣")]
        test_hooks.rig_state(st, {0: want}, [test_hooks.parse("7♣")])
        self.assertEqual(st.players[0].hand[:2], want)
        self.assertEqual(st.table_cards, [test_hooks.parse("7♣")])
        after = sorted(map(str, st.deck + st.table_cards + [c for p in st.players for c in p.hand]))
        self.assertEqual(before, after)

    def test_off_by_default_and_in_production(self):
        os.environ.pop("CHKOBBA_TEST_HOOKS", None)
        self.assertFalse(test_hooks.enabled(False))
        os.environ["CHKOBBA_TEST_HOOKS"] = "1"
        try:
            self.assertTrue(test_hooks.enabled(False))
            self.assertFalse(test_hooks.enabled(True))
        finally:
            os.environ.pop("CHKOBBA_TEST_HOOKS", None)


if __name__ == "__main__":
    unittest.main()
