"""Google Calendar -> dashboard, without an OAuth app.

Source, in order:
  1. Your calendar's *secret iCal address* (Google Calendar > Settings > your calendar >
     "Secret address in iCal format"), stored in the keyring:
        secret-tool store --label='CEID Google Calendar' service ceid-gcal username ical-url
     Fetched live; includes one-off events, moved/cancelled lessons, everything.
  2. gcal_seed.ics: an exported snapshot of your recurring class series. Used only while no secret
     address is stored (gcal_seed.example.ics shows the format).

Writes gcal_cache.json: every event occurrence from 3 weeks ago to the end of the exam period.
"""
from __future__ import annotations

import datetime as dt
import json
import re
import subprocess
import sys
from pathlib import Path
from zoneinfo import ZoneInfo

HERE = Path(__file__).resolve().parent
CACHE = HERE / "gcal_cache.json"
SEED = HERE / "gcal_seed.ics"
TZ = ZoneInfo("Europe/Athens")
DAYS = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}


def ical_url() -> str | None:
    try:
        r = subprocess.run(["secret-tool", "lookup", "service", "ceid-gcal", "username", "ical-url"],
                           capture_output=True, text=True, timeout=10)
        u = r.stdout.strip()
        return u if u.startswith("https://") else None
    except Exception:
        return None


# ------------------------------------------------------------------ parsing
def unfold(text: str) -> list[str]:
    out = []
    for raw in text.replace("\r\n", "\n").split("\n"):
        if raw[:1] in (" ", "\t") and out:
            out[-1] += raw[1:]
        else:
            out.append(raw)
    return out


def unescape(v: str) -> str:
    return v.replace("\\n", "\n").replace("\\N", "\n").replace("\\,", ",").replace("\\;", ";").replace("\\\\", "\\")


def parse_dt(params: str, value: str):
    """-> (aware datetime, all_day)"""
    value = value.strip()
    if "VALUE=DATE" in params and "T" not in value:
        d = dt.datetime.strptime(value[:8], "%Y%m%d")
        return d.replace(tzinfo=TZ), True
    m = re.search(r"TZID=([^;:]+)", params)
    naive = dt.datetime.strptime(value[:15], "%Y%m%dT%H%M%S")
    if value.endswith("Z"):
        return naive.replace(tzinfo=dt.timezone.utc).astimezone(TZ), False
    try:
        tz = ZoneInfo(m.group(1)) if m else TZ
    except Exception:
        tz = TZ
    return naive.replace(tzinfo=tz).astimezone(TZ), False


def vevents(text: str) -> list[dict]:
    evs, cur, depth = [], None, 0
    for ln in unfold(text):
        if ln == "BEGIN:VEVENT":
            cur, depth = {"EXDATE": []}, 0
        elif cur is not None and ln.startswith("BEGIN:"):
            depth += 1
        elif cur is not None and ln.startswith("END:") and ln != "END:VEVENT" and depth:
            depth -= 1
        elif ln == "END:VEVENT" and cur is not None:
            evs.append(cur)
            cur = None
        elif cur is not None and depth == 0 and ":" in ln:
            k, v = ln.split(":", 1)
            name, _, params = k.partition(";")
            if name == "EXDATE":
                for x in v.split(","):
                    cur["EXDATE"].append(parse_dt(params, x)[0])
            elif name in ("DTSTART", "DTEND", "RECURRENCE-ID"):
                cur[name] = parse_dt(params, v)
            else:
                cur[name] = unescape(v)
    return evs


# ------------------------------------------------------------------ recurrence (the subset Google uses for timetables)
def occurrences(start: dt.datetime, rrule: str, lo: dt.datetime, hi: dt.datetime):
    r = dict(p.split("=", 1) for p in rrule.split(";") if "=" in p)
    freq = r.get("FREQ")
    interval = int(r.get("INTERVAL", "1"))
    count = int(r["COUNT"]) if "COUNT" in r else None
    until = None
    if "UNTIL" in r:
        u = r["UNTIL"]
        until = parse_dt("VALUE=DATE" if len(u) == 8 else "", u)[0]
        if len(u) == 8:
            until = until.replace(hour=23, minute=59)
    local = start.astimezone(TZ).replace(tzinfo=None)       # recur in wall-clock time (DST-safe)

    def emit(n):
        return n.replace(tzinfo=TZ)

    n_emitted = 0
    if freq == "WEEKLY":
        days = sorted(DAYS[d[-2:]] for d in r.get("BYDAY", "").split(",") if d) or [local.weekday()]
        week0 = local - dt.timedelta(days=local.weekday())
        w = 0
        while True:
            base = week0 + dt.timedelta(weeks=w * interval)
            if emit(base) > hi + dt.timedelta(days=7):
                return
            for d in days:
                occ = base + dt.timedelta(days=d)
                if occ < local:
                    continue
                o = emit(occ)
                if until and o > until:
                    return
                if count is not None and n_emitted >= count:
                    return
                n_emitted += 1
                if lo <= o <= hi:
                    yield o
            w += 1
    elif freq == "DAILY":
        k = 0
        while True:
            o = emit(local + dt.timedelta(days=k * interval))
            if o > hi or (until and o > until) or (count is not None and k >= count):
                return
            if o >= lo:
                yield o
            k += 1
    else:                                   # MONTHLY / YEARLY: show the first one only
        if lo <= start <= hi:
            yield start


