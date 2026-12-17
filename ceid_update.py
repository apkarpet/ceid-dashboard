#!/usr/bin/env python3
"""CEID update: eclass.upatras.gr + academic email + Google Calendar.

Usage:
  ceid-update                 full update, prints the report
  ceid-update --hook          same, but prints a short version for the Claude Code session hook
  ceid-update --dry-run       check everything, but download nothing, mark nothing read, touch no calendar
  ceid-update --no-mark-read  don't mark the reported emails as read
  ceid-update --no-download   don't download files
  ceid-update setup-google    one-time Google Calendar authorisation
  ceid-update add-event --title T --start "YYYY-MM-DD HH:MM" [--end ...] [--deadline] [--course CODE] [--note TEXT]
  ceid-update list-events     show the upcoming events this tool put in Google Calendar

Passwords are read from the system keyring (secret-tool), never stored in files.
"""
import argparse, datetime as dt, email, email.policy, fcntl, hashlib, html, imaplib, json, os, re
import subprocess, sys, traceback
from email.header import decode_header, make_header
from pathlib import Path
from urllib.parse import unquote, urljoin, urlparse, parse_qs
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

BOT = Path(__file__).resolve().parent
ROOT = BOT.parent                       # ~/Ceid
CFG = json.loads((BOT / "config.json").read_text())
STATE_F = BOT / "state.json"
REPORTS = BOT / "reports"
GCLIENT = BOT / "google_client.json"    # OAuth client downloaded from Google Cloud Console
GTOKEN = BOT / "google_token.json"      # created by `setup-google`
BASE = "https://eclass.upatras.gr"
TZ = ZoneInfo(CFG["timezone"])
NOW = dt.datetime.now(TZ)
GSCOPES = ["https://www.googleapis.com/auth/calendar"]

MONTHS = {m: i + 1 for i, m in enumerate(
    "Ιανουαρίου Φεβρουαρίου Μαρτίου Απριλίου Μαΐου Ιουνίου Ιουλίου Αυγούστου "
    "Σεπτεμβρίου Οκτωβρίου Νοεμβρίου Δεκεμβρίου".split())}


# ---------------------------------------------------------------- helpers
def password():
    r = subprocess.run(["secret-tool", "lookup", "service", CFG["keyring_service"],
                        "username", CFG["username"]], capture_output=True, text=True)
    pw = r.stdout.rstrip("\n")
    if not pw:
        sys.exit(f"No password in keyring. Run:\n  secret-tool store --label='UPatras' "
                 f"service {CFG['keyring_service']} username {CFG['username']}")
    return pw


def load_state():
    if STATE_F.exists():
        return json.loads(STATE_F.read_text())
    return {"initialized": False, "announcements": {}, "documents": {}, "assignments": {},
            "calendar": {}, "manual_events": {}}


def save_state(st):
    tmp = STATE_F.with_suffix(".tmp")
    tmp.write_text(json.dumps(st, ensure_ascii=False, indent=1))
    tmp.replace(STATE_F)


def greek_dt(s):
    """'Τετάρτη 9 Σεπτεμβρίου 2026 - 11:55 μ.μ.' -> aware datetime (or None)."""
    m = re.search(r"(\d{1,2})\s+(\S+)\s+(\d{4})(?:\s*-\s*(\d{1,2}):(\d{2})\s*(π\.μ\.|μ\.μ\.)?)?", s or "")
    if not m or m.group(2) not in MONTHS:
        return None
    h, mi = int(m.group(4) or 0), int(m.group(5) or 0)
    if m.group(6) == "μ.μ." and h != 12:
        h += 12
    if m.group(6) == "π.μ." and h == 12:
        h = 0
    return dt.datetime(int(m.group(3)), MONTHS[m.group(2)], int(m.group(1)), h, mi, tzinfo=TZ)


def short_dt(s):
    """'24/10/26' -> date"""
    m = re.match(r"(\d{1,2})/(\d{1,2})/(\d{2,4})", s or "")
    if not m:
        return None
    y = int(m.group(3)); y += 2000 if y < 100 else 0
    return dt.date(y, int(m.group(2)), int(m.group(1)))


def fmt(d):
    return d.strftime("%a %d %b %Y %H:%M") if d else "?"


def clean_text(s, limit=None):
    s = re.sub(r"[ \t\r\f\v]+", " ", s)
    s = re.sub(r"\n\s*\n+", "\n", s).strip()
    if limit and len(s) > limit:
        s = s[:limit].rstrip() + " […]"
    return s


def unescape_all(s):
    """eclass sometimes HTML-escapes titles several times (&amp;amp;#039;)."""
    for _ in range(6):
        u = html.unescape(s)
        if u == s:
            break
        s = u
    return s


