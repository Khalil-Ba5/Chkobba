"""M9: a new 2v2 round must not be overwritten by the last move's capture.

Opens the 2v2 page against bots and drives a second table object on it
(ChkTeamTable.create): an opponent's capture starts, and a new round arrives
while that capture still plays (1.3 s later by default: the card is turned
over and on its way to the pile). From then on no card of the old table may
show again, the new round's cards must come one by one (dealt, never several
at once), and the new table must end up all there.

Before the fix the capture's timer drew the old table over the new deal, and
the new cards then appeared all together with no flight (M9).

usage: python m9check.py <port> [delay_ms]    prints one JSON line: {"ok": bool, ...}
"""
import os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import harness as H  # noqa: E402

PORT = int(sys.argv[1])
DELAY = int(sys.argv[2]) if len(sys.argv) > 2 else 1300
BASE = f"http://127.0.0.1:{PORT}"

DRIVE = r"""(async () => {
  const V0 = JSON.parse(document.getElementById('team-state').textContent);
  const clone = o => JSON.parse(JSON.stringify(o));
  const have = (V0.table_slots || []).filter(s => s && s.card);
  if (!have.length || !(V0.counts && V0.counts['1'] > 0)) return JSON.stringify({ ok: false, why: 'no table card or no back at seat 1' });
  const used = new Set([].concat(V0.hand || [], have.map(s => s.card)));
  const ranks = ['A','2','3','4','5','6','7','Q','J','K'], suits = ['♦','♥','♠','♣'];
  const free = [];
  ranks.forEach(r => suits.forEach(s => { if (!used.has(r + s)) free.push(r + s); }));
  // Seat 1 takes the first table card with a card from its hand.
  const taken = have[0].card, played = free.shift();
  const after = clone(V0.table_slots).map(s => (s && s.card === taken) ? null : s);
  const ev = { seat: 1, played: played, captured: [taken], chkobba: false, haya: false, dealt: false,
               table_slots: after, your_hand: V0.hand, counts: Object.assign({}, V0.counts, { '1': V0.counts['1'] - 1 }),
               last_action: { seat: 1, played: played, captured: [taken] } };
  const viewA = Object.assign(clone(V0), { table_slots: after, your_turn: false, current_seat: 2 });
  // The new round: four new table cards.
  const fresh = free.splice(0, 4);
  const viewB = Object.assign(clone(V0), { table_slots: fresh.map((c, i) => ({ card: c, table_index: i })),
                                           your_turn: false, current_seat: 1 });
  const t = window.ChkTeamTable.create({ view: viewA, play: function () {} });
  t.run([ev], viewA);
  await new Promise(r => setTimeout(r, DELAY_MS));
  t.freshRound(viewB, [], viewB);
  // Watched every 50 ms: from the new round on, no card of the old table
  // may show again, new cards come at most one per sample, and at the end
  // the new table is all there.
  const visible = () => Array.from(document.querySelectorAll('#table-cards .table-card:not(.table-slot-empty)'))
    .filter(e => getComputedStyle(e).visibility !== 'hidden').map(e => e.dataset.cardStr).sort();
  const want = fresh.slice().sort(), stray = [], timeline = [];
  let seen = [], most = 0;
  for (let k = 1; k <= 100; k++) {
    await new Promise(r => setTimeout(r, 50));
    const v = visible();
    v.forEach(c => { if (want.indexOf(c) < 0 && stray.indexOf(c) < 0) stray.push(c); });
    const added = v.filter(c => want.indexOf(c) >= 0 && seen.indexOf(c) < 0);
    most = Math.max(most, added.length);
    if (JSON.stringify(v) !== JSON.stringify(seen)) timeline.push(k * 50 + ' ms: ' + v.join(' '));
    seen = v;
  }
  const shown = visible();
  return JSON.stringify({ ok: !stray.length && most <= 1 && JSON.stringify(shown) === JSON.stringify(want),
                          stray: stray, most_at_once: most, shown: shown, want: want, taken: taken,
                          timeline: timeline });
})()"""


def main():
    srv = H.Server(PORT).start()
    try:
        c = H.browser(w=390, h=844, mobile=True)
        H.set_name(c, BASE, "Khalil")
        H.go(c, BASE, "/team", 2)
        c.js("document.querySelector('form[action$=\"/team/start\"]').submit()")
        time.sleep(6)
        print(c.js(DRIVE.replace("DELAY_MS", str(DELAY)), timeout=60), flush=True)
    finally:
        H.cleanup(); srv.stop(); os._exit(0)


if __name__ == "__main__":
    main()
