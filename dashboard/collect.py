"""Build the dashboard's data from what's already on disk:

  .ceid-bot/config.json            courses and folders
  .ceid-bot/state.json             eclass assignments + calendar deadlines (written by ceid-update)
  .ceid-bot/reports/*.md           announcements (written by ceid-update)
  .ceid-bot/study/courses/*.js     study guides' weekly plans, topics, outlook (see docs/STUDY-GUIDES.md)
  5.semester/dsp/study-guide/*.html  DSP guide (its plan lives inline in the page)
  5.semester/*/README.md, Notes/   course facts and analytical notes
  dashboard/curated.json           dates/times that exist only in free text
  dashboard/grades.json            grades (grades.py)
  dashboard/user.json              what you tick / add in the dashboard
"""
from __future__ import annotations

import datetime as dt
import glob
import html
import json
import re
import shutil
import subprocess
from pathlib import Path

import demo

HERE = Path(__file__).resolve().parent
BOT = HERE.parent
ROOT = BOT.parent
_cfg = BOT / "config.json"
CFG = json.loads((_cfg if _cfg.exists() else BOT / "config.example.json").read_text())
SEM = CFG.get("semester_folder", "5.semester")        # the semester the dashboard shows

META = {   # Apple system colours (light / dark)
    "os":              {"short": "ΛΣ",  "light": "#FF3B30", "dark": "#FF453A"},
    "ai":              {"short": "ΤΝ",  "light": "#AF52DE", "dark": "#BF5AF2"},
    "databases":       {"short": "ΒΔ",  "light": "#34C759", "dark": "#30D158"},
    "microcomputers":  {"short": "ΜΥ",  "light": "#30B0C7", "dark": "#40CBE0"},
    "dsp":             {"short": "ΨΕΣ", "light": "#5856D6", "dark": "#5E5CE6"},
    "electronics_lab": {"short": "ΑΨΗ", "light": "#FF9500", "dark": "#FF9F0A"},
}
FALLBACK_NAMES = {"dsp": "Ψηφιακή Επεξεργασία Σημάτων",
                  "electronics_lab": "Εργαστήριο Αναλογικών & Ψηφιακών Ηλεκτρονικών"}

GR_MONTHS_FULL = {m: i + 1 for i, m in enumerate(
    "Ιανουαρίου Φεβρουαρίου Μαρτίου Απριλίου Μαΐου Ιουνίου Ιουλίου Αυγούστου "
    "Σεπτεμβρίου Οκτωβρίου Νοεμβρίου Δεκεμβρίου".split())}
GR_MON3 = {"Ιαν": 1, "Φεβ": 2, "Μαρ": 3, "Απρ": 4, "Μαι": 5, "Μαΐ": 5, "Ιουν": 6, "Ιουλ": 7, "Αυγ": 8,
           "Σεπ": 9, "Οκτ": 10, "Νοε": 11, "Δεκ": 12}


def read_json(p: Path, default):
    try:
        return json.loads(p.read_text())
    except Exception:
        return default


def rel(p: Path) -> str:
    return str(p.relative_to(ROOT))


# ------------------------------------------------------------------ courses
def code_to_key(code: str) -> str | None:
    c = CFG["courses"].get(code)
    if not c or not c["folder"].startswith(SEM + "/"):
        return None
    return c["folder"].split("/")[1]


def match_key(text: str) -> str | None:
    t = text.lower()
    for code, c in CFG["courses"].items():
        if any(k.lower() in t for k in c.get("keywords", [])):
            return code_to_key(code)
    return None


def frontmatter(p: Path) -> dict:
    out = {}
    try:
        t = p.read_text()
    except Exception:
        return out
    m = re.match(r"---\n(.*?)\n---", t, re.S)
    if not m:
        return out
    for line in m.group(1).splitlines():
        k, _, v = line.partition(":")
        v = v.strip().strip('"')
        if k.strip() in ("title", "ects", "grading_summary", "code"):
            out[k.strip()] = v
    return out


def html_title(p: Path) -> str:
    try:
        head = p.read_text(errors="replace")[:6000]
    except Exception:
        return p.stem
    m = re.search(r"<title>(.*?)</title>", head, re.S)
    return html.unescape(m.group(1).strip()) if m else p.stem


