"""CEID dashboard: a local web app on 127.0.0.1 (never reachable from the network).

  GET  /                 the page
  GET  /api/data         everything the page shows (collect.build())
  POST /api/user         save what you ticked/added (user.json)
  POST /api/sync         re-fetch grades from eclass (read-only), then return fresh data
  POST /api/open         open a file under ~/Ceid with xdg-open (study guide, notes, PDF)
  GET  /api/ping         liveness check for the launcher

POSTs need the header X-CEID: 1 (blocks other web pages from calling the API), and the Host
header must be this machine (blocks DNS-rebinding).

With CEID_DEMO=1 it serves invented data (demo.py): nothing goes online, nothing outside the page is started.
"""
from __future__ import annotations

import glob
import json
import mimetypes
import queue
import re
import shutil
import os
import subprocess
import sys
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import collect  # noqa: E402
import demo     # noqa: E402
import grades   # noqa: E402

ROOT = collect.ROOT
STATIC = HERE / "static"
USER = demo.USER if demo.ON else HERE / "user.json"
PORT = int(os.environ.get("CEID_DASH_PORT", "47815"))
HOSTS = {f"127.0.0.1:{PORT}", f"localhost:{PORT}"}
CSP = {"Content-Security-Policy": "default-src 'self'; style-src 'self' 'unsafe-inline'; font-src 'self'; "
                                  "img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'"}
SYNC_LOCK = threading.Lock()
SYNC_STATE = {"running": False, "last_error": None}


# ------------------------------------------------------------------ progress.upatras.gr (user solves the CAPTCHA)
PROG = {"proc": None, "q": None}
PROG_LOCK = threading.Lock()
TRANSCRIPT = HERE / "transcript.json"
RAW = HERE / "progress_raw.json"


def playwright_python():
    cands = [shutil.which("python3"), *sorted(glob.glob(str(Path.home() / ".local/share/mise/installs/python/*/bin/python3")), reverse=True), "/usr/bin/python3"]
    for c in cands:
        if c and Path(c).exists() and subprocess.run([c, "-I", "-c", "import playwright"], capture_output=True).returncode == 0:
            return c
    return None


def prog_stop():
    p = PROG.get("proc")
    if p and p.poll() is None:
        try:
            p.stdin.write('{"cancel": true}\n'); p.stdin.flush()
        except Exception:
            pass
        try:
            p.wait(5)
        except Exception:
            p.kill()
    PROG.update(proc=None, q=None)


def prog_read(timeout):
    try:
        return PROG["q"].get(timeout=timeout)
    except (queue.Empty, AttributeError):
        return {"fatal": "Το progress δεν απάντησε εγκαίρως."}


def num(x):
    x = str(x).strip().replace(",", ".")
    return float(x) if re.fullmatch(r"\d{1,2}(\.\d{1,2})?", x) else None


def parse_transcript(frames):
    """progress "Ακαδημαϊκό Έργο" table (SAP labels): Module Semester | Module Categ. | Κωδικός | Τίτλος |
    Grade Symbol | Academic year | Acad. Session | Appr.Status | Bkg Status | Earned Credits | Attm.Credits | ..."""
    def col(hdr, *names):
        for n in names:
            for i, h in enumerate(hdr):
                if h.strip().lower() == n.lower():
                    return i
        return None
    courses = []
    for fr in frames:
        hdr = None
        for r in fr.get("rows", []):
            if col(r, "Grade Symbol") is not None and col(r, "Τίτλος") is not None:
                hdr = r
                ix = {"sem": col(r, "Module Semester"), "code": col(r, "Κωδικός"), "name": col(r, "Τίτλος"),
                      "grade": col(r, "Grade Symbol"), "year": col(r, "Academic year"), "session": col(r, "Acad. Session"),
                      "appr": col(r, "Appr.Status"), "bkg": col(r, "Bkg Status"),
                      "earned": col(r, "Earned Credits"), "ects": col(r, "Attm.Credits")}
                continue
            if hdr is None or len(r) != len(hdr):
                continue
            get = lambda k: r[ix[k]].strip() if ix.get(k) is not None else ""
            name, code = get("name"), get("code")
            if not name or not code:
                continue
            appr = get("appr")
            g = num(get("grade"))
            ects = num(get("ects")) if num(get("ects")) is not None else None
            if ects is None:
                try:
                    ects = float(get("ects").replace(",", "."))
                except ValueError:
                    ects = None
            done = g is not None
            courses.append({"code": code, "name": name, "grade": g, "ects": ects,
                            "sem": get("sem"), "period": f"{get('year')} {get('session')}".strip(),
                            "status": appr or get("bkg"),
                            "passed": (("Επιτυχία" in appr and "Ανεπιτυχ" not in appr) or (g is not None and g >= 5)) if done else None,
                            "in_progress": not done})
    return courses


