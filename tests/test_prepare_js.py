"""ChkAnim.prepare() (ui/static/js/chkobba-anim.js): the first deal waits for
it, so it must settle, at the latest at its cap, even when something it waits
for never loads. Run in headless Chrome (tools/perf/harness.py); skipped
without Chrome."""
import os
import sys
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "tools", "perf"))
JS = os.path.join(ROOT, "ui", "static", "js")


def _chrome():
    import harness as H
    return H if os.path.exists(H.CHROME) else None


@unittest.skipUnless(_chrome(), "Chrome is not installed")
class PrepareJsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.H = _chrome()
        cls.c = cls.H.browser(w=390, h=844)
        # A felt for the warm-up, and sounds that never finish loading.
        cls.c.js("document.body.innerHTML='<div class=\"felt\"></div>';"
                 "window.ChkAudio={ready:function(){return new Promise(function(){});}}; 1")
        for name in ("table-constants.js", "chkobba-anim.js"):
            cls.c.js(open(os.path.join(JS, name), encoding="utf-8").read() + "\n;1")

    @classmethod
    def tearDownClass(cls):
        cls.H.cleanup()

    def wait(self, expr, cap=5.0):
        end = time.time() + cap
        while time.time() < end:
            v = self.c.js(expr)
            if v is not None:
                return v
            time.sleep(0.05)
        self.fail("timed out: " + expr)

    def test_prepare_settles_at_its_cap(self):
        self.c.js("window.__p=null; var t=performance.now();"
                  "ChkAnim.prepare(300).then(function(ok){ window.__p=[ok, performance.now()-t]; }); 1")
        ok, ms = self.wait("window.__p")
        self.assertFalse(ok, "the sounds never load, so the cap ends the wait")
        self.assertGreaterEqual(ms, 290)
        self.assertLess(ms, 1000)

    def test_when_prepared_runs_the_deal_once(self):
        self.c.js("window.__n=0; ChkAnim.whenPrepared(function(){ window.__n++; }, 200); 1")
        self.assertEqual(self.wait("window.__n || null"), 1)
        time.sleep(0.3)
        self.assertEqual(self.c.js("window.__n"), 1)

    def test_warm_up_leaves_nothing_behind(self):
        # Removed two animation frames after it is drawn (a busy machine may take a while).
        self.assertEqual(self.wait("document.querySelectorAll('.fx-banner,.opp-reveal-card').length === 0 || null"), True)


if __name__ == "__main__":
    unittest.main()