def courses() -> dict:
    out = {}
    for code, c in CFG["courses"].items():
        key = code_to_key(code)
        if not key:
            continue
        d = out.setdefault(key, {"key": key, "codes": [], "folder": f"{SEM}/{key}", **META.get(key, {"short": key[:3].upper(), "light": "#586473", "dark": "#9AA6B4"})})
        d["codes"].append(code)
    for key, d in out.items():
        base = ROOT / d["folder"]
        fm = frontmatter(base / "README.md")
        d["name"] = fm.get("title") or FALLBACK_NAMES.get(key, key)
        d["ects"] = fm.get("ects")
        d["grading"] = fm.get("grading_summary")
        guide = sorted(base.glob("study-guide/*.html"))
        d["guide"] = rel(guide[0]) if guide else None
        d["notes"] = [{"path": rel(p), "title": html_title(p)} for p in sorted(base.glob("Notes/*.html"))]
        d["exams_dir"] = rel(base / "Previous Exams") if (base / "Previous Exams").is_dir() else None
    return out


# ------------------------------------------------------------------ study guides (via node)
NODE_SCRIPT = r"""
const fs=require('fs'); const out={}; global.window={};
const [courseDir, dspHtml] = process.argv.slice(1);
for (const f of fs.readdirSync(courseDir).filter(f=>f.endsWith('.js'))) {
  window.COURSE=null;
  try { eval(fs.readFileSync(courseDir+'/'+f,'utf8')); } catch(e) { continue; }
  const C=window.COURSE; if(!C) continue;
  out[((C.folder||'').split('/')[1])||C.key||f.replace('.js','')] = {title:C.title, sub:C.sub, tags:C.heroTags||[], next:C.next||[],
    topics:(C.topics||[]).map(t=>[t[0],t[1],t[2]||'']), weeks:C.weeks||[],
    modules:(C.modules||[]).map(m=>({id:m.id,title:m.title,one:m.one||''}))};
}
if (dspHtml && fs.existsSync(dspHtml)) {
  const t=fs.readFileSync(dspHtml,'utf8');
  const tp=t.match(/const TOPICS=(\[[\s\S]*?\]\]);/); const i=t.indexOf('const WEEKS=');
  const ti=t.match(/<title>([^<]*)<\/title>/);
  try { out.dsp={title:ti?ti[1]:'DSP', sub:'', tags:[], next:[],
    topics: tp? eval(tp[1]).map(x=>[x[0],x[1],x[2]||'']) : [],
    weeks: i>=0 ? eval(t.slice(i+12, t.indexOf('\n];', i)+3)) : [], modules:[]}; } catch(e) {}
}
process.stdout.write(JSON.stringify(out));
"""


def find_node() -> str | None:
    n = shutil.which("node")
    if n:
        return n
    cands = sorted(glob.glob(str(Path.home() / ".local/share/mise/installs/node/*/bin/node")))
    return cands[-1] if cands else None


def guides() -> dict:
    cache = HERE / "guides_cache.json"
    srcs = list((BOT / "study/courses").glob("*.js")) + list(ROOT.glob(f"{SEM}/dsp/study-guide/*.html"))
    newest = max((p.stat().st_mtime for p in srcs), default=0)
    if cache.exists() and cache.stat().st_mtime >= newest:
        return read_json(cache, {})
    node = find_node()
    if not node:
        return read_json(cache, {})
    dsp = next(iter(ROOT.glob(f"{SEM}/dsp/study-guide/*.html")), None)
    try:
        r = subprocess.run([node, "-e", NODE_SCRIPT, str(BOT / "study/courses"), str(dsp or "")],
                           capture_output=True, text=True, timeout=30)
        data = json.loads(r.stdout)
    except Exception:
        return read_json(cache, {})
    for g in data.values():
        for w in g.get("weeks", []):
            w["range"] = week_range(w.get("when", ""))
    cache.write_text(json.dumps(data, ensure_ascii=False))
    return data