def prog_handle(msg):
    if msg.get("done"):
        frames = msg.get("frames", [])
        RAW.write_text(json.dumps(frames, ensure_ascii=False, indent=1)); os.chmod(RAW, 0o600)
        courses = parse_transcript(frames)
        if courses:
            TRANSCRIPT.write_text(json.dumps({"fetched": time.strftime("%Y-%m-%dT%H:%M:%S"), "courses": courses},
                                             ensure_ascii=False, indent=1))
            os.chmod(TRANSCRIPT, 0o600)
        prog_stop()
        return {"done": True, "count": len(courses)}
    if msg.get("fatal") or "captcha" not in msg:
        prog_stop()
        return {"fatal": msg.get("fatal") or "Άγνωστο σφάλμα."}
    return {"captcha": "data:image/png;base64," + msg["captcha"], "error": msg.get("error")}


def prog_start():
    prog_stop()
    py = playwright_python()
    if not py:
        return {"fatal": "Δεν βρέθηκε Python με Playwright."}
    p = subprocess.Popen([py, "-I", str(HERE / "progress_fetch.py"), collect.CFG["username"]],
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1)
    q = queue.Queue()

    def pump():
        for line in p.stdout:
            try:
                q.put(json.loads(line))
            except ValueError:
                pass
        q.put({"fatal": "Η διαδικασία τερμάτισε."})
    threading.Thread(target=pump, daemon=True).start()
    PROG.update(proc=p, q=q)
    return prog_handle(prog_read(150))


def prog_send(obj):
    p = PROG.get("proc")
    if not p or p.poll() is not None:
        return {"fatal": "Η σύνδεση έληξε. Ξεκίνα ξανά."}
    p.stdin.write(json.dumps(obj, ensure_ascii=False) + "\n"); p.stdin.flush()
    return prog_handle(prog_read(120))


def background_sync_if_stale(max_age_h=6):
    g = HERE / "grades.json"
    if g.exists() and time.time() - g.stat().st_mtime < max_age_h * 3600:
        return
    threading.Thread(target=do_sync, daemon=True).start()


def do_sync():
    if not SYNC_LOCK.acquire(blocking=False):
        return False
    SYNC_STATE["running"] = True
    try:
        import gcal
        errs = []
        try:
            gerr = gcal.refresh().get("error")
            if gerr:
                errs.append(gerr)
        except Exception as e:
            errs.append(f"Google Calendar: {e}")
        r = grades.refresh(online=True)
        SYNC_STATE["last_error"] = "; ".join(errs + r.get("errors", [])) or None
        return True
    except Exception as e:
        SYNC_STATE["last_error"] = str(e)
        return False
    finally:
        SYNC_STATE["running"] = False
        SYNC_LOCK.release()


