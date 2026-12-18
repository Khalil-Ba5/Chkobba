/* Sharing a table link: the phone's own share sheet on phones (Web Share
   API), the clipboard elsewhere. Used by the home page ("Create table &
   share") and the waiting screens. */
(function (root) {
    'use strict';
    var S = {
        isPhone: function () {
            return !!(root.matchMedia && root.matchMedia('(pointer: coarse)').matches
                      && root.matchMedia('(max-width: 900px)').matches && root.navigator.share);
        },
        /* The text sent with a table link. A "?l=fr" on the link picks the language of the
           preview card (a crawler has no cookie); English is the default and needs none. */
        message: function (url) {
            var lang = (root.document && root.document.documentElement.lang) || 'en';
            if (lang !== 'en' && url.indexOf('?') < 0) url += '?l=' + encodeURIComponent(lang);
            return root.t ? root.t('play.whatsapp_text', { url: url }) : url;
        },
        /** Share (phones) or copy (desktop). Resolves to 'shared', 'copied' or 'none'. */
        shareOrCopy: function (url) {
            if (S.isPhone()) {
                return root.navigator.share({ text: S.message(url) })
                    .then(function () { return 'shared'; }, function () { return 'none'; });
            }
            if (root.navigator.clipboard && root.navigator.clipboard.writeText) {
                return root.navigator.clipboard.writeText(url)
                    .then(function () { return 'copied'; }, function () { return 'none'; });
            }
            return Promise.resolve('none');
        }
    };
    root.ChkShare = S;
})(window);
