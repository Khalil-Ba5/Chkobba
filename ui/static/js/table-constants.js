/* Every duration of card movement, in one place (window.ChkTableConst).
   Loaded before js/chkobba-anim.js, which reads them; the motion lab
   (tools/motion) and the tests read them too, so a flight's real duration is
   always checked against the number written here.

   Rules (REPORT.md "Motion, final"):
   - a duration is never scaled by how many moves are waiting; a backlog is
     shown one move after another (js/table-queue.js), or jumped to the current
     state once, when the page comes back from the background;
   - phones, desktop and reduced motion use the same queue; reduced motion
     only replaces the travel by a short fade of the same length class. */
(function (root) {
  'use strict';
  var K = {
    EASE: 'cubic-bezier(0.22,1,0.36,1)',
    // One play: the card travels from its hand to the table.
    PLAY_MS: 380,
    // A capture: the played card lands, is read, then everything sweeps to the pile.
    CAPTURE_TRAVEL_MS: 300, CAPTURE_HOLD_MS: 300, CAPTURE_SWEEP_MS: 430,
    CAPTURE_FLY_PER_EXTRA_MS: 30, CAPTURE_FLY_MIN_MS: 480,
    CAPTURE_SYNC_PAD_MS: 80,                 // sync buffer, not motion
    // A deal: one card at a time (flight + step between two cards).
    DEAL_FLY_MS: 320, DEAL_STEP_MS: 300,
    // Rows of cards making room.
    SHIFT_MS: 260,
    // The opponent's / computer's / partner's card: turned over where it is held, then it moves.
    BOT_REVEAL_FLIP_MS: 340,                 // must match CSS --flip-ms
    BOT_REVEAL_SETTLE_MS: 40, BOT_REVEAL_WATCHDOG_MS: 160,
    BOT_POST_REVEAL_CAPTURE_MS: 220, BOT_CHKOBBA_PRE_ANIM_MS: 440,
    OPP_CAPTURE_REVEAL_MS: 180,
    // Chkobba / 7aya.
    CHKOBBA_MS: 380, CHKOBBA_TOTAL_MS: 1200,
    // Other short motions.
    LANDING_FLIP_MS: 240, ROUND_SWEEP_MS: 560, ROUND_SWEEP_STAGGER_MS: 80, SHAKE_MS: 340,
    // The queue (js/table-queue.js).
    QUEUE_SETTLE_MS: 120,                    // after a move's last flight, before the next move starts
    QUEUE_MAX_JOB_MS: 6000,                  // a job that never settles is released (and counted)
    QUEUE_GAP_WAIT_MS: 1500,                 // wait for a missing sequence number, then ask for the state
    FAST_FORWARD_MIN_JOBS: 3                 // back from the background with more than this: jump to the state
  };
  root.ChkTableConst = K;
})(window);
