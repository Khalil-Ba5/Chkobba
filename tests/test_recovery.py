"""Saved accounts, part 4: the recovery code, and signing in with it on another
browser (switch, or keep / merge when this browser has progress)."""
from __future__ import annotations

import os
import re
from unittest import mock

from tests.test_web import Player, WebTestCase, app, web  # noqa: F401  (sets up the test DB)
from tests.admin_helpers import audit_rows
from models.db import get_connection
from models.social import add_mutual_friends, is_friend
from services import accounts, rate_limit, recovery, stats


def win(gid, key, **kw):
    kw.setdefault("result", "W")
    stats.record_game(gid, match_key=f"{gid}-{key}", mode="solo", category="bot", opponents=["Brahim"],
                      my_score=11, opp_score=4, **kw)


class CodeTests(WebTestCase):
    def test_format_and_normalize(self):
        code = recovery.new_code()
        self.assertRegex(code, r"^[2-9A-HJKMNP-Z]{4}-[2-9A-HJKMNP-Z]{4}-[2-9A-HJKMNP-Z]{4}$")
        self.assertEqual(recovery.normalize(" k7q2 m4p9-xr3t "), "K7Q2M4P9XR3T")
        self.assertIsNone(recovery.normalize("K7Q2-M4P9-XR3"))
        self.assertIsNone(recovery.normalize("O0I1-M4P9-XR3T"))          # look-alikes are never in a code

    def test_stored_hashed_and_encrypted(self):
        p = Player()
        code = p.post("/api/account/recovery", action="create").get_json()["code"]
        norm = recovery.normalize(code)
        conn = get_connection()
        try:
            row = dict(conn.execute("SELECT code_hash, code_enc FROM recovery_codes WHERE guest_id = ?",
                                    (p.guest_id,)).fetchone())
        finally:
            conn.close()
        self.assertNotIn(norm, row["code_hash"] + row["code_enc"])
        self.assertEqual(recovery.decrypt(row["code_enc"]), norm)
        self.assertIsNone(recovery.decrypt(row["code_enc"][:-4] + "AAAA"))     # tampered: refused
        self.assertEqual(recovery.find(code.lower()), p.guest_id)
        self.assertIn("recovery", accounts.method_names(p.guest_id))           # a code makes a saved account

    def test_show_again_needs_a_confirmation_and_renew_replaces(self):
        p = Player()
        code = p.post("/api/account/recovery", action="create").get_json()["code"]
        self.assertEqual(p.post("/api/account/recovery", action="create").get_json()["error"], "recovery_exists")
        self.assertEqual(p.post("/api/account/recovery", action="show").get_json()["error"], "confirm_needed")
        self.assertEqual(p.post("/api/account/recovery", action="show", confirm=True).get_json()["code"], code)
        new = p.post("/api/account/recovery", action="renew", confirm=True).get_json()["code"]
        self.assertNotEqual(new, code)
        self.assertIsNone(recovery.find(code))
        self.assertEqual(recovery.find(new), p.guest_id)
        actions = [a["action"] for a in audit_rows(target_id=p.guest_id)]
        for a in ("recovery_code_new", "recovery_code_shown", "recovery_code_renew"):
            self.assertIn(a, actions)

    def test_profile_rows(self):
        p = Player()
        html = p.http.get("/settings").get_data(as_text=True)
        self.assertIn('data-action="create"', html)
        self.assertIn('id="recovery-use"', html)
        p.post("/api/account/recovery", action="create")
        html = p.http.get("/settings").get_data(as_text=True)
        self.assertIn('data-action="show"', html)
        self.assertIn('data-action="renew"', html)


