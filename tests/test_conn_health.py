"""Connection health (services/conn_health.py): counts by reason, in-game
reconnects, per-game numbers, the pages' summaries, the admin panel."""
from __future__ import annotations

from unittest import mock

from tests.admin_helpers import AdminTestCase
from tests.test_web import Player, WebTestCase, app, events, sockets, web  # noqa: F401  (sets up the test DB)
from models.db import get_connection
from services import conn_health as CH


def wipe():
    CH.reset()
    conn = get_connection()
    try:
        for t in ("conn_counts", "conn_reconnects", "conn_games", "conn_clients", "conn_samples"):
            conn.execute(f"DELETE FROM {t}")
        conn.commit()
    finally:
        conn.close()


class Base(WebTestCase):
    def setUp(self):
        super().setUp()
        wipe()
        self.addCleanup(CH.reset)

    def counts(self):
        CH.flush()
        conn = get_connection()
        try:
            out = {}
            for r in conn.execute("SELECT key, n FROM conn_counts"):
                out[r["key"]] = out.get(r["key"], 0) + int(r["n"])
            return out
        finally:
            conn.close()


class ReasonTests(Base):
    def test_engineio_reasons_map_to_ours(self):
        for reason in ("client disconnect", "transport close", "ping timeout", "transport error",
                       "server disconnect", None):
            CH.socket_opened()
            CH.socket_closed(reason, in_game=reason == "ping timeout")
        CH.shutting_down()
        CH.socket_closed("transport close", in_game=True)
        c = self.counts()
        self.assertEqual((c["disc.client_closed"], c["disc.ping_timeout"], c["disc.transport_error"],
                          c["disc.server"], c["disc.server_shutdown"]), (3, 1, 1, 1, 1))
        self.assertEqual((c["disc_in_game.ping_timeout"], c["disc_in_game.server_shutdown"]), (1, 1))
        self.assertEqual(c["connect"], 6)

    def test_a_real_socket_counts_a_connect_and_its_disconnect(self):
        p = Player()
        sock = p.socket()
        sock.disconnect()
        c = self.counts()
        self.assertEqual(c.get("connect"), 1)
        self.assertEqual(sum(v for k, v in c.items() if k.startswith("disc.")), 1)


class GameTests(Base):
    def test_drop_and_rejoin_mid_game_counts_one_reconnect_with_its_time(self):
        a, b, room_id, manager = self.room_1v1()
        sa = a.socket()
        sa.emit("game_join", {"room_id": room_id})
        with mock.patch("time.time", return_value=1_000_000.0):
            sa.disconnect()
        blob = app.game_store.get(room_id)
        self.assertEqual(blob["conn"]["d"], 1)
        self.assertEqual(blob["conn"]["kind"], "friends")
        with mock.patch("time.time", return_value=1_000_004.5):
            sa2 = a.socket()
            sa2.emit("game_join", {"room_id": room_id})
        self.assertEqual(app.game_store.get(room_id)["conn"]["r"], 1)
        CH.flush()
        conn = get_connection()
        try:
            rows = [tuple(r) for r in conn.execute("SELECT ms, kind FROM conn_reconnects")]
        finally:
            conn.close()
        self.assertEqual(rows, [(4500, "friends")])
        self.assertEqual(self.counts()["reconnect"], 1)

    def test_a_finished_match_is_counted_once_with_its_numbers(self):
        a, b, room_id, manager = self.room_1v1()
        sa = a.socket()
        sa.emit("game_join", {"room_id": room_id})
        sa.disconnect()
        a.socket().emit("game_join", {"room_id": room_id})
        manager = self.load(room_id)
        manager.match_scores = [12, 3]
        self.play_out_round(manager)
        self.assertEqual(manager.phase, web.GamePhase.MATCH_OVER)
        self.assertNotIn("conn", app.game_store.get(room_id))      # a rematch starts from zero
        p = CH.panel(24)
        self.assertEqual(p["kinds"]["friends"]["games"], 1)
        self.assertEqual((p["total"]["disc"], p["total"]["reco"], p["total"]["with_disc"]), (1, 1, 1))
        self.assertEqual(p["total"]["pct_disc"], 100.0)

    def test_bot_taking_the_seat_is_counted(self):
        a, b, room_id, manager = self.room_1v1()
        sa = a.socket()
        sa.emit("game_join", {"room_id": room_id})
        sa.disconnect()
        with mock.patch.object(web.socketio, "sleep"):
            sockets._reconnect_timeout(room_id, 0, a.guest_id, app.game_store)
        self.assertEqual(app.game_store.get(room_id)["conn"]["bot"], 1)
        self.assertEqual(self.counts()["bot_took_seat"], 1)

    def test_a_stale_move_is_counted_as_refused(self):
        a, b, room_id, manager = self.room_1v1()
        sa = a.socket()
        sa.emit("game_join", {"room_id": room_id})
        move = manager.state.legal_moves()[0]
        sa.emit("play_card", {"room_id": room_id, "card": web.card_to_data(move.played_card), "captures": [],
                              "turn_key": "0:0:9:old"})
        self.assertEqual(self.counts().get("reject.stale_turn"), 1)