def expand(text: str, lo: dt.datetime, hi: dt.datetime) -> list[dict]:
    evs = vevents(text)
    overrides = {}
    for e in evs:
        if "RECURRENCE-ID" in e:
            overrides[(e.get("UID"), e["RECURRENCE-ID"][0])] = e
    out = []

    def add(e, s, allday, uid_suffix=""):
        if e.get("STATUS", "").upper() == "CANCELLED":
            return
        dur = (e["DTEND"][0] - e["DTSTART"][0]) if "DTEND" in e else dt.timedelta(hours=1 if not allday else 24)
        en = s + dur
        out.append({"id": f"g:{e.get('UID', '')}{uid_suffix}", "title": e.get("SUMMARY", "").strip(),
                    "date": s.date().isoformat(), "start": None if allday else s.strftime("%H:%M"),
                    "end": None if allday else en.strftime("%H:%M"), "all_day": allday,
                    "location": e.get("LOCATION") or None, "free": e.get("TRANSP", "") == "TRANSPARENT",
                    "recurring": "RRULE" in e or "RECURRENCE-ID" in e})

    for e in evs:
        if "DTSTART" not in e or "RECURRENCE-ID" in e:
            continue
        s, allday = e["DTSTART"]
        if "RRULE" in e:
            ex = set(e["EXDATE"])
            for o in occurrences(s, e["RRULE"], lo, hi):
                if o in ex:
                    continue
                ov = overrides.pop((e.get("UID"), o), None)
                if ov:
                    if "DTSTART" in ov and lo <= ov["DTSTART"][0] <= hi:
                        add(ov, ov["DTSTART"][0], ov["DTSTART"][1], "_" + o.strftime("%Y%m%dT%H%M"))
                    continue
                add(e, o, allday, "_" + o.strftime("%Y%m%dT%H%M"))
        elif lo <= s <= hi:
            add(e, s, allday)
    for ov in overrides.values():               # moved occurrences whose original slot is outside the window
        if "DTSTART" in ov and lo <= ov["DTSTART"][0] <= hi:
            add(ov, ov["DTSTART"][0], ov["DTSTART"][1], "_moved")
    out.sort(key=lambda x: (x["date"], x["start"] or ""))
    return out


# ------------------------------------------------------------------
def window():
    try:
        sem = json.loads((HERE / "curated.json").read_text()).get("semester", {})
        hi = dt.date.fromisoformat(sem.get("exams_until", "2027-02-28"))
    except Exception:
        hi = dt.date.today() + dt.timedelta(days=120)
    lo = dt.date.today() - dt.timedelta(days=21)
    return (dt.datetime.combine(lo, dt.time(), TZ), dt.datetime.combine(hi, dt.time(23, 59), TZ))


def refresh() -> dict:
    lo, hi = window()
    url, err, text, source = ical_url(), None, None, None
    if url:
        try:
            import requests
            r = requests.get(url, timeout=30, headers={"User-Agent": "ceid-dashboard"})
            r.raise_for_status()
            text, source = r.text, "ical"
        except Exception as e:
            err = f"Google Calendar: {type(e).__name__}"      # never echo the secret URL
    if text is None and SEED.exists():
        text, source = SEED.read_text(), "seed"
    res = {"source": source, "fetched": dt.datetime.now(TZ).isoformat(timespec="seconds"),
           "error": err, "events": expand(text, lo, hi) if text else []}
    tmp = CACHE.with_suffix(".tmp")
    tmp.write_text(json.dumps(res, ensure_ascii=False, indent=1))
    tmp.replace(CACHE)
    return res


def load(max_age_h: float = 6) -> dict:
    try:
        c = json.loads(CACHE.read_text())
        age = dt.datetime.now(TZ) - dt.datetime.fromisoformat(c["fetched"])
        if age < dt.timedelta(hours=max_age_h) and (c.get("source") != "seed" or not ical_url()):
            if c.get("source") != "seed" or CACHE.stat().st_mtime >= SEED.stat().st_mtime:
                return c
    except Exception:
        pass
    return refresh()


if __name__ == "__main__":
    r = refresh()
    print(r["source"], r["error"], len(r["events"]))
    for e in r["events"][:20]:
        print(e["date"], e["start"], e["end"], e["title"])