def safe_name(s):
    s = re.sub(r'[\x00-\x1f/\\:*?"<>|]', "_", s).strip().lstrip(".")
    return s[:150] or "file"


def unique_path(p: Path, tag):
    if not p.exists():
        return p
    stem, suf = p.stem, p.suffix
    i = 1
    while True:
        q = p.with_name(f"{stem} ({tag}{'' if i == 1 else ' ' + str(i)}){suf}")
        if not q.exists():
            return q
        i += 1


def course_dir(code, title=""):
    c = CFG["courses"].get(code)
    if c:
        return ROOT / c["folder"]
    return ROOT / "_unsorted" / safe_name(f"{code} {title}".strip())


def match_course(text):
    t = text.lower()
    for code, c in CFG["courses"].items():
        if any(k.lower() in t for k in c.get("keywords", [])):
            return code
    return None


# ---------------------------------------------------------------- eclass
class Eclass:
    def __init__(self):
        self.s = requests.Session()
        self.s.headers["User-Agent"] = "Mozilla/5.0 (X11; Linux x86_64) ceid-update"

    def get(self, path, **kw):
        r = self.s.get(urljoin(BASE, path), timeout=60, **kw)
        r.raise_for_status()
        return r

    def login(self):
        r = self.s.get(BASE + "/secure/", timeout=60)
        m = re.search(r'<form class="form-signin" action="([^"]+)"', r.text)
        if not m:
            raise RuntimeError("UpnetID login page changed (no login form found)")
        r = self.s.post(urljoin(r.url, html.unescape(m.group(1))), timeout=60,
                        data={"j_username": CFG["username"], "j_password": password(), "_eventId_proceed": ""})
        for _ in range(3):  # SAML auto-submit form(s)
            if "SAMLResponse" not in r.text:
                break
            soup = BeautifulSoup(r.text, "html.parser")
            f = soup.find("form")
            data = {i["name"]: i.get("value", "") for i in f.find_all("input") if i.get("name")}
            r = self.s.post(html.unescape(f["action"]), data=data, timeout=60)
        if "logout" not in r.text.lower():
            raise RuntimeError("eclass login failed (wrong password in keyring, or the login flow changed)")

    def courses(self):
        soup = BeautifulSoup(self.get("/main/portfolio.php").text, "html.parser")
        out = {}
        for a in soup.find_all("a", href=re.compile(r"/courses/[A-Za-z0-9_]+/?$")):
            code = re.search(r"/courses/([A-Za-z0-9_]+)", a["href"]).group(1)
            title = clean_text(a.get_text(" "))
            title = re.sub(r"\s*\([^()]*\)\s*$", "", title) if title.endswith(")") and code not in title[:-1] else title
            if title and code not in out:
                out[code] = title
        return out

    def ical_url(self):
        t = self.get("/main/personal_calendar/index.php").text
        m = re.search(r'(https://eclass\.upatras\.gr/main/personal_calendar/icalendar\.php\?[^"\'\s]+)', t)
        return html.unescape(m.group(1)) if m else None

    def announcements(self, code):
        r = self.s.post(f"{BASE}/modules/announcements/index.php?course={code}",
                        data={"draw": 1, "start": 0, "length": -1}, timeout=60,
                        headers={"X-Requested-With": "XMLHttpRequest"})
        r.raise_for_status()
        out = []
        for row in r.json().get("aaData", []):
            soup = BeautifulSoup(row[0], "html.parser")
            a = soup.find("a", href=re.compile("an_id="))
            if not a:
                continue
            an_id = parse_qs(urlparse(a["href"]).query)["an_id"][0]
            body = soup.find(class_="table_td_body")
            links = [urljoin(BASE, x["href"]) for x in body.find_all("a", href=True)] if body else []
            out.append({"id": an_id, "title": unescape_all(clean_text(a.get_text(" "))),
                        "date": row[1] if len(row) > 1 else "",
                        "body": clean_text(body.get_text("\n")) if body else "",
                        "links": links, "url": urljoin(BASE, a["href"])})
        return out

    def documents(self, code):
        """Walk the whole Documents tree. Yields dicts for files."""
        todo, seen, files = ["/"], set(), []
        while todo:
            d = todo.pop()
            if d in seen:
                continue
            seen.add(d)
            soup = BeautifulSoup(self.get("/modules/document/index.php",
                                          params={"course": code, "openDir": d}).text, "html.parser")
            for cb in soup.find_all("input", attrs={"filepath": True}):
                tr = cb.find_parent("tr")
                if not tr:
                    continue
                fp = cb["filepath"]
                if cb.get("isdir") == "1":
                    todo.append(fp)
                    continue
                a = tr.find("a", class_="fileURL") or tr.find("a", href=re.compile(r"/modules/document/file\.php/"))
                if not a:
                    continue
                href = a["href"]
                if "/modules/document/file.php/" not in href:
                    continue
                date_td = tr.find("td", attrs={"title": re.compile(r"\d+/\d+/\d+")})
                date_txt = date_td.get_text(" ", strip=True) if date_td else ""
                rel = unquote(href.split(f"/file.php/{code}/", 1)[-1])
                files.append({"key": fp, "name": clean_text(a.get_text(" ")), "url": urljoin(BASE, href),
                              "rel": rel, "date": date_txt,
                              "day": short_dt(date_td["title"]) if date_td else None})
        return files

    def assignments(self, code):
        soup = BeautifulSoup(self.get("/modules/work/index.php", params={"course": code}).text, "html.parser")
        out = []
        tbl = soup.find("table", id=re.compile("assignment_table"))
        if not tbl:
            return out
        for tr in tbl.find_all("tr"):
            tds = tr.find_all("td")
            a = tr.find("a", href=re.compile(r"[?&]id=\d+"))
            if len(tds) < 2 or not a:
                continue
            wid = re.search(r"[?&]id=(\d+)", a["href"]).group(1)
            dl_txt = clean_text(tds[1].get_text(" "))
            icon = tds[2].find("i") if len(tds) > 2 else None
            out.append({"id": wid, "title": clean_text(a.get_text(" ")), "url": urljoin(BASE, a["href"]),
                        "deadline_txt": dl_txt, "deadline": greek_dt(dl_txt),
                        "submitted": bool(icon and icon.get("title") == "Ναι"),
                        "grade": clean_text(tds[3].get_text(" ")) if len(tds) > 3 else ""})
        return out

    def assignment_detail(self, url):
        soup = BeautifulSoup(self.get(url).text, "html.parser")
        main = soup.find("main") or soup
        desc = ""
        for lab in main.find_all(string=re.compile(r"^\s*Περιγραφή\s*$")):
            box = lab.find_parent(["div", "li", "tr"])
            if box:
                desc = clean_text(box.get_text("\n")).removeprefix("Περιγραφή").strip()
                break
        files = []
        for a in main.find_all("a", href=True):
            h = a["href"]
            if "modules/work" in h and ("get=" in h or "file_type" in h or "download" in h):
                files.append((clean_text(a.get_text(" ")) or "attachment", urljoin(BASE, h)))
        return desc, files

    def download(self, url, dest: Path, max_mb):
        with self.s.get(url, stream=True, timeout=120) as r:
            r.raise_for_status()
            size = int(r.headers.get("content-length") or 0)
            if size > max_mb * 1024 * 1024:
                return None, size
            if dest.suffix == "":
                cd = r.headers.get("content-disposition", "")
                m = re.search(r"filename\*?=(?:UTF-8'')?\"?([^\";]+)", cd)
                if m:
                    dest = dest.with_name(safe_name(unquote(m.group(1))))
            dest.parent.mkdir(parents=True, exist_ok=True)
            tmp = dest.with_name(dest.name + ".part")
            n = 0
            with open(tmp, "wb") as f:
                for chunk in r.iter_content(1 << 16):
                    n += len(chunk)
                    if n > max_mb * 1024 * 1024:
                        f.close(); tmp.unlink()
                        return None, n
                    f.write(chunk)
        if dest.exists() and dest.read_bytes() == tmp.read_bytes():
            tmp.unlink()
            return dest, n
        dest = unique_path(dest, "updated " + NOW.strftime("%Y-%m-%d"))
        tmp.replace(dest)
        return dest, n


