/* The 1v1 waiting screen (play.html #waiting-screen): timer, bot offer,
   sharing, quick phrases. ChkWait.fmt / ChkWait.elapsed are pure and
   unit-tested (tests/test_wait_screen.py).

   The timer counts from the server's elapsed seconds (data-elapsed) and this
   page's own monotonic clock, so a phone whose clock is wrong can never show
   a negative or jumbled time ("Waiting - 3s" was the old bug). */
(function (root) {
    'use strict';

    var W = {
        /** Seconds as "m:ss" (digits only, same in every language). */
        fmt: function (sec) {
            sec = Math.floor(Number(sec));
            if (!isFinite(sec) || sec < 0) sec = 0;
            var m = Math.floor(sec / 60), s = sec % 60;
            return m + ':' + (s < 10 ? '0' : '') + s;
        },
        /** Seconds waited: the server's count at page load plus time since. */
        elapsed: function (serverElapsed, loadedAtMs, nowMs) {
            var base = Math.max(0, Math.floor(Number(serverElapsed) || 0));
            var since = Math.max(0, (Number(nowMs) - Number(loadedAtMs)) / 1000);
            return base + Math.floor(since);
        }
    };
    root.ChkWait = W;

    function now() { return (root.performance && performance.now) ? performance.now() : Date.now(); }
    var doc = root.document;
    if (!doc) return;

    function init() {
        var ws = doc.getElementById('waiting-screen');
        if (!ws) return;
        var ps = {};
        try { ps = JSON.parse(doc.getElementById('page-state').textContent) || {}; } catch (e) {}
        var loaded = now();
        var serverElapsed = +ws.dataset.elapsed || 0;
        var offerAfter = +ws.dataset.botOfferAfter || 20;

        // ── Timer and, for Find a game, the bot offer ──
        var timerEl = doc.getElementById('waiting-timer');
        var offer = doc.getElementById('wait-bot-offer');
        function tick() {
            var sec = W.elapsed(serverElapsed, loaded, now());
            if (timerEl) timerEl.textContent = W.fmt(sec);
            if (offer && offer.hidden && sec >= offerAfter && !ws.classList.contains('wait-matched')) offer.hidden = false;
        }
        tick();
        setInterval(tick, 1000);

        // ── Copy / share ──
        var copied = doc.getElementById('wait-copied');
        function showCopied() {
            if (!copied) return;
            copied.hidden = false;
            clearTimeout(showCopied._t);
            showCopied._t = setTimeout(function () { copied.hidden = true; }, 6000);
        }
        function copy(url) {
            if (root.navigator.clipboard && root.navigator.clipboard.writeText) {
                root.navigator.clipboard.writeText(url).then(showCopied, showCopied);
            } else { showCopied(); }
        }
        var copyBtn = doc.getElementById('copy-invite-btn');
        if (copyBtn) copyBtn.addEventListener('click', function () { copy(copyBtn.dataset.url); });
        var shareBtn = doc.getElementById('share-link-btn');
        if (shareBtn) shareBtn.addEventListener('click', function () {
            root.ChkShare.shareOrCopy(shareBtn.dataset.url).then(function (how) {
                if (how === 'copied') showCopied();
            });
        });
        if (copied && !copied.hidden) setTimeout(function () { copied.hidden = true; }, 6000);

        // ── Players online (Find a game): the same rule as the home, refreshed ──
        // The server decides (MIN_ONLINE_TO_SHOW, /api/online "show"); nothing here
        // shows the pill on its own.
        var pill = doc.getElementById('online-pill'), pillLabel = doc.getElementById('online-label');
        if (pill && pillLabel && root.fetch) {
            setInterval(function () {
                if (ws.classList.contains('wait-matched')) return;
                root.fetch('/api/online').then(function (r) { return r.json(); }).then(function (d) {
                    if (root.t) pillLabel.innerHTML = root.t('home.online_html', { count: +d.online || 0 });
                    pill.hidden = d.show === false;
                }).catch(function () {});
            }, 30000);
        }

        // ── Someone joined: status, chat, no more bot offer ──
        function matched() {
            ws.classList.add('wait-matched');
            if (offer) offer.hidden = true;
            var chat = doc.getElementById('waiting-chat');
            if (chat) chat.hidden = false;
        }
        if (root.Game && root.Game.on) {
            root.Game.on('room_player_joined', function (d) {
                if (d && d.guest_id && ps && d.guest_id !== ps.guest_id) matched();
            });
            root.Game.on('quick_chat', function (d) {
                var list = doc.getElementById('chat-messages');
                var chat = doc.getElementById('waiting-chat');
                if (!list || !chat || ws.classList.contains('hidden')) return;
                var b = chat.querySelector('[data-quick="' + d.id + '"]');
                if (!b) return;
                var row = doc.createElement('div');
                var mine = ps && d.seat === ps.my_seat;
                row.className = 'chat-msg' + (mine ? ' self-msg' : '');
                var n = doc.createElement('span');
                n.className = 'chat-name';
                var names = doc.querySelectorAll('#wp-' + d.seat + ' .waiting-player-name');
                n.textContent = names.length ? names[0].textContent : '';
                row.appendChild(n);
                row.appendChild(doc.createTextNode(b.textContent.trim()));
                list.appendChild(row);
                list.scrollTop = list.scrollHeight;
            });
        }
        var quick = doc.querySelectorAll('.wait-quick-btn');
        quick.forEach(function (b) {
            b.addEventListener('click', function () {
                var sock = root.Game && root.Game.socket;
                if (!sock || !ps) return;
                sock.emit('quick_chat', { room_id: ps.room_id, id: b.dataset.quick });
                quick.forEach(function (x) { x.disabled = true; });          // the server's 2.5 s cooldown
                setTimeout(function () { quick.forEach(function (x) { x.disabled = false; }); }, 2600);
            });
        });

        // ── Find a game: "Invite a friend instead" = a friends table ──
        var inv = doc.getElementById('invite-instead-btn');
        if (inv) inv.addEventListener('click', function () {
            inv.disabled = true;
            var csrf = (doc.querySelector('meta[name="csrf-token"]') || {}).content || '';
            function post(url, body) {
                return fetch(url, { method: 'POST', credentials: 'same-origin', headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(Object.assign({ _csrf_token: csrf }, body || {})) }).then(function (r) { return r.json(); });
            }
            post('/api/rooms/cancel_queue')
                .then(function () { return post('/api/rooms/' + ps.room_id + '/cancel'); })
                .then(function () { return post('/api/rooms/invite', { target_score: +ws.dataset.targetScore || 11 }); })
                .then(function (d) { root.location.href = d.room_id ? '/play/' + d.room_id : '/'; })
                .catch(function () { root.location.href = '/'; });
        });
    }

    if (doc.readyState === 'loading') doc.addEventListener('DOMContentLoaded', init);
    else init();
})(typeof window !== 'undefined' ? window : this);
