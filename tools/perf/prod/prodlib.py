"""Shared bits for the production measurements (see README in tools/perf)."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import harness as H
# CHK_BASE points the same scripts at a local server (tools/perf/prod/local.py).
BASE = os.environ.get("CHK_BASE", "https://chkobba-hyk3.onrender.com")
_orig_browser = H.browser


def browser(*a, **k):
    """A harness browser that does not announce itself as headless: the server
    gives crawlers (HeadlessChrome) no identity, so sockets would be refused."""
    c = _orig_browser(*a, **k)
    ua = c.call("Browser.getVersion")["userAgent"].replace("HeadlessChrome", "Chrome")
    c.call("Network.setUserAgentOverride", userAgent=ua)
    return c


H.browser = browser          # online.py and friends pick it up too