# ---------------------------------------------------------------- iCal
def parse_ical(text):
    lines, out, cur = [], [], None
    for raw in text.replace("\r\n", "\n").split("\n"):
        if raw.startswith((" ", "\t")) and lines:
            lines[-1] += raw[1:]
        elif lines and not re.match(r"^[A-Z][A-Z0-9-]*[;:]", raw) and raw.strip():
            lines[-1] += "\n" + raw          # eclass sometimes emits unfolded newlines
        else:
            lines.append(raw)
    depth = 0
    for ln in lines:
        if ln == "BEGIN:VEVENT":
            cur, depth = {}, 0
        elif ln.startswith("BEGIN:") and cur is not None:
            depth += 1
        elif ln.startswith("END:") and cur is not None and depth:
            depth -= 1
        elif ln == "END:VEVENT" and cur is not None:
            out.append(cur); cur = None
        elif cur is not None and depth == 0 and ":" in ln:
            k, v = ln.split(":", 1)
            k = k.split(";")[0]
            cur[k] = v.replace("\\n", "\n").replace("\\,", ",").replace("\\;", ";")
    evs = []
    for e in out:
        s = e.get("DTSTART", "")
        try:
            start = dt.datetime.strptime(s[:15], "%Y%m%dT%H%M%S") if "T" in s else dt.datetime.strptime(s[:8], "%Y%m%d")
        except ValueError:
            continue
        start = start.replace(tzinfo=dt.timezone.utc).astimezone(TZ) if s.endswith("Z") else start.replace(tzinfo=TZ)
        m = re.match(r"P(?:T)?(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?", e.get("DURATION", ""))
        dur = dt.timedelta(hours=int(m.group(1) or 0), minutes=int(m.group(2) or 0)) if m else dt.timedelta()
        evs.append({"summary": e.get("SUMMARY", "").strip(), "description": e.get("DESCRIPTION", "").strip(),
                    "start": start, "duration": dur})
    return evs


