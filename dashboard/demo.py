"""Demo mode (CEID_DEMO=1): the whole dashboard on invented data, no accounts and no setup needed.

demo/data.json holds one made-up moment of a semester (Thursday 26 November 2026, 10:24): invented grades,
transcript, emails, announcements, study log and personal events. Demo mode reads only demo/; it never opens
config.json, state.json, reports/ or the keyring, and it never goes online.

Time is pinned to that moment, so "in 2 hours" and "tomorrow" always make sense: the server uses now(), and the
page loads demo-clock.js, which starts the browser's Date there and lets it tick from that point on.
"""
from __future__ import annotations

import datetime as dt
import json
import os
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DATA = HERE / "demo" / "data.json"
SEED_USER = HERE / "demo" / "user.json"
USER = HERE / "user.demo.json"                       # what you tick while playing with the demo (gitignored)
ON = bool(os.environ.get("CEID_DEMO"))
START = dt.datetime(2026, 11, 26, 10, 24)
_T0 = time.time()


def now() -> dt.datetime:
    """The pinned demo moment plus the time since the server started; the real clock outside demo mode."""
    return START + dt.timedelta(seconds=time.time() - _T0) if ON else dt.datetime.now()


def build() -> dict:
    d = json.loads(DATA.read_text())
    d["user"] = json.loads((USER if USER.exists() else SEED_USER).read_text())
    return d


def clock_js() -> str:
    """Shifts the browser's clock to the demo moment. Loaded before app.js, in demo mode only."""
    return ("(() => { const R = Date, off = new R(%d, %d, %d, %d, %d) - R.now();\n"
            "  class D extends R { constructor(...a) { if (a.length) super(...a); else super(R.now() + off); }\n"
            "    static now() { return R.now() + off; } }\n"
            "  window.Date = D; })();\n" % (START.year, START.month - 1, START.day, START.hour, START.minute))
