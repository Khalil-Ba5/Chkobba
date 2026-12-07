"""Fairness: hidden information and the shuffle.

- No page ever receives another player's hand or the deck (1v1 against a
  stranger, a friends room, a game against the bot), over sockets or HTTP.
  The 2v2 version of this test is in test_team_core.py.
- Dealing uses a cryptographically secure generator, on the server only.
"""
from __future__ import annotations

import ast
import random
import re
import unittest
from pathlib import Path
from unittest import mock

from team_helpers import T, web  # noqa: F401  (team_helpers sets up the app)
import ui.sockets as sockets
from engine import game_state
from engine.game_state import Card, Rank, Suit, full_deck
from engine.utils import card_to_str
from engine.heuristic_bot import get_greedy_move

app = web.app
ROOT = Path(__file__).resolve().parent.parent

_STR_TO_CARD = {card_to_str(c): c for c in full_deck()}


def cards_in(payload) -> set[Card]:
    """Every card a payload names, in any of the forms the server uses."""
    found: set[Card] = set()

    def walk(x):
        if isinstance(x, dict):
            if "suit" in x and "rank" in x:
                try:
                    found.add(Card(Suit[str(x["suit"])], Rank(int(x["rank"]))))
                except (KeyError, ValueError, TypeError):
                    pass
            for v in x.values():
                walk(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk(v)
        elif isinstance(x, str) and x in _STR_TO_CARD:
            found.add(_STR_TO_CARD[x])
    walk(payload)
    return found


def cards_in_html(html: str) -> set[Card]:
    found = {c for s, c in _STR_TO_CARD.items() if f'"{s}"' in html}
    for m in re.finditer(r'"suit":\s*"(\w+)",\s*"rank":\s*(\d+)', html):
        try:
            found.add(Card(Suit[m.group(1)], Rank(int(m.group(2)))))
        except (KeyError, ValueError):
            pass
    return found


class Browser:
    def __init__(self):
        self.http = app.test_client()
        self.http.get("/lobby")
        with self.http.session_transaction() as s:
            s.setdefault("_csrf_token", "tok")
            self.csrf, self.guest_id = s["_csrf_token"], s["guest_id"]
        self.sock = None
        self.seen: list = []

    def post(self, url, **body):
        return self.http.post(url, json={"_csrf_token": self.csrf, **body})

    def join(self, room_id):
        self.sock = web.socketio.test_client(app, flask_test_client=self.http)
        self.sock.emit("game_join", {"room_id": room_id})
        self.drain()

    def drain(self):
        got = self.sock.get_received() if self.sock else []
        self.seen.extend(got)
        return got


class Tasks:
    """Background tasks run by hand: the game ones run, the clocks do not."""
    RUN = {"_start_mp_game", "_start_bot_game", "solo_bot_pipeline", "_bg_human_play",
           "_emit_play_events"}

    def __init__(self):
        self.queue = []

    def start(self, fn, *args, **kwargs):
        self.queue.append((fn, args, kwargs))

    def run(self):
        for _ in range(200):
            if not self.queue:
                return
            fn, args, kwargs = self.queue.pop(0)
            if getattr(fn, "__name__", "") in self.RUN:
                with app.app_context():
                    fn(*args, **kwargs)


class HiddenInfoTests(unittest.TestCase):
    def setUp(self):
        self.tasks = Tasks()
        for target, attr, new in ((web.socketio, "start_background_task", self.tasks.start),
                                  (web.socketio, "sleep", lambda *_a, **_k: None),
                                  (web, "_choose_bot_move", lambda state, difficulty=None: get_greedy_move(state))):
            p = mock.patch.object(target, attr, new)
            p.start()
            self.addCleanup(p.stop)
        sockets._active_bot_pipelines.clear()

    def manager(self, room_id):
        return web.GameManager.load(room_id, app.game_store)

    def check(self, room_id, browsers: dict[int, Browser], public: set[Card]) -> int:
        """Nothing a seat received names a card hidden from it right now."""
        m = self.manager(room_id)
        if m.state is None:
            return 0
        checked = 0
        for seat, b in browsers.items():
            b.drain()
            seen = set()
            for e in b.seen:
                seen |= cards_in(e["args"])
            hidden = set(m.state.deck) | {c for s, p in enumerate(m.state.players) if s != seat for c in p.hand}
            hidden -= public
            leak = seen & hidden
            self.assertFalse(leak, f"seat {seat} received hidden cards {sorted(map(card_to_str, leak))}")
            checked += 1
        return checked

    def check_page(self, room_id, seat, b: Browser, public: set[Card]):
        m = self.manager(room_id)
        html = b.http.get(f"/play/{room_id}").get_data(as_text=True)
        hidden = set(m.state.deck) | {c for s, p in enumerate(m.state.players) if s != seat for c in p.hand}
        hidden -= public
        self.assertFalse(cards_in_html(html) & hidden, f"/play page of seat {seat} shows hidden cards")

    def public_cut(self, room_id) -> set[Card]:
        """The opening cut card is shown to both players: it is public."""
        m = self.manager(room_id)
        od = m.opening_deal or {}
        card = od.get("card")
        if isinstance(card, dict):
            return cards_in(card)
        if isinstance(card, str) and card in _STR_TO_CARD:
            return {_STR_TO_CARD[card]}
        return set()

    def play_1v1(self, room_id, browsers: dict[int, Browser]):
        self.tasks.run()
        m = self.manager(room_id)
        self.assertIsNotNone(m.state, "the game started")
        cutter = m.state.current_player
        browsers[cutter].sock.emit("cut_choice", {"room_id": room_id, "keep": "keep"})
        self.tasks.run()
        public = self.public_cut(room_id)
        checked = self.check(room_id, browsers, public)
        for seat, b in browsers.items():
            self.check_page(room_id, seat, b, public)
        for _ in range(60):
            m = self.manager(room_id)
            if m.phase != web.GamePhase.PLAYING_HUMAN:
                break
            seat = m.state.current_player
            move = m.state.legal_moves()[0]
            browsers[seat].sock.emit("play_card", {
                "room_id": room_id, "card": web.card_to_data(move.played_card),
                "captures": [web.card_to_data(c) for c in move.captured_cards],
                "turn_key": (app.game_store.get(room_id).get("turn") or {}).get("key")})
            self.tasks.run()
            checked += self.check(room_id, browsers, public)
        for seat, b in browsers.items():
            self.check_page(room_id, seat, b, public)
        self.assertGreater(checked, 30)

    def two_players(self, create_url):
        a, b = Browser(), Browser()
        room_id = a.post(create_url).get_json()["room_id"]
        self.assertEqual(b.post(f"/api/rooms/{room_id}/join").status_code, 200)
        a.join(room_id)
        b.join(room_id)
        blob = app.game_store.get(room_id)
        seat = {p["guest_id"]: p["seat"] for p in blob["players"]}
        return room_id, {seat[a.guest_id]: a, seat[b.guest_id]: b}

    def test_1v1_against_a_stranger(self):
        room_id, browsers = self.two_players("/api/rooms/public")
        self.play_1v1(room_id, browsers)

    def test_friends_room(self):
        room_id, browsers = self.two_players("/api/rooms/invite")
        self.play_1v1(room_id, browsers)

    def test_game_against_the_bot(self):
        p = Browser()
        room_id = p.post("/api/rooms/create-bot").get_json()["room_id"]
        p.join(room_id)
        self.tasks.run()
        m = self.manager(room_id)
        self.assertIsNotNone(m.state)
        if m.phase == web.GamePhase.CUT_DECISION:
            p.sock.emit("cut_choice", {"room_id": room_id, "keep": "keep"})
            self.tasks.run()
        public = self.public_cut(room_id)
        checked = 0
        for _ in range(60):
            m = self.manager(room_id)
            if m.phase != web.GamePhase.PLAYING_HUMAN or m.state.current_player != 0:
                break
            move = m.state.legal_moves()[0]
            p.sock.emit("play_card", {"room_id": room_id, "card": web.card_to_data(move.played_card),
                                      "captures": [web.card_to_data(c) for c in move.captured_cards]})
            self.tasks.run()
            checked += self.check(room_id, {0: p}, public)
        self.check_page(room_id, 0, p, public)
        html = p.http.get("/").get_data(as_text=True)          # the legacy solo page
        self.assertNotIn('"debug": true', html)
        self.assertGreater(checked, 5)


class ShuffleTests(unittest.TestCase):
    def test_real_deals_use_the_secure_generator(self):
        self.assertIsInstance(game_state.deal_rng(), random.SystemRandom)
        self.assertNotIsInstance(game_state.deal_rng(7), random.SystemRandom, "a seed is for tests only")

    def test_dealing_never_touches_the_predictable_generator(self):
        """Every way a game is dealt still works with random.random & co. broken."""
        def boom(*_a, **_k):
            raise AssertionError("dealing used the predictable random module")
        a, b = Browser(), Browser()
        room_id = a.post("/api/rooms/invite").get_json()["room_id"]
        self.assertEqual(b.post(f"/api/rooms/{room_id}/join").status_code, 200)
        names = ("random", "shuffle", "randint", "randrange", "choice", "sample", "getrandbits", "Random")
        with mock.patch.multiple(random, **{n: boom for n in names}):
            game_state.create_team_initial_state()
            game_state.create_initial_state()
            m = web.GameManager.create_mp(room_id, 11, app.game_store, 0)
            m.commit_opening_cut_choice(True, 0)
            m.next_round()
            with app.test_request_context("/"):
                g = web.TeamGame.create("fair-team", 11, "easy")
            self.assertEqual(len(g.state.deck), 24)
            blob = {"room_id": "fair-online", "seats": [{"guest_id": str(i)} for i in range(4)], "target": 11}
            with mock.patch.object(T, "_snapshot_lineup", lambda b: None):
                T.start_match(blob, 0.0, shuffle=True)
        app.game_store.delete(room_id)
        app.game_store.delete("fair-team")

    def test_no_dealing_code_calls_the_random_module(self):
        """Static check: the server's dealing code never calls random.<fn>()
        or an unseeded random.Random(); only deal_rng() (seeded = tests)."""
        files = ["engine/game_state.py", "ui/app.py", "ui/sockets.py", "ui/team_online.py"]
        bad = []
        for f in files:
            tree = ast.parse((ROOT / f).read_text(encoding="utf-8"))
            parents = {}
            for node in ast.walk(tree):
                for child in ast.iter_child_nodes(node):
                    parents[child] = node
            for node in ast.walk(tree):
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and isinstance(node.func.value, ast.Name) and node.func.value.id == "random"):
                    continue
                if node.func.attr == "SystemRandom":
                    continue
                fn = node
                while fn in parents and not isinstance(fn, ast.FunctionDef):
                    fn = parents[fn]
                if node.func.attr == "Random" and getattr(fn, "name", "") == "deal_rng":
                    continue
                bad.append(f"{f}:{node.lineno} random.{node.func.attr}()")
        self.assertEqual(bad, [])

    def test_pages_never_shuffle_or_deal(self):
        """The browser only draws what the server sends: no Math.random next to a deck."""
        bad = []
        for js in (ROOT / "ui" / "static" / "js").rglob("*.js"):
            for i, line in enumerate(js.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if "Math.random" in line and re.search(r"deck|shuffle|deal|hand\b", line, re.I):
                    bad.append(f"{js.name}:{i}")
        self.assertEqual(bad, [])


if __name__ == "__main__":
    unittest.main()