# ---------------------------------------------------------------- Google Calendar
class GCal:
    def __init__(self, st):
        from google.oauth2.credentials import Credentials
        from google.auth.transport.requests import Request
        from googleapiclient.discovery import build
        creds = Credentials.from_authorized_user_file(str(GTOKEN), GSCOPES)
        if not creds.valid:
            creds.refresh(Request())
            GTOKEN.write_text(creds.to_json())
        self.api = build("calendar", "v3", credentials=creds, cache_discovery=False)
        self.cal = st.get("gcal_id")
        if not self.cal:
            name = CFG["google_calendar_name"]
            for c in self.api.calendarList().list().execute().get("items", []):
                if c.get("summary") == name:
                    self.cal = c["id"]
            if not self.cal:
                self.cal = self.api.calendars().insert(body={"summary": name, "timeZone": CFG["timezone"],
                    "description": "Deadlines and events from eclass / university email (managed by ceid-update)"}).execute()["id"]
            st["gcal_id"] = self.cal

    @staticmethod
    def body(summary, start, end, description="", deadline=False):
        if end <= start:
            end = start + dt.timedelta(minutes=30)
        b = {"summary": summary, "description": description,
             "start": {"dateTime": start.isoformat(), "timeZone": CFG["timezone"]},
             "end": {"dateTime": end.isoformat(), "timeZone": CFG["timezone"]},
             "extendedProperties": {"private": {"ceid_update": "1"}}}
        if deadline:
            b["reminders"] = {"useDefault": False, "overrides": [
                {"method": "popup", "minutes": 24 * 60}, {"method": "popup", "minutes": 3 * 60}]}
            b["colorId"] = "11"  # red
        return b

    def upsert(self, gid, body):
        if gid:
            try:
                return self.api.events().patch(calendarId=self.cal, eventId=gid, body=body).execute()["id"]
            except Exception:
                pass  # deleted by the user in Google: recreate
        return self.api.events().insert(calendarId=self.cal, body=body).execute()["id"]

    def delete(self, gid):
        try:
            self.api.events().delete(calendarId=self.cal, eventId=gid).execute()
        except Exception:
            pass


def gcal_ready():
    if not GTOKEN.exists():
        return False
    try:
        import googleapiclient  # noqa
        return True
    except ImportError:
        return False


def deadline_window(start, dur):
    """Deadlines in eclass have zero duration: show them as the 30 min ending at the deadline."""
    if dur == dt.timedelta():
        return start - dt.timedelta(minutes=30), start
    return start, start + dur


# ---------------------------------------------------------------- email
def dec(s):
    try:
        return str(make_header(decode_header(s or "")))
    except Exception:
        return s or ""


def mail_body(msg):
    plain = msg.get_body(preferencelist=("plain",))
    if plain:
        try:
            return plain.get_content()
        except Exception:
            pass
    h = msg.get_body(preferencelist=("html",))
    if h:
        try:
            return BeautifulSoup(h.get_content(), "html.parser").get_text("\n")
        except Exception:
            pass
    return ""