class SummaryTests(Base):
    def test_summary_is_stored_without_the_player(self):
        p = Player()
        r = p.post("/api/conn/summary", rtt_ms=84, reconnects=2, taps_blocked=1, standalone=True,
                   transport="websocket")
        self.assertEqual(r.status_code, 200)
        CH.flush()
        conn = get_connection()
        try:
            rows = [tuple(x) for x in conn.execute(
                "SELECT rtt_ms, reconnects, standalone, transport, taps_blocked FROM conn_clients")]
        finally:
            conn.close()
        self.assertEqual(rows, [(84, 2, 1, "websocket", 1)])
        panel = CH.panel(24)
        self.assertEqual((panel["clients"]["rtt_median"], panel["clients"]["standalone_pct"]), (84, 100.0))

    def test_bad_summaries_are_refused(self):
        p = Player()
        self.assertEqual(p.http.post("/api/conn/summary", json={"rtt_ms": 5}).status_code, 403)
        self.assertEqual(p.http.post("/api/conn/summary", json=[1], headers={}).status_code, 403)
        r = p.post("/api/conn/summary", rtt_ms="fast", transport="carrier-pigeon")
        self.assertEqual(r.status_code, 200)       # odd values are dropped, the rest kept
        CH.flush()
        conn = get_connection()
        try:
            self.assertEqual([tuple(x) for x in conn.execute("SELECT rtt_ms, transport FROM conn_clients")],
                             [(None, "unknown")])
        finally:
            conn.close()


class SampleTests(Base):
    def test_a_minute_sample_and_the_lag_numbers(self):
        with CH._lock:
            CH._lags.extend([1.0, 2.0, 3.0, 250.0])
        CH._take_sample()
        p = CH.panel(24)
        self.assertEqual(p["lag"]["worst_ms"], 250.0)
        self.assertEqual(len(p["trend"]), 1)
        self.assertIsNotNone(CH.rss_mb())

    def test_nothing_is_lost_when_the_database_is_down(self):
        CH.count("connect", 3)
        with mock.patch("models.db.get_connection", side_effect=RuntimeError("down")):
            self.assertFalse(CH.flush())
        self.assertEqual(self.counts()["connect"], 3)


class PanelPageTests(AdminTestCase):
    def setUp(self):
        super().setUp()
        wipe()

    def test_owner_sees_the_panel_for_both_periods(self):
        CH.count("disc.ping_timeout", 2)
        CH._games.append((__import__("time").time(), "random", 2, 1, 1))
        c = self.signed_in()
        for h in ("24", "168"):
            html = c.get(f"/admin/connection?h={h}").get_data(as_text=True)
            self.assertIn("Connection health", html)
            self.assertIn("Ping timeout", html)
            self.assertIn("1v1 Find a game", html)
            self.assertIn("games where a bot took a seat", html)