def week_range(when: str):
    """'Δευ 30 Νοε – Κυρ 13 Δεκ' / 'Παρ 6 – Κυρ 15 Νοε' / 'Δευ 11 Ιαν – εξέταση' -> [iso start, iso end]"""
    parts = re.split(r"\s*[–-]\s*", when, maxsplit=1)
    if len(parts) != 2:
        return None
    sem = read_json(HERE / "curated.json", {}).get("semester", {})
    y0 = int((sem.get("start") or "2026-10-01")[:4])

    def parse(s):
        m = re.search(r"(\d{1,2})(?:\s+([Α-Ωα-ωΐ]{3,4}))?", s)
        if not m:
            return None, None
        mon = GR_MON3.get((m.group(2) or "")[:3]) or GR_MON3.get(m.group(2) or "")
        return int(m.group(1)), mon

    d1, m1 = parse(parts[0])
    if "εξέτασ" in parts[1]:
        end = dt.date.fromisoformat(sem.get("exams_until", f"{y0 + 1}-02-28"))
        d2, m2 = end.day, end.month
    else:
        d2, m2 = parse(parts[1])
    if not d1 or not d2:
        return None
    m1 = m1 or m2
    yr = lambda m: y0 if m >= 9 else y0 + 1
    try:
        a, b = dt.date(yr(m1), m1, d1), dt.date(yr(m2), m2, d2)
    except (ValueError, TypeError):
        return None
    return [a.isoformat(), b.isoformat()]


# ------------------------------------------------------------------ deadlines from ceid-update state
def greek_dt(s: str):
    m = re.search(r"(\d{1,2})\s+(\S+)\s+(\d{4})(?:\s*-\s*(\d{1,2}):(\d{2})\s*(π\.μ\.|μ\.μ\.)?)?", s or "")
    if not m or m.group(2) not in GR_MONTHS_FULL:
        return None
    h, mi = int(m.group(4) or 0), int(m.group(5) or 0)
    if m.group(6) == "μ.μ." and h != 12:
        h += 12
    if m.group(6) == "π.μ." and h == 12:
        h = 0
    return dt.datetime(int(m.group(3)), GR_MONTHS_FULL[m.group(2)], int(m.group(1)), h, mi)


def eclass_items(state: dict, grades: dict) -> list:
    now = dt.datetime.now().astimezone()
    submitted, urls = {}, {}
    for k, a in state.get("assignments", {}).items():
        submitted[a["title"].strip()] = a.get("submitted", False)
    for a in grades.get("assignments", []):
        submitted[a["title"].strip()] = a.get("submitted", submitted.get(a["title"].strip(), False))
        urls[a["title"].strip()] = a.get("url")
    out = []
    for k, e in state.get("calendar", {}).items():
        s = e.get("summary", "")
        start = dt.datetime.fromisoformat(e["start"])
        if start < now - dt.timedelta(days=21):
            continue
        is_dl = s.startswith("[DEADLINE]")
        body = s.removeprefix("[DEADLINE]").removeprefix("[COURSE]").strip()
        ctitle, _, title = body.partition(": ")
        title = (title or ctitle).strip()
        sig = e.get("sig", "")
        desc = sig.split("|", 2)[2] if sig.count("|") >= 2 else ""
        desc = re.sub(r"\s*\(deadline: [^)]*\)\s*$", "", desc).strip()
        out.append({"id": "ec:" + k, "course": match_key(ctitle), "kind": "deadline" if is_dl else "event",
                    "title": title, "date": start.date().isoformat(), "start": start.strftime("%H:%M"),
                    "end": None, "room": None, "source": "eclass", "note": desc[:600] or None,
                    "submitted": submitted.get(title, False) if is_dl else None, "url": urls.get(title)})
    return out


def assignment_files(key: str, title: str) -> list:
    base = ROOT / SEM / key / CFG["eclass_subfolder"] / "Εργασίες"
    hits = [p for p in base.glob("*/*") if p.is_file() and p.parent.name.strip() == title.strip()] if base.is_dir() else []
    return [rel(p) for p in hits][:4]