def check_mail(args, rep):
    m = imaplib.IMAP4_SSL(CFG["imap_host"], 993, timeout=60)
    m.login(CFG["username"], password())
    to_mark = []
    try:
        for folder in CFG["imap_folders"]:
            m.select(f'"{folder}"', readonly=args.dry_run)
            since = dt.date.fromisoformat(CFG["email_since"])
            # emails older than email_since are ignored completely: not reported, not marked read
            uids = m.uid("SEARCH", None, "UNSEEN", "SINCE", since.strftime("%d-%b-%Y"))[1][0].split()
            many = len(uids) > 15
            for uid in uids:
                data = m.uid("FETCH", uid, "(BODY.PEEK[])")[1]
                raw = next((x[1] for x in data if isinstance(x, tuple)), None)
                if not raw:
                    continue
                msg = email.message_from_bytes(raw, policy=email.policy.default)
                subj, frm = dec(msg["Subject"]), dec(msg["From"])
                try:
                    when = email.utils.parsedate_to_datetime(msg["Date"]).astimezone(TZ)
                except Exception:
                    when = None
                if when and when.date() < since:
                    continue
                body = clean_text(mail_body(msg))
                course = match_course(f"{subj}\n{frm}\n{body[:1500]}")
                saved = []
                for part in msg.iter_attachments():
                    fn = part.get_filename()
                    if not fn or (part.get_content_maintype() == "image" and part.get_content_disposition() == "inline"):
                        continue
                    if args.dry_run or args.no_download:
                        saved.append(f"(not downloaded) {dec(fn)}")
                        continue
                    base = (course_dir(course) / "email") if course else (ROOT / "_email_attachments")
                    d = base / safe_name(f"{(when or NOW).strftime('%Y-%m-%d')} {subj}"[:80])
                    d.mkdir(parents=True, exist_ok=True)
                    p = unique_path(d / safe_name(dec(fn)), "2")
                    p.write_bytes(part.get_payload(decode=True) or b"")
                    saved.append(str(p.relative_to(ROOT)))
                compact = "upatras eclass" in frm.lower()
                rep["emails"].append({"folder": folder, "from": frm, "subject": subj, "date": fmt(when),
                                      "ts": (when or NOW).isoformat(), "compact": bool(compact) and not saved,
                                      "course": course, "body": clean_text(body, 500 if many else 1500),
                                      "attachments": saved})
                to_mark.append((folder, uid))
        rep["_mark"] = (m, to_mark)
    except Exception:
        m.logout()
        raise


def mark_read(rep, args):
    m, items = rep.pop("_mark", (None, []))
    if not m:
        return
    try:
        if items and CFG.get("mark_emails_read", True) and not args.no_mark_read and not args.dry_run:
            for folder in {f for f, _ in items}:
                m.select(f'"{folder}"')
                uids = b",".join(u for f, u in items if f == folder)
                m.uid("STORE", uids, "+FLAGS", "(\\Seen)")
            rep["emails_marked_read"] = len(items)
    finally:
        try:
            m.logout()
        except Exception:
            pass


