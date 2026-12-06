"""Run ui/app.py under cProfile for N seconds, then dump stats and exit.
usage: python prof_server.py <secs> <out.prof>   (PORT etc. from the environment)"""
import cProfile, os, runpy, sys
secs, out = float(sys.argv[1]), sys.argv[2]
root = os.environ.get("CHK_APP_ROOT", os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))
sys.path.insert(0, root)
sys.argv = [os.path.join(root, "ui", "app.py")]
pr = cProfile.Profile()
import eventlet
def stop():
    pr.disable(); pr.dump_stats(out); os._exit(0)
eventlet.spawn_after(secs, stop)
pr.enable()
runpy.run_path(sys.argv[0], run_name="__main__")