# ------------------------------------------------------------------ announcements from reports
def announcements(days: int = 28) -> list:
    cutoff = dt.date.today() - dt.timedelta(days=days)
    seen, out = set(), []
    for f in sorted((BOT / "reports").glob("*.md"), reverse=True):
        m = re.match(r"(\d{4}-\d{2}-\d{2})_(\d{2})(\d{2})", f.name)
        if not m:
            continue
        run = dt.datetime.fromisoformat(f"{m.group(1)}T{m.group(2)}:{m.group(3)}")
        if run.date() < cutoff:
            break
        t = f.read_text(errors="replace")
        sec = re.search(r"## 📢 New announcements.*?\n(.*?)(?=\n## |\Z)", t, re.S)
        if not sec:
            continue
        for block in re.split(r"\n(?=### )", sec.group(1)):
            if not block.startswith("### "):
                continue
            head, _, rest = block.partition("\n")
            ctitle, _, title = head[4:].partition(": ")
            mm = re.match(r"\s*_(.*?)_\s*·\s*<([^>]+)>\s*\n?(.*)", rest, re.S)
            if not mm:
                continue
            when_txt, url, body = mm.groups()
            if url in seen:
                continue
            seen.add(url)
            when = greek_dt(when_txt)
            if not when:
                rel_day = {"σήμερα": 0, "χθες": 1, "προχθές": 2}.get(when_txt.split(" - ")[0].strip())
                tm = re.search(r"(\d{1,2}):(\d{2})\s*(π\.μ\.|μ\.μ\.)", when_txt)
                if rel_day is not None:
                    h = int(tm.group(1)) % 12 + (12 if tm and tm.group(3) == "μ.μ." else 0) if tm else 0
                    when = (run - dt.timedelta(days=rel_day)).replace(hour=h, minute=int(tm.group(2)) if tm else 0)
                else:
                    when = run
            if when.date() < cutoff:
                continue
            body = re.sub(r"\n\s*Links:.*$", "", body.strip(), flags=re.S)
            out.append({"course": match_key(ctitle), "course_title": ctitle, "title": title.strip(),
                        "when": when.isoformat(timespec="minutes"), "url": url, "body": body[:2500]})
    out.sort(key=lambda a: a["when"], reverse=True)
    return out


def emails(days: int = 28) -> list:
    """Emails as reported by ceid-update (they were already marked read there)."""
    cutoff = dt.datetime.now() - dt.timedelta(days=days)
    seen, out = set(), []
    for f in sorted((BOT / "reports").glob("*.md"), reverse=True):
        t = f.read_text(errors="replace")
        sec = re.search(r"## ✉️ New emails.*?\n(.*?)(?=\n## |\Z)", t, re.S)
        if not sec:
            continue
        for block in re.split(r"\n(?=### )", sec.group(1)):
            head, _, rest = block.partition("\n")
            if not head.startswith("### "):
                continue
            if head.startswith("### Other unread"):
                for m in re.finditer(r"^- (.+?) — (.+?) — (.+)$", rest, re.M):
                    when = parse_mail_date(m.group(1))
                    subj, frm = m.group(2).strip(), m.group(3).strip()
                    if when and when >= cutoff and (subj, when) not in seen:
                        seen.add((subj, when))
                        out.append({"subject": subj, "from": short_from(frm), "when": when.isoformat(timespec="minutes"),
                                    "course": match_key(subj + " " + frm), "body": "", "eclass_copy": "eclass" in frm.lower(), "attachments": []})
                continue
            mm = re.match(r"\s*_From (.*?) · (\w{3} \d{2} \w{3} \d{4} \d{2}:\d{2})(?: · course: (\S+))?_\s*\n?(.*)", rest, re.S)
            if not mm:
                continue
            frm, date_s, code, body = mm.groups()
            when = parse_mail_date(date_s)
            subj = head[4:].strip()
            if not when or when < cutoff or (subj, when) in seen:
                continue
            seen.add((subj, when))
            att = re.findall(r"^- Attachment: `([^`]+)`", body, re.M)
            body = re.sub(r"^- Attachment: .*$", "", body, flags=re.M).strip()
            out.append({"subject": subj, "from": short_from(frm), "when": when.isoformat(timespec="minutes"),
                        "course": code_to_key(code) if code else match_key(subj), "body": body[:1500],
                        "eclass_copy": False, "attachments": att[:4]})
    out.sort(key=lambda e: e["when"], reverse=True)
    return out


def parse_mail_date(s: str):
    try:
        return dt.datetime.strptime(s.strip(), "%a %d %b %Y %H:%M")
    except ValueError:
        return None


def short_from(s: str) -> str:
    s = s.strip().strip('"')
    m = re.match(r'"?([^"<]+?)"?\s*<([^>]+)>', s)
    name = (m.group(1) if m else s).replace("(μέσω: upatras eclass)", "").strip().strip('"')
    return name or (m.group(2) if m else s)