# ---------------------------------------------------------------- main update
def update(args):
    st = load_state()
    first = not st.get("initialized")
    cutoff = dt.date.fromisoformat(CFG["baseline_since"])
    rep = {"time": fmt(NOW), "first_run": first, "errors": [], "unmapped": [], "announcements": [],
           "documents": [], "skipped_big": [], "assignments_new": [], "assignments_changed": [],
           "todo": [], "calendar": [], "emails": []}
    download = not (args.dry_run or args.no_download)

    ec = Eclass()
    try:
        ec.login()
        courses = ec.courses()
    except Exception as e:
        rep["errors"].append(f"eclass: {e}")
        courses = {}

    for code, title in courses.items():
        if code not in CFG["courses"]:
            rep["unmapped"].append(f"{code} {title} → files go to {course_dir(code, title).relative_to(ROOT)}")
        cdir = course_dir(code, title)
        # announcements
        try:
            for a in ec.announcements(code):
                k = f"{code}:{a['id']}"
                if k in st["announcements"]:
                    continue
                d = greek_dt(a["date"])
                st["announcements"][k] = a["title"]
                if first and d and d.date() < cutoff:
                    continue
                rep["announcements"].append({"course": title, "code": code, **a})
        except Exception as e:
            rep["errors"].append(f"{title} announcements: {e}")
        # documents
        try:
            for f in ec.documents(code):
                k = f"{code}:{f['key']}"
                old = st["documents"].get(k)
                if old == f["date"]:
                    continue
                if first and f["day"] and f["day"] < cutoff:
                    st["documents"][k] = f["date"]
                    continue
                entry = {"course": title, "name": f["name"], "eclass_path": f["rel"], "date": f["date"],
                         "updated": old is not None, "saved": None}
                if download:
                    parts = [safe_name(p) for p in f["rel"].split("/") if p not in ("", ".", "..")]
                    dest = cdir / CFG["eclass_subfolder"] / Path(*parts)
                    try:
                        p, size = ec.download(f["url"], dest, CFG["max_download_mb"])
                        if p is None:
                            rep["skipped_big"].append(f"{title}: {f['name']} ({size // 2**20} MB) {f['url']}")
                        else:
                            entry["saved"] = str(p.relative_to(ROOT))
                    except Exception as e:
                        rep["errors"].append(f"download {f['name']}: {e}")
                        continue
                st["documents"][k] = f["date"]
                rep["documents"].append(entry)
        except Exception as e:
            rep["errors"].append(f"{title} documents: {e}")
        # assignments
        try:
            for w in ec.assignments(code):
                k = f"{code}:{w['id']}"
                old = st["assignments"].get(k)
                info = {"course": title, "title": w["title"], "deadline": fmt(w["deadline"]),
                        "submitted": w["submitted"], "url": w["url"]}
                future = w["deadline"] is None or w["deadline"] > NOW
                if future and not w["submitted"]:
                    rep["todo"].append(info | {"_sort": (w["deadline"] or NOW + dt.timedelta(days=999)).isoformat()})
                if old is None and (future or not first):
                    desc, files = "", []
                    try:
                        desc, files = ec.assignment_detail(w["url"])
                    except Exception as e:
                        rep["errors"].append(f"assignment {w['title']}: {e}")
                    saved = []
                    for name, url in files:
                        if not download:
                            saved.append(f"(not downloaded) {name}")
                            continue
                        try:
                            p, _ = ec.download(url, cdir / CFG["eclass_subfolder"] / "Εργασίες" /
                                               safe_name(w["title"]) / safe_name(name), CFG["max_download_mb"])
                            if p:
                                saved.append(str(p.relative_to(ROOT)))
                        except Exception as e:
                            rep["errors"].append(f"assignment file {name}: {e}")
                    rep["assignments_new"].append(info | {"description": clean_text(desc, 2000), "files": saved})
                elif old:
                    # compare the parsed date, not the text: eclass appends a live countdown ("απομένουν …")
                    old_dl = greek_dt(old.get("deadline_txt", ""))
                    if old_dl != w["deadline"]:
                        rep["assignments_changed"].append(info | {"old_deadline": fmt(old_dl)})
                st["assignments"][k] = {"title": w["title"], "deadline_txt": w["deadline_txt"], "submitted": w["submitted"]}
        except Exception as e:
            rep["errors"].append(f"{title} assignments: {e}")
    rep["todo"].sort(key=lambda x: x.pop("_sort"))

    # calendar (eclass personal calendar feed -> Google Calendar)
    try:
        url = ec.ical_url() if courses else None
        if url:
            sync_calendar(ec.s.get(url, timeout=60).text, st, rep, args)
    except Exception as e:
        rep["errors"].append(f"calendar: {e}")

    # email
    try:
        check_mail(args, rep)
    except Exception as e:
        rep["errors"].append(f"email: {e}")

    text = render(rep)
    REPORTS.mkdir(exist_ok=True)
    (REPORTS / f"{NOW.strftime('%Y-%m-%d_%H%M')}.md").write_text(text)
    (BOT / "last_report.md").write_text(text)
    mark_read(rep, args)        # only after the report is safely written
    if not args.dry_run:
        st["initialized"] = True
        st["last_run"] = NOW.isoformat()
        save_state(st)
    return rep, text


