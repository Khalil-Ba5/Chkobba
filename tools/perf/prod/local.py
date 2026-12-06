"""Run one of the production scripts against a throw-away local server.

usage: python local.py <script.py> [args...]
Starts ui/app.py (CHK_APP_ROOT picks another checkout, e.g. a worktree of an
older commit, for before/after runs) on a free port with a temp database, sets
CHK_BASE, then runs the script.
"""
import os, runpy, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE); sys.path.insert(0, os.path.join(HERE, ".."))
import harness as H

port = H.free_port()
srv = H.Server(port).start()
os.environ["CHK_BASE"] = f"http://127.0.0.1:{port}"
try:
    script = sys.argv[1]
    sys.argv = [script] + sys.argv[2:]
    runpy.run_path(script if os.path.isabs(script) else os.path.join(HERE, script), run_name="__main__")
finally:
    srv.stop()