class H(BaseHTTPRequestHandler):
    server_version = "ceid-dashboard"

    def log_message(self, fmt, *args):  # quiet
        pass

    def _send(self, code, body: bytes, ctype="application/json; charset=utf-8", extra=None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code=200):
        self._send(code, json.dumps(obj, ensure_ascii=False).encode())

    def _host_ok(self):
        if self.headers.get("Host") not in HOSTS:
            self._send(403, b'{"error":"bad host"}')
            return False
        return True

    def do_GET(self):
        if not self._host_ok():
            return
        path = self.path.split("?", 1)[0]
        try:
            if path == "/api/ping":
                return self._json({"ok": True})
            if path == "/api/widget":
                return self._json(collect.widget())
            if path == "/api/data":
                d = collect.build()
                d["sync"] = dict(SYNC_STATE)
                d["app_version"] = int(max(f.stat().st_mtime for f in STATIC.glob("*")))
                return self._json(d)
            if path == "/":
                path = "/index.html"
                if demo.ON:                                   # pin the page's clock to the demo moment
                    page = (STATIC / "index.html").read_text().replace(
                        '<script src="app.js">', '<script src="demo-clock.js"></script>\n<script src="app.js">')
                    return self._send(200, page.encode(), "text/html; charset=utf-8", CSP)
            if path == "/demo-clock.js" and demo.ON:
                return self._send(200, demo.clock_js().encode(), "text/javascript; charset=utf-8", CSP)
            f = (STATIC / path.lstrip("/")).resolve()
            if STATIC.resolve() in f.parents and f.is_file():
                ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
                if ctype.startswith("text/") or ctype.endswith("javascript"):
                    ctype += "; charset=utf-8"
                return self._send(200, f.read_bytes(), ctype, CSP)
            self._send(404, b'{"error":"not found"}')
        except Exception:
            traceback.print_exc()
            self._send(500, json.dumps({"error": traceback.format_exc(limit=3)}).encode())

    def do_POST(self):
        if not self._host_ok():
            return
        if self.headers.get("X-CEID") != "1":
            return self._send(403, b'{"error":"missing header"}')
        n = int(self.headers.get("Content-Length") or 0)
        if n > 2_000_000:
            return self._send(413, b'{"error":"too big"}')
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except ValueError:
            return self._send(400, b'{"error":"bad json"}')
        path = self.path.split("?", 1)[0]
        try:
            if path == "/api/user":
                if not isinstance(body, dict):
                    return self._send(400, b'{"error":"expected object"}')
                tmp = USER.with_suffix(".tmp")
                tmp.write_text(json.dumps(body, ensure_ascii=False, indent=1))
                tmp.replace(USER)
                return self._json({"ok": True})
            if demo.ON:                                       # the demo never logs in, opens files or runs commands
                if path == "/api/sync":
                    return self._json(dict(collect.build(), sync=dict(SYNC_STATE)))
                if path == "/api/progress/start":
                    return self._json({"fatal": "Δεν είναι διαθέσιμο στη λειτουργία demo."})
                return self._json({"ok": False, "demo": True})
            if path == "/api/sync":
                ok = do_sync()
                d = collect.build()
                d["sync"] = dict(SYNC_STATE, started=ok)
                return self._json(d)
            if path.startswith("/api/progress/"):
                with PROG_LOCK:
                    act = path.rsplit("/", 1)[1]
                    if act == "start":
                        return self._json(prog_start())
                    if act == "answer":
                        return self._json(prog_send({"answer": str(body.get("answer", ""))[:20]}))
                    if act == "refresh":
                        return self._json(prog_send({"refresh": True}))
                    if act == "cancel":
                        prog_stop()
                        return self._json({"ok": True})
            if path == "/api/notify":
                subprocess.Popen(["notify-send", "-a", "CEID", str(body.get("title", "CEID"))[:120], str(body.get("body", ""))[:400]],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
                return self._json({"ok": True})
            if path.startswith("/api/widget/"):
                cmd = path.rsplit("/", 1)[1]
                if cmd not in ("show", "hide", "toggle", "reset", "always", "empty"):
                    return self._send(400, b'{"error":"bad command"}')
                r = subprocess.run([str(Path.home() / ".local/bin/ceid-dashboard"), "--widget", cmd], capture_output=True, text=True, timeout=10)
                return self._json({"ok": r.returncode == 0})
            if path == "/api/open":
                p = (ROOT / str(body.get("path", ""))).resolve()
                if ROOT.resolve() not in p.parents or not p.exists():
                    return self._send(404, b'{"error":"no such file"}')
                subprocess.Popen(["xdg-open", p.as_uri()], stdout=subprocess.DEVNULL,
                                 stderr=subprocess.DEVNULL, start_new_session=True)
                return self._json({"ok": True})
            self._send(404, b'{"error":"not found"}')
        except Exception:
            traceback.print_exc()
            self._send(500, json.dumps({"error": traceback.format_exc(limit=3)}).encode())


def main():
    srv = ThreadingHTTPServer(("127.0.0.1", PORT), H)
    if not demo.ON:
        background_sync_if_stale()
    print(f"CEID dashboard{' (demo)' if demo.ON else ''} on http://127.0.0.1:{PORT}", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