def sync_calendar(ics, st, rep, args):
    horizon_past = NOW - dt.timedelta(hours=6)
    feed = {}
    for e in sorted(parse_ical(ics), key=lambda e: e["start"]):
        if e["start"] < horizon_past or e["start"] > NOW + dt.timedelta(days=365):
            continue
        k = f"{e['summary']}|{e['start'].date()}"
        while k in feed:
            k += "+"
        feed[k] = e
    cal = st["calendar"]
    gc = None
    # Google Calendar sync is off (user's choice); changes are only reported.
    # To re-enable: set "google_calendar": true in config.json and run `ceid-update setup-google`.
    if CFG.get("google_calendar") and not args.dry_run and gcal_ready():
        gc = GCal(st)

    removed = {k: v for k, v in cal.items() if k not in feed and dt.datetime.fromisoformat(v["start"]) > NOW}
    for k, e in feed.items():
        deadline = e["summary"].startswith("[DEADLINE]") or e["duration"] == dt.timedelta()
        s, en = deadline_window(e["start"], e["duration"])
        old = cal.get(k)
        sig = f"{e['start'].isoformat()}|{e['duration']}|{e['description']}"
        if old and old.get("sig") == sig and (old.get("gid") or not gc):
            continue
        moved_from = None
        if not old:
            for rk, rv in list(removed.items()):
                if rv["summary"] == e["summary"]:
                    moved_from = rv; removed.pop(rk); cal.pop(rk, None)
                    break
        prev = old or moved_from
        gid = prev.get("gid") if prev else None
        if gc:
            gid = gc.upsert(gid, GCal.body(("⏰ " if deadline else "") + e["summary"], s, en,
                                           e["description"] + "\n\n(from eclass — managed by ceid-update)", deadline))
        kind = "added" if not prev else ("moved" if moved_from or old["start"] != e["start"].isoformat() else "changed")
        if prev and prev.get("sig") == sig:
            kind = "synced"     # only newly pushed to Google (calendar was set up later)
        if kind != "synced":
            rep["calendar"].append({"kind": kind, "summary": e["summary"], "when": fmt(e["start"]),
                                    "was": fmt(dt.datetime.fromisoformat(prev["start"])) if prev and kind == "moved" else None})
        cal[k] = {"summary": e["summary"], "start": e["start"].isoformat(), "sig": sig, "gid": gid}
    for k, v in removed.items():
        if gc and v.get("gid"):
            gc.delete(v["gid"])
        rep["calendar"].append({"kind": "removed", "summary": v["summary"], "when": fmt(dt.datetime.fromisoformat(v["start"]))})
        cal.pop(k, None)
    # forget past events so state stays small
    for k in [k for k, v in cal.items() if dt.datetime.fromisoformat(v["start"]) < NOW - dt.timedelta(days=60)]:
        cal.pop(k)


# ---------------------------------------------------------------- report
def render(rep):
    L = [f"# CEID update — {rep['time']}", ""]
    if rep["first_run"]:
        L += [f"_First run: eclass items older than {CFG['baseline_since']} were recorded as already seen._", ""]
    if rep["errors"]:
        L += ["## ⚠️ Problems"] + [f"- {e}" for e in rep["errors"]] + [""]
    if rep["unmapped"]:
        L += ["## New courses without a folder mapping (edit .ceid-bot/config.json)"] + [f"- {u}" for u in rep["unmapped"]] + [""]
    L += ["## 📋 Open assignments (not submitted)"]
    L += [f"- **{t['deadline']}** — {t['course']}: {t['title']}  <{t['url']}>" for t in rep["todo"]] or ["- none"]
    L.append("")
    if rep["assignments_new"]:
        L.append("## 🆕 New assignments")
        for a in rep["assignments_new"]:
            L.append(f"### {a['course']}: {a['title']}")
            L.append(f"- Deadline: **{a['deadline']}** · submitted: {'yes' if a['submitted'] else 'no'} · <{a['url']}>")
            if a["description"]:
                L.append("- Description:\n\n  " + a["description"].replace("\n", "\n  "))
            L += [f"- File: `{f}`" for f in a["files"]]
            L.append("")
    if rep["assignments_changed"]:
        L.append("## 🔁 Assignment deadline changes")
        L += [f"- {a['course']}: {a['title']} — {a['old_deadline']} → **{a['deadline']}**" for a in rep["assignments_changed"]]
        L.append("")
    if rep["announcements"]:
        L.append(f"## 📢 New announcements ({len(rep['announcements'])})")
        for a in rep["announcements"]:
            L.append(f"### {a['course']}: {a['title']}")
            L.append(f"_{a['date']}_ · <{a['url']}>\n")
            L.append(clean_text(a["body"], 3000))
            if a["links"]:
                L.append("\nLinks: " + ", ".join(a["links"][:10]))
            L.append("")
    if rep["documents"]:
        L.append(f"## 📄 New / updated files ({len(rep['documents'])})")
        for d in rep["documents"]:
            where = f"`{d['saved']}`" if d["saved"] else "(not downloaded)"
            L.append(f"- {d['course']}: {d['name']}{' (updated)' if d['updated'] else ''} — {d['date']} → {where}")
        L.append("")
    if rep["skipped_big"]:
        L += ["## Files too big to auto-download"] + [f"- {s}" for s in rep["skipped_big"]] + [""]
    if rep["calendar"]:
        L.append("## 📅 eclass calendar changes")
        for c in rep["calendar"]:
            extra = f" (was {c['was']})" if c.get("was") else ""
            L.append(f"- {c['kind']}: {c['summary']} — {c['when']}{extra}")
        L.append("")
    mails = sorted(rep["emails"], key=lambda m: m["ts"], reverse=True)
    full = [m for m in mails if not m["compact"]]
    short = [m for m in mails if m["compact"]]
    L.append(f"## ✉️ New emails ({len(mails)})")
    if short:
        L.append(f"\n_{len(short)} of them are eclass notification copies of announcements (already covered above); "
                 f"listed in one line each at the end._\n")
    for m in full:
        L.append(f"### {m['subject'] or '(no subject)'}")
        L.append(f"_From {m['from']} · {m['date']}" + (f" · course: {m['course']}" if m["course"] else "") + "_\n")
        L.append(m["body"])
        L += [f"- Attachment: `{a}`" for a in m["attachments"]]
        L.append("")
    if short:
        L.append("### Other unread (one line each)")
        L += [f"- {m['date']} — {m['subject'] or '(no subject)'} — {m['from']}" for m in short]
        L.append("")
    if not mails:
        L.append("- none\n")
    return "\n".join(L)