# ------------------------------------------------------------------ Google Calendar
COURSE_WORDS = {"os": ["λειτουργικ"], "ai": ["τεχνητή νοημοσύνη", "τεχνητη νοημοσυνη"], "microcomputers": ["μικροϋπολογ", "μικροϋπολογιστ"],
                "databases": ["βάσεις δεδομένων", "βάσεων δεδομένων"], "dsp": ["ψηφιακή επεξεργασία", "ψηφιακής επεξεργασίας"],
                "electronics_lab": ["ηλεκτρονικ"]}


def gcal_items(cur: dict) -> dict:
    import gcal
    try:
        g = gcal.load()
    except Exception as e:
        return {"source": None, "error": f"Google Calendar: {e}", "events": []}
    sem = cur.get("semester", {})
    breaks = sem.get("breaks", [])
    labs_end = sem.get("labs_end", {})
    weekly = cur.get("weekly", [])
    out = []
    for e in g.get("events", []):
        t = e["title"].lower()
        key = next((k for k, ws in COURSE_WORDS.items() if any(w in t for w in ws)), None)
        if key:
            kind = "lecture" if "διάλεξ" in t or "(εργ)" not in t else "lab"
            d = dt.date.fromisoformat(e["date"])
            if e["recurring"] and (e["date"] > sem.get("end", "9999") or any(b[0] <= e["date"] <= b[1] for b in breaks)
                                   or (kind == "lab" and e["date"] > labs_end.get(key, "9999"))):
                continue
            room = e.get("location")
            for w in weekly:      # rooms/kinds known from announcements
                if w["course"] == key and w["day"] == d.isoweekday() and (w.get("start") in (None, e["start"])) and kind != "lab":
                    room = room or w.get("room")
                    kind = w.get("kind", kind)
                    break
        else:
            kind = "personal"
        out.append({**e, "course": key, "kind": kind, "room": room if key else e.get("location")})
    return {"source": g.get("source"), "fetched": g.get("fetched"), "error": g.get("error"), "events": out}


# ------------------------------------------------------------------ main
def build() -> dict:
    if demo.ON:
        return demo.build()
    import grades as G
    state = read_json(BOT / "state.json", {})
    gr = read_json(HERE / "grades.json", {})
    try:
        gr["sheets"] = [s for s in [G.electronics_sheets()] if s]     # always the newest downloaded sheet
    except Exception:
        pass
    cur = read_json(HERE / "curated.json", {})
    user = read_json(HERE / "user.json", {})
    items = eclass_items(state, gr)
    for it in items:
        if it["course"] and it["kind"] == "deadline":
            it["files"] = assignment_files(it["course"], it["title"])
    last_report = BOT / "last_report.md"
    d = {
        "generated": dt.datetime.now().astimezone().isoformat(timespec="seconds"),
        "last_update": state.get("last_run"),
        "last_report_mtime": dt.datetime.fromtimestamp(last_report.stat().st_mtime).astimezone().isoformat(timespec="seconds") if last_report.exists() else None,
        "semester": cur.get("semester", {}),
        "courses": courses(),
        "guides": guides(),
        "eclass_items": items,
        "curated": {"weekly": cur.get("weekly", []), "events": cur.get("events", [])},
        "gcal": gcal_items(cur),
        "grades": gr,
        "announcements": announcements(),
        "emails": emails(),
        "transcript": read_json(HERE / "transcript.json", {}),
        "user": user,
    }
    return d


if __name__ == "__main__":
    d = build()
    print(json.dumps({k: (len(v) if isinstance(v, (list, dict)) else v) for k, v in d.items()}, ensure_ascii=False, indent=1))


# ------------------------------------------------------------------ desktop widget (compact, precomputed)
def _norm(s: str) -> str:
    import unicodedata
    s = unicodedata.normalize("NFD", (s or "").lower())
    return " ".join("".join(c for c in s if unicodedata.category(c) != "Mn").split())


