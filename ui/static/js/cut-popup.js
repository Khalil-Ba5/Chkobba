/* The deck-cut popup's choices (index.html and play.html): the instruction
   and one line under each choice saying what it does. The lines follow the
   engine (engine/game_state.py apply_opening_deal_from_cut); the rule itself
   is not changed here. */
(function (root) {
    'use strict';
    root.ChkCut = {
        actionsHtml: function () {
            function opt(id, cls, label, help) {
                return '<button type="button" class="btn-deal cut-opt' + cls + '" id="' + id + '">'
                    + '<span class="cut-opt-label">' + label + '</span>'
                    + '<small class="cut-opt-help">' + help + '</small></button>';
            }
            return '<p class="cut-choice-lead">' + t('cut.choose_hint') + '</p>'
                + '<div class="cut-choice-actions">'
                + opt('cut-keep-btn', '', t('cut.keep'), t('cut.keep_help'))
                + opt('cut-discard-btn', ' btn-secondary', t('cut.discard'), t('cut.discard_help'))
                + '</div>';
        }
    };
})(window);