def hook_summary(rep):
    n = lambda k: len(rep[k])
    lines = ["[ceid-update ran at session start]",
             f"New announcements: {n('announcements')} · new/updated files: {n('documents')} · new assignments: "
             f"{n('assignments_new')} · deadline changes: {n('assignments_changed')} · open assignments: {n('todo')} · "
             f"calendar changes: {n('calendar')} · new emails: {n('emails')} · problems: {n('errors')}",
             f"Full report: {BOT / 'last_report.md'}",
             "Follow the 'Session start' instructions in CLAUDE.md: read the full report and brief the user."]
    return "\n".join(lines)


# ---------------------------------------------------------------- subcommands
def setup_google():
    if not GCLIENT.exists():
        sys.exit(f"Put the OAuth client JSON from Google Cloud Console at:\n  {GCLIENT}")
    from google_auth_oauthlib.flow import InstalledAppFlow
    creds = InstalledAppFlow.from_client_secrets_file(str(GCLIENT), GSCOPES).run_local_server(port=0)
    GTOKEN.write_text(creds.to_json())
    os.chmod(GTOKEN, 0o600)
    st = load_state()
    GCal(st)
    save_state(st)
    print(f"Google Calendar connected. Events go to the '{CFG['google_calendar_name']}' calendar.")


def add_event(a):
    tz = TZ
    start = dt.datetime.fromisoformat(a.start).replace(tzinfo=tz)
    end = dt.datetime.fromisoformat(a.end).replace(tzinfo=tz) if a.end else None
    if a.deadline and not end:
        start, end = start - dt.timedelta(minutes=30), start
    end = end or start + dt.timedelta(hours=1)
    title = (("⏰ " if a.deadline else "") + (f"[{a.course}] " if a.course else "") + a.title)
    st = load_state()
    k = hashlib.sha1(f"{a.title}|{a.course}".encode()).hexdigest()[:16]
    old = st["manual_events"].get(k)
    if not gcal_ready():
        sys.exit("Google Calendar not set up: run `ceid-update setup-google` first")
    gc = GCal(st)
    gid = gc.upsert(old["gid"] if old else None,
                    GCal.body(title, start, end, (a.note or "") + "\n\n(added by ceid-update)", a.deadline))
    st["manual_events"][k] = {"title": a.title, "course": a.course, "start": start.isoformat(), "gid": gid}
    save_state(st)
    print(("Updated" if old else "Added") + f": {title} — {fmt(end if a.deadline else start)}")


def list_events():
    st = load_state()
    if not gcal_ready():
        sys.exit("Google Calendar not set up")
    gc = GCal(st)
    items = gc.api.events().list(calendarId=gc.cal, timeMin=NOW.isoformat(), singleEvents=True,
                                 orderBy="startTime", maxResults=100).execute().get("items", [])
    for e in items:
        print(e["start"].get("dateTime", e["start"].get("date")), "|", e.get("summary"))


def main():
    ap = argparse.ArgumentParser(description="CEID eclass / email / calendar update")
    ap.add_argument("cmd", nargs="?", default="update", choices=["update", "setup-google", "add-event", "list-events"])
    ap.add_argument("--hook", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--no-mark-read", action="store_true")
    ap.add_argument("--no-download", action="store_true")
    ap.add_argument("--title"); ap.add_argument("--start"); ap.add_argument("--end")
    ap.add_argument("--course"); ap.add_argument("--note"); ap.add_argument("--deadline", action="store_true")
    a = ap.parse_args()
    if a.cmd == "setup-google":
        return setup_google()
    if a.cmd == "list-events":
        return list_events()
    if a.cmd == "add-event":
        if not (a.title and a.start):
            ap.error("add-event needs --title and --start")
        return add_event(a)

    lock = open(BOT / ".lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        sys.exit("ceid-update is already running")
    try:
        rep, text = update(a)
    except Exception:
        traceback.print_exc()
        sys.exit(1)
    print(hook_summary(rep) if a.hook else text)


if __name__ == "__main__":
    main()
