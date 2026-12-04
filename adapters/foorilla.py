"""
foorilla.com/hiring -- the successor to ai-jobs.net. BEST EFFORT.

What is known (checked 19 Nov 2026):
  * aijobs.net and ai-jobs.net both redirect here.
  * the page is an app: the list of jobs is drawn by script, so nothing is
    in the HTML a plain request gets. A real browser is required.
  * robots.txt allows /hiring/jobs/ (only /hiring/jobs/*/apply/ is closed),
    so individual postings live under /hiring/jobs/...
  * the 19 Nov run saw 237 links on the rendered page, 78 of them job-shaped
    -- and rejected every one, because the link text was not a plain title.
  * its filters ([QJ] job search, [-R] exclude remote, [CR] city radius...)
    are settings inside the app with no documented URL form, and the API is
    paid. So this adapter cannot apply them; it reads the default feed and
    whatever the optional search URLs return, scrolling to load more, and
    leaves the filtering to the same role/seniority/location rules as every
    other channel.

So: take every /hiring/jobs/ link, climb to the card around it for the
text, and read each survivor's own page for the real details. If this
returns nothing, run   python3 sweep.py --channel foorilla --debug
and the log will list the link shapes actually on the page.
"""

import re

from .generic import card_rows, diagnose, prepare

LINK = "a[href*='/hiring/jobs/']"
# The site marks each row with codes from its legend. The level codes map onto
# the same badges Built In uses, so the seniority rule reads them unchanged.
LEVELS = {"EN": "Junior", "MI": "Mid level", "SE": "Senior level", "EX": "Executive"}
PLACES = {"R": "Remote", "WRA": "Remote anywhere", "RF": "Remote-first", "WH": "Hybrid"}
_CODE = re.compile(r"\[([A-Z]{1,3})\]")
_ROW = re.compile(r"^/hiring/jobs/(?!viewed|applied|latest|export|saved|hidden)[^/]+(/[^/]+)*/?$")


def collect(page, urls, log, ctx=None):
    ctx = ctx or {}
    rows, seen = [], set()
    for u in urls:
        if not prepare(page, u, log, wait_for=LINK, scrolls=0):
            continue
        before = len(seen)
        for _ in range(4 if ctx.get("quick") else 14):       # the list grows as you scroll
            for r in card_rows(page, LINK, u, "foorilla.com", "li, article, tr, [class*='item' i], [class*='row' i]"):
                key = r["url"].split("?")[0].rstrip("/")
                if key in seen or "/apply" in key or "/export" in key or key.endswith("/hiring/jobs") or key.endswith("/latest"):
                    continue
                seen.add(key)
                codes = set(_CODE.findall(r.get("raw") or ""))
                r["badges"] = [LEVELS[c] for c in codes if c in LEVELS]
                place = ", ".join(PLACES[c] for c in codes if c in PLACES)
                r["title"] = _CODE.sub("", r.get("title") or "").strip(" -|")
                r["titleUncertain"] = True              # the posting page has the clean title
                r["company"] = ""                       # ...and the employer
                r["location"] = (place + " | " if place else "") + _CODE.sub("", r.get("raw") or "")[:200]
                r["needsDetail"] = True
                r["gateText"] = _CODE.sub(" ", r.get("raw") or r["title"])
                rows.append(r)
            try:
                page.mouse.wheel(0, 4000)
                page.keyboard.press("End")
                page.wait_for_timeout(900)
            except Exception:                               # noqa: BLE001
                break
        if len(seen) == before:
            # 26 Nov: the rows are not links. The site is built with htmx, and each row
            # most likely carries its posting's address in an hx-get attribute.
            try:
                found = page.evaluate("""() => [...document.querySelectorAll('[hx-get^="/hiring/jobs/"]')].map(e => {
                    const row = e.closest('li, tr, article') || e;
                    return [e.getAttribute('hx-get'), (row.innerText || '').trim().slice(0, 400)]; })""")
            except Exception:                               # noqa: BLE001
                found = []
            for path, text in found or []:
                path = (path or "").split("?")[0]
                if not _ROW.match(path) or not text:
                    continue
                key = "https://foorilla.com" + path.rstrip("/")
                if key in seen:
                    continue
                seen.add(key)
                lines = [l.strip() for l in text.split("\n") if l.strip()]
                codes = set(_CODE.findall(text))
                place = ", ".join(PLACES[c] for c in codes if c in PLACES)
                rows.append({"title": _CODE.sub("", lines[0]).strip(" -|"), "titleUncertain": True, "company": "",
                             "badges": [LEVELS[c] for c in codes if c in LEVELS], "url": key + "/", "raw": " | ".join(lines)[:800],
                             "location": (place + " | " if place else "") + _CODE.sub("", " | ".join(lines[1:]))[:200],
                             "needsDetail": True, "gateText": _CODE.sub(" ", " | ".join(lines)), "board": "foorilla.com"})
        log("    %-66s %3d posting(s)" % (u.split("//")[-1][:66], len(seen) - before))
        if len(seen) == before:
            diagnose(page, u, log, ctx.get("debug_dir"))
    return rows