class SignInTests(WebTestCase):
    def saved(self):
        owner = Player()
        win(owner.guest_id, "saved-1")
        code = owner.post("/api/account/recovery", action="create").get_json()["code"]
        return owner, code

    def test_a_new_browser_just_switches(self):
        owner, code = self.saved()
        other = Player()
        old_cookie = other.http.get_cookie("chk_id").value
        d = other.post("/api/account/recovery/use", code=code).get_json()
        self.assertEqual((d["status"], d["redirect"]), ("signed_in", "/?account=signed_in"))
        self.assertEqual(other.current_guest(), owner.guest_id)
        self.assertNotEqual(other.http.get_cookie("chk_id").value, old_cookie)
        from models import identity
        self.assertIsNone(identity.lookup(old_cookie))                       # the old token is revoked
        with other.http.session_transaction() as s:
            self.assertNotEqual(s.get("_csrf_token"), "tok")                 # a fresh session
        self.assertEqual(audit_rows("account_signin", target_id=owner.guest_id)[0]["admin"], "player")

    def test_wrong_code_is_audited(self):
        p = Player()
        r = p.post("/api/account/recovery/use", code="ZZZZ-ZZZZ-ZZZZ")
        self.assertEqual((r.status_code, r.get_json()["error"]), (400, "recovery_wrong"))
        self.assertEqual(p.current_guest(), p.guest_id)
        self.assertTrue(audit_rows("recovery_failed", target_id=p.guest_id))

    def test_progress_here_asks_keep_or_merge(self):
        owner, code = self.saved()
        other = Player()
        win(other.guest_id, "here-1")
        d = other.post("/api/account/recovery/use", code=code).get_json()
        self.assertEqual(d["status"], "choose")
        self.assertEqual(other.current_guest(), other.guest_id)               # nothing changed yet
        html = other.http.get("/profile").get_data(as_text=True)
        self.assertIn('id="merge-choice"', html)
        self.assertIn("This browser also has 1 finished game.", html)
        self.assertEqual(other.post("/api/account/choose", choice="cancel").get_json()["ok"], True)
        self.assertNotIn('id="merge-choice"', other.http.get("/profile").get_data(as_text=True))
        self.assertEqual(stats.summary(owner.guest_id)["games"], 1)

    def test_keep_switches_and_leaves_this_browsers_games_alone(self):
        owner, code = self.saved()
        other = Player()
        win(other.guest_id, "k-1")
        other.post("/api/account/recovery/use", code=code)
        d = other.post("/api/account/choose", choice="keep").get_json()
        self.assertEqual(d["redirect"], "/?account=kept")
        self.assertEqual(other.current_guest(), owner.guest_id)
        self.assertEqual(stats.summary(owner.guest_id)["games"], 1)
        self.assertEqual(stats.summary(other.guest_id)["games"], 1)           # kept, not deleted

    def test_merge_combines_stats_history_and_friends(self):
        owner, code = self.saved()
        other, pal, pal2 = Player(), Player(), Player()
        win(other.guest_id, "m-1")
        win(other.guest_id, "m-2", result="L", feats={"chk": 1})
        add_mutual_friends(other.guest_id, pal.guest_id)
        add_mutual_friends(owner.guest_id, pal2.guest_id)
        add_mutual_friends(other.guest_id, owner.guest_id)                    # never a friend of oneself
        other.post("/api/account/recovery/use", code=code)
        d = other.post("/api/account/choose", choice="merge").get_json()
        self.assertEqual(d["redirect"], "/?account=merged")
        self.assertEqual(other.current_guest(), owner.guest_id)
        st = stats.summary(owner.guest_id)
        self.assertEqual((st["games"], st["wins"]), (3, 2))
        self.assertEqual(len(stats.history(owner.guest_id)), 3)
        self.assertIn("chkobba", stats.summary(owner.guest_id)["goals_done"])
        self.assertTrue(is_friend(owner.guest_id, pal.guest_id) and is_friend(pal.guest_id, owner.guest_id))
        self.assertTrue(is_friend(owner.guest_id, pal2.guest_id))
        self.assertFalse(is_friend(owner.guest_id, owner.guest_id))
        self.assertEqual(stats.summary(other.guest_id)["games"], 0)
        from models.guests import get_guest
        self.assertEqual(get_guest(other.guest_id)["merged_into"], owner.guest_id)
        self.assertTrue(audit_rows("account_merge", target_id=owner.guest_id))

    def test_a_game_both_played_is_not_counted_twice(self):
        owner, code = self.saved()
        other = Player()
        stats.record_game(other.guest_id, match_key=f"{owner.guest_id}-saved-1", mode="solo", category="bot",
                          opponents=["Brahim"], my_score=4, opp_score=11, result="L")
        accounts.merge(other.guest_id, owner.guest_id)
        self.assertEqual(stats.summary(owner.guest_id)["games"], 1)
        self.assertEqual(len(stats.history(other.guest_id)), 1)              # stays where it was, not lost

    def test_no_merge_while_a_game_is_running(self):
        owner, code = self.saved()
        other = Player()
        win(other.guest_id, "r-1")
        other.post("/api/account/recovery/use", code=code)
        import ui.app as A
        with mock.patch.object(A, "_running_game", return_value={"url": "/play/x"}):
            r = other.post("/api/account/choose", choice="merge")
        self.assertEqual((r.status_code, r.get_json()["error"]), (409, "finish_game_first"))


class RateLimitTests(WebTestCase):
    def setUp(self):
        super().setUp()
        rate_limit._hits.clear()
        patcher = mock.patch.dict(os.environ, {"CHKOBBA_RATE_LIMITS": "1"})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(rate_limit._hits.clear)

    def test_per_ip(self):
        p = Player()
        codes = [p.post("/api/account/recovery/use", code="ZZZZ-ZZZZ-ZZZ" + c).status_code for c in "23456789"]
        self.assertEqual(codes[:5], [400] * 5)
        self.assertEqual(codes[5:], [429] * 3)
        self.assertTrue(audit_rows("recovery_limited", target_id=p.guest_id))
        other_ip = Player()
        r = other_ip.http.post("/api/account/recovery/use", json={"_csrf_token": other_ip.csrf, "code": "x"},
                               environ_base={"REMOTE_ADDR": "10.9.9.9"})
        self.assertEqual(r.status_code, 400)

    def test_everyone_together(self):
        p = Player()
        limit = rate_limit.LIMITS["recovery_all"][0]
        last = None
        for i in range(limit + 1):
            last = p.http.post("/api/account/recovery/use", json={"_csrf_token": p.csrf, "code": "x"},
                               environ_base={"REMOTE_ADDR": f"10.1.{i // 250}.{i % 250 + 1}"})
        self.assertEqual(last.status_code, 429)
        self.assertTrue(re.match(r"\d+", str(last.get_json()["retry_after"])))
