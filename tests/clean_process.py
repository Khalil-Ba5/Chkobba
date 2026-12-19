"""Playwright's sync API hangs in a process where eventlet has patched the standard library (the app tests
import ui.app, which does that). A test module that needs Playwright uses this: where eventlet is patched
it runs itself again in a clean child process and reports that one result.

    from clean_process import RUN_HERE, run_in_clean_process
    pytestmark = pytest.mark.skipif(not RUN_HERE, reason="runs in its own process")
    if not RUN_HERE:
        def test_in_a_clean_process():
            run_in_clean_process(__file__)
"""
import os
import subprocess
import sys


def _patched():
    try:
        import eventlet.patcher as p
        return bool(p.is_monkey_patched("thread") or p.is_monkey_patched("socket"))
    except Exception:
        return False


RUN_HERE = os.environ.get("CHK_CLEAN_PROCESS") == "1" or not _patched()


def run_in_clean_process(path, timeout=1500):
    env = dict(os.environ, CHK_CLEAN_PROCESS="1")
    # the browser tests run their own server on a scratch SQLite file; the shared Postgres test schema must not be touched
    env.pop("CHKOBBA_TEST_DATABASE_URL", None)
    env.pop("DATABASE_URL", None)
    r = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", path],
                       env=env, capture_output=True, text=True, timeout=timeout,
                       cwd=os.path.dirname(os.path.dirname(os.path.abspath(path))))
    assert r.returncode == 0, (r.stdout + r.stderr)[-4000:]
