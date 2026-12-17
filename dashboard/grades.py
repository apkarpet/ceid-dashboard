"""Collect grades: eclass gradebooks + assignment grades (online, read-only) and the
electronics-lab grade sheets that ceid-update already downloaded (offline).

Writes grades.json next to this file. Nothing on eclass is changed, nothing is marked read,
and ceid-update's state is not touched, so the session briefing still sees everything new.
"""
from __future__ import annotations

import datetime as dt
import glob
import json
import re
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

HERE = Path(__file__).resolve().parent
BOT = HERE.parent
ROOT = BOT.parent
OUT = HERE / "grades.json"
_cfg = BOT / "config.json"
CFG = json.loads((_cfg if _cfg.exists() else BOT / "config.example.json").read_text())
AM = re.sub(r"\D", "", CFG["username"])          # up1234567 -> 1234567


def course_key(code: str) -> str | None:
    c = CFG["courses"].get(code)
    if not c:
        return None
    parts = c["folder"].split("/")
    return parts[1] if len(parts) > 1 else None


def num(s: str):
    s = (s or "").strip().replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def frac(s: str):
    """'4.5 / 10' -> (4.5, 10); '- / 10' -> (None, 10); '—' -> (None, None)"""
    m = re.match(r"\s*([\d.,]+|-|—)?\s*/\s*([\d.,]+)", s or "")
    if not m:
        return None, None
    return num(m.group(1) or ""), num(m.group(2))


# ------------------------------------------------------------------ online (eclass)
def fetch_eclass() -> dict:
    sys.path.insert(0, str(BOT))
    import ceid_update as cu                      # reuses its UpnetID login + keyring password
    from bs4 import BeautifulSoup

    ec = cu.Eclass()
    ec.login()
    out = {"gradebooks": [], "assignments": [], "errors": []}

    # 1) cross-course gradebook summary, then each gradebook's breakdown
    soup = BeautifulSoup(ec.get("/main/gradebookUserTotal/index.php").text, "html.parser")
    main = soup.find("main") or soup
    for a in main.find_all("a", href=re.compile(r"gradebook_id=")):
        href = cu.urljoin(cu.BASE + "/main/gradebookUserTotal/", a["href"])
        code = re.search(r"course=([A-Za-z0-9_]+)", href).group(1)
        entry = {"code": code, "course": course_key(code), "title": "", "grade": None, "max": None,
                 "parts": [], "url": href}
        try:
            d = BeautifulSoup(ec.get(href).text, "html.parser")
            dm = d.find("main") or d
            h = [t for t in dm.find_all(string=re.compile(r"\S")) if "ΑΣΚΗΣΗ" in t or "ΒΑΘΜΟΛ" in t.upper()]
            entry["title"] = cu.clean_text(a.get_text(" ")) or (cu.clean_text(h[0]) if h else "")
            for tr in dm.find_all("tr"):
                tds = [cu.clean_text(td.get_text(" ")) for td in tr.find_all("td")]
                if len(tds) >= 6:
                    g, mx = frac(tds[4])
                    f, _ = frac(tds[5])
                    entry["parts"].append({"title": tds[0], "date": tds[1], "weight": tds[3],
                                           "grade": g, "max": mx, "weighted": f})
            text = cu.clean_text(dm.get_text("\n"))
            m = re.search(r"Σύνολο:\s*\n?\s*([^\n]+)", text)
            if m:
                entry["grade"], entry["max"] = frac(m.group(1))
        except Exception as e:  # keep going; one broken page shouldn't hide the rest
            out["errors"].append(f"gradebook {href}: {e}")
        # title from the summary row text: "Course (GRADEBOOK TITLE)"
        row = a.find_parent("tr")
        if row:
            t = cu.clean_text(row.get_text(" "))
            m = re.search(r"\((.+)\)\s*[-\d.,]+\s*/\s*[\d.,]+\s*$", t) or re.search(r"\((.+)\)", t)
            if m:
                entry["title"] = m.group(1).strip()
        out["gradebooks"].append(entry)

    # 2) assignment grades (the column eclass shows next to each assignment)
    for code, title in ec.courses().items():
        key = course_key(code)
        if not key or not CFG["courses"][code]["folder"].startswith(CFG.get("semester_folder", "5.semester")):
            continue
        try:
            for w in ec.assignments(code):
                d = w["deadline"]
                if d and d.date() < dt.date.fromisoformat(CFG["baseline_since"]):
                    continue                                    # older academic years
                g = w["grade"].strip()
                out["assignments"].append({"code": code, "course": key, "title": w["title"], "url": w["url"],
                                           "deadline": d.isoformat() if d else None, "submitted": w["submitted"],
                                           "grade": None if g in ("", "-", "—") else g})
        except Exception as e:
            out["errors"].append(f"{title} assignments: {e}")
    return out


