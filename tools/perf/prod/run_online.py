import sys, runpy
import os; sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import prodlib  # noqa: F401  (patches harness.browser)
sys.argv = ["online.py", "0", "prod", sys.argv[1] if len(sys.argv) > 1 else "30", "remote:" + prodlib.BASE]
runpy.run_path(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "online.py"), run_name="__main__")