def study_stats(transcript: dict, user: dict) -> dict:
    best = {}
    for p in (transcript.get("courses") or []) + (user.get("prev_grades") or []):
        if p.get("in_progress") or p.get("grade") in (None, ""):
            continue
        try:
            g, e = float(p["grade"]), float(p.get("ects") or 0)
        except (TypeError, ValueError):
            continue
        ok = p.get("passed") if p.get("passed") is not None else g >= 5
        k, cur = _norm(p.get("name", "")), best.get(_norm(p.get("name", "")))
        if not cur or (ok and not cur["ok"]) or (ok == cur["ok"] and g > cur["grade"]):
            best[k] = {"name": p.get("name"), "grade": g, "ects": e, "ok": ok}
    passed = [c for c in best.values() if c["ok"]]
    ects = sum(c["ects"] for c in passed)
    gs = sorted(c["grade"] for c in passed)
    n = len(gs)
    return {"passed": n, "failed": len(best) - n, "ects": ects, "total": 300,
            "avg": round(sum(c["ects"] * c["grade"] for c in passed) / ects, 2) if ects else None,
            "median": (gs[n // 2] if n % 2 else (gs[n // 2 - 1] + gs[n // 2]) / 2) if n else None,
            "in_progress": sum(1 for c in transcript.get("courses") or [] if c.get("in_progress"))}


def widget(d: dict | None = None) -> dict:
    d = d or build()
    now = demo.now()
    hidden = (d["user"].get("hidden") or {})
    courses = d["courses"]

    def col(k):
        c = courses.get(k) or {}
        return {"short": c.get("short", ""), "name": c.get("name", "Προσωπικό" if not k else k),
                "light": c.get("light", "#8E8E93"), "dark": c.get("dark", "#98989D")}

    items = []
    for x in d["eclass_items"] + d["curated"]["events"] + (d["user"].get("events") or []):
        if x.get("date") and not hidden.get(x.get("id")):
            items.append(dict(x))
    gcal = [dict(e) for e in d["gcal"].get("events", []) if not hidden.get(e["id"])]

    def at(date, hm):
        return dt.datetime.fromisoformat(f"{date}T{hm or '00:00'}")

    def overlaps(a, b):
        return a.get("start") and b.get("start") and a["start"] < (b.get("end") or b["start"]) and b["start"] < (a.get("end") or a["start"])

    def day(date: str):
        its = [x for x in items if x["date"] == date]
        gc = [e for e in gcal if e["date"] == date and not e.get("all_day")
              and not (e.get("course") and any(x.get("course") == e["course"] and x.get("kind") != "deadline" and overlaps(x, e) for x in its))]
        out = []
        for x in gc + [x for x in its if x.get("start") and x.get("kind") != "deadline"]:
            s = at(date, x["start"])
            e = at(date, x["end"]) if x.get("end") else s + dt.timedelta(hours=1)
            name = col(x.get("course"))["name"] if (x.get("course") and "recurring" in x) else x.get("title")
            out.append({"title": name, "kind": x.get("kind"), "course": x.get("course"), **col(x.get("course")),
                        "start": x["start"], "end": e.strftime("%H:%M"), "room": x.get("room"),
                        "ts": s.timestamp(), "te": e.timestamp()})
        return sorted(out, key=lambda r: r["ts"])

    today = now.date()
    label, entries, shown = "Σήμερα", day(today.isoformat()), today
    if not entries or all(e["te"] < now.timestamp() for e in entries):
        for i in range(1, 8):
            dd = today + dt.timedelta(days=i)
            e2 = day(dd.isoformat())
            if e2:
                label, entries, shown = ("Αύριο" if i == 1 else ["Δευτέρα", "Τρίτη", "Τετάρτη", "Πέμπτη", "Παρασκευή", "Σάββατο", "Κυριακή"][dd.weekday()]), e2, dd
                break
    nxt = next((e for e in entries if e["te"] > now.timestamp()), None)

    dls = []
    for x in sorted(items, key=lambda x: (x["date"], x.get("start") or "23:59")):
        if x.get("kind") not in ("deadline", "exam", "lab", "info") or x.get("submitted") or x.get("optional"):
            continue
        w = at(x["date"], x.get("start"))
        if (w if x.get("start") else w + dt.timedelta(days=1)) < now:
            continue
        dls.append({"title": x["title"], "kind": x["kind"], "date": x["date"], "start": x.get("start"),
                    "ts": w.timestamp(), "timed": bool(x.get("start")), **col(x.get("course"))})
        if len(dls) == 3:
            break
    return {"now": now.timestamp(), "label": label, "day": shown.isoformat(), "entries": entries, "next": nxt,
            "deadlines": dls, "stats": study_stats(d.get("transcript") or {}, d["user"]),
            "week": max(1, (today - (dt.date.fromisoformat(d["semester"].get("start", "2026-10-01")) - dt.timedelta(days=dt.date.fromisoformat(d["semester"].get("start", "2026-10-01")).weekday()))).days // 7 + 1)}