# ------------------------------------------------------------------ offline (xlsx sheets)
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}


def xlsx_rows(path: str) -> list[dict]:
    """Minimal .xlsx reader (first sheet) -> list of {column letter: value}. No openpyxl needed."""
    z = zipfile.ZipFile(path)
    ss = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS):
            ss.append("".join(t.text or "" for t in si.iter(f"{{{NS['m']}}}t")))
    sheet = sorted(n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n))[0]
    rows = []
    for r in ET.fromstring(z.read(sheet)).iter(f"{{{NS['m']}}}row"):
        row = {}
        for c in r.findall("m:c", NS):
            v, t = c.find("m:v", NS), c.get("t")
            if t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter(f"{{{NS['m']}}}t"))
            elif v is None:
                val = ""
            elif t == "s":
                val = ss[int(v.text)]
            else:
                val = v.text or ""
            row[re.sub(r"\d", "", c.get("r", ""))] = val
        rows.append(row)
    return rows


def electronics_sheets() -> dict | None:
    """Newest grade sheet of the electronics lab that contains my AM."""
    code = next((c for c, v in CFG["courses"].items() if v["folder"].endswith("electronics_lab")), None)
    if not code:
        return None
    base = ROOT / CFG["courses"][code]["folder"] / CFG["eclass_subfolder"]
    best = None
    for f in glob.glob(str(base / "**" / "*.xlsx"), recursive=True):
        m = re.search(r"(\d{4})_(\d{2})_(\d{2})", Path(f).name)
        stamp = "-".join(m.groups()) if m else ""
        try:
            rows = xlsx_rows(f)
        except Exception:
            continue
        mine = next((r for r in rows if AM in r.values()), None)
        if mine and (best is None or stamp > best[0]):
            best = (stamp, f, rows, mine)
    if not best:
        return None
    stamp, f, rows, mine = best
    header = next((r for r in rows if "Α.Μ." in r.values()), {})
    group = next((v for r in rows[:2] for v in r.values() if "ΟΜΑΔΑ" in v), "")
    sessions, total = [], None
    for col, label in header.items():
        if re.match(r"\d{2}/\d{2}/\d{4}", label):
            sessions.append({"date": label, "grade": num(mine.get(col, ""))})
        elif label.strip() == "-":
            total = num(mine.get(col, ""))
    return {"code": code, "course": course_key(code), "title": "Βαθμοί ασκήσεων εργαστηρίου", "group": group,
            "sessions": sessions, "running_total": total, "sheet": str(Path(f).relative_to(ROOT)), "sheet_date": stamp,
            "note": "Η στήλη «-» του φύλλου είναι το άθροισμα των ασκήσεων / 6."}


# ------------------------------------------------------------------
def refresh(online: bool = True) -> dict:
    prev = json.loads(OUT.read_text()) if OUT.exists() else {}
    res = {"fetched": prev.get("fetched"), "gradebooks": prev.get("gradebooks", []),
           "assignments": prev.get("assignments", []), "errors": []}
    if online:
        try:
            on = fetch_eclass()
            res.update(gradebooks=on["gradebooks"], assignments=on["assignments"],
                       fetched=dt.datetime.now().astimezone().isoformat(timespec="seconds"))
            res["errors"] += on["errors"]
        except Exception as e:
            res["errors"].append(f"eclass: {e}")
    try:
        res["sheets"] = [s for s in [electronics_sheets()] if s]
    except Exception as e:
        res["sheets"] = prev.get("sheets", [])
        res["errors"].append(f"electronics sheets: {e}")
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(res, ensure_ascii=False, indent=1))
    tmp.replace(OUT)
    return res


if __name__ == "__main__":
    r = refresh(online="--offline" not in sys.argv)
    print(json.dumps(r, ensure_ascii=False, indent=1))
