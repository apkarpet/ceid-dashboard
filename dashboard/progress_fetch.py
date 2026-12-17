"""Read the academic record (Ακαδημαϊκό Έργο) from progress.upatras.gr, with the user solving the CAPTCHA.

Run by server.py as a child process under a Python that has Playwright. Protocol: one JSON object per line.
  child -> server  {"captcha": "<base64 png>", "error": "..."?}   the user must type what the image shows
  server -> child  {"answer": "..."} | {"refresh": true} | {"cancel": true}
  child -> server  {"done": true, "frames": [...]}                 raw page text + table rows of the record
  child -> server  {"fatal": "..."}
The password is read here from the keyring and goes only to idp.upnet.gr (the university login page).
"""
import base64
import json
import re
import subprocess
import sys

from playwright.sync_api import sync_playwright

USER = sys.argv[1]                                 # the UpnetID, passed by server.py from config.json
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/141.0.0.0 Safari/537.36"


def say(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def ask():
    line = sys.stdin.readline()
    if not line:
        return {"cancel": True}
    try:
        return json.loads(line)
    except ValueError:
        return {"cancel": True}


def password():
    r = subprocess.run(["secret-tool", "lookup", "service", "ceid-eclass", "username", USER],
                       capture_output=True, text=True)
    return r.stdout.rstrip("\n")


def record_frame(pg):
    return next((f for f in pg.frames if "ZUPS_PIQ_ST_ACAD_WORK" in f.url), None)


def captcha_png(fr):
    """Screenshot of the CAPTCHA picture: the widest image in the record frame."""
    best, area = None, 0
    for img in fr.locator("img").all():
        try:
            bb = img.bounding_box()
        except Exception:
            bb = None
        if bb and bb["width"] >= 120 and bb["height"] >= 30 and bb["width"] * bb["height"] > area:
            best, area = img, bb["width"] * bb["height"]
    return base64.b64encode(best.screenshot()).decode() if best else None


def dump(pg):
    out = []
    for f in pg.frames:
        if "matrix.upatras.gr" not in f.url:
            continue
        try:
            rows = f.evaluate("""() => [...document.querySelectorAll('tr')].map(tr =>
                [...tr.children].filter(c => c.tagName === 'TD' || c.tagName === 'TH').map(c => c.innerText.trim()))
                .filter(r => r.some(x => x))""")
            text = f.evaluate("() => document.body ? document.body.innerText : ''")
        except Exception:
            rows, text = [], ""
        out.append({"url": f.url.split(";")[0], "rows": rows, "text": text})
    return out


def main():
    pw = password()
    if not pw:
        return say({"fatal": "Δεν βρέθηκε κωδικός στο keyring (ceid-eclass)."})
    with sync_playwright() as p:
        b = p.chromium.launch()
        ctx = b.new_context(viewport={"width": 1400, "height": 1000}, locale="el-GR", user_agent=UA)
        pg = ctx.new_page()
        pg.set_default_timeout(45000)
        pg.goto("https://progress.upatras.gr/", wait_until="domcontentloaded")
        pg.fill("input[name=j_username]", USER)
        pg.fill("input[name=j_password]", pw)
        pg.click("button[name=_eventId_proceed], input[name=_eventId_proceed], button[type=submit]")
        try:
            pg.wait_for_url(re.compile(r"progress\.upatras\.gr.*/irj/portal"), timeout=60000)
        except Exception:
            return say({"fatal": "Η σύνδεση στο progress απέτυχε."})
        pg.wait_for_timeout(3000)
        pg.get_by_text("Ακαδημαϊκό Έργο", exact=True).first.click()
        pg.wait_for_timeout(7000)
        fr = record_frame(pg)
        if not fr:
            return say({"fatal": "Δεν άνοιξε η σελίδα «Ακαδημαϊκό Έργο»."})
        fr.locator("div.lsButton--design-next").first.click()       # shows the CAPTCHA
        pg.wait_for_timeout(5000)

        err = None
        for _ in range(5):
            fr = record_frame(pg)
            img = captcha_png(fr) if fr else None
            if not img:
                break                                                # no CAPTCHA any more: we're through
            say({"captcha": img, "error": err})
            msg = ask()
            if msg.get("cancel"):
                b.close()
                return
            if msg.get("refresh"):
                try:
                    fr.locator("img[title*='νανέ'], img[alt*='νανέ'], div.lsButton--design-standard").last.click()
                except Exception:
                    pass
                pg.wait_for_timeout(2500)
                err = None
                continue
            fr.locator("input[type=text]:visible").last.fill(str(msg.get("answer", ""))[:20])
            fr.locator("div.lsButton--design-next").first.click()
            pg.wait_for_timeout(8000)
            err = "Λάθος κωδικός, δοκίμασε ξανά."
        else:
            b.close()
            return say({"fatal": "Πολλές λάθος προσπάθειες."})

        pg.wait_for_timeout(2000)
        say({"done": True, "frames": dump(pg)})
        b.close()


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # report, never hang the dashboard
        say({"fatal": f"{type(e).__name__}: {str(e)[:200]}"})
