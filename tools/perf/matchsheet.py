"""The "Ce match" sheet on phones: a long opponent name is cut with an ellipsis, every
figure stays visible, only the last two moves are listed. 375 and 390 px, fr and ar-TN.
    python tools/perf/matchsheet.py OUTDIR"""
import json, os, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import appshots as A  # noqa: E402
import harness as H  # noqa: E402

LONG = "Sidi Daoued Abdelkader Ben Salah"
JS = r"""(function(){var tb=document.querySelector('.qc-stats'); if(!tb) return null;
 var box=tb.getBoundingClientRect(), sheet=document.getElementById('qc-match').getBoundingClientRect();
 var cells=[...tb.querySelectorAll('td')].map(function(td){var r=td.getBoundingClientRect(); return [td.textContent.trim(), r.left>=sheet.left-1&&r.right<=sheet.right+1&&r.width>8]});
 var th=[...tb.querySelectorAll('thead th')].map(function(h){return [h.textContent.trim(), h.scrollWidth>h.clientWidth+1]});
 return {table:[Math.round(box.left),Math.round(box.right)], sheet:[Math.round(sheet.left),Math.round(sheet.right)], cells:cells, th:th,
         moves:document.querySelectorAll('#qc-moves li:not(.qc-empty)').length, hscroll:document.documentElement.scrollWidth>innerWidth}})()"""

def main():
    port = H.free_port(); base = f"http://127.0.0.1:{port}"
    srv = H.Server(port, extra_env={"CHKOBBA_TEST_HOOKS": "1"}).start()
    res = {}
    try:
        for w, h in ((375, 667), (390, 844)):
            for lang in ("fr", "ar-TN"):
                c = A.player(base, w, h, lang)
                H.go(c, base, "/", 1.5)
                c.js("document.getElementById('solo-form').submit()"); time.sleep(4)
                A.keep_cut(c); time.sleep(5)
                A.play_moves(c, 4)
                c.js("document.getElementById('last-move-top').click()"); time.sleep(0.8)
                c.js("(function(){var t=document.querySelectorAll('.qc-stats thead th'); t[2].textContent=%s;})()" % json.dumps(LONG)); time.sleep(0.3)
                res[f"{w}_{lang}"] = c.js(JS)
                c.shot(os.path.join(A.OUT, f"match_{w}_{lang}.png"))
                H.cleanup(); H.PROCS.clear()
        print(json.dumps(res, indent=0), flush=True)
    except BaseException:
        import traceback; traceback.print_exc()
    finally:
        sys.stdout.flush(); H.cleanup(); srv.stop(); os._exit(0)

main()
