"""
JustJoin.it -- Central European tech board, mostly Poland.

19 Nov run: 149 offers found, 148 dropped as "no title parsed". The link on
each card is an empty overlay stretched over it, so the link has no text of
its own. Two fixes: card_rows now climbs to the element that does hold the
card's text, and the offer's URL slug -- <company>-<title>-<city>-<category>
-- stands in as the title until the posting page gives the real one.

Almost everything here is on-site or hybrid in Polish cities, so the
location rule requires a remote marker; the survivors are worth a look
mainly because the board publishes salary ranges.
"""

import re

from .generic import card_rows, diagnose, prepare

LINK = "a[href*='/job-offer/']"
_SLUG = re.compile(r"/job-offer/([^/?#]+)")


def collect(page, urls, log, ctx=None):
    rows, seen = [], set()
    debug = (ctx or {}).get("debug_dir")
    for u in urls:
        if not prepare(page, u, log, wait_for=LINK, scrolls=0, quiet=True):
            continue
        before, on_page = len(seen), set()
        for _ in range(8):                                  # virtualised list: collect while scrolling
            for r in card_rows(page, LINK, u, "justjoin.it", "div[data-index], li, article"):
                key = r["url"].split("?")[0]
                on_page.add(key)
                if key in seen:
                    continue
                seen.add(key)
                m = _SLUG.search(key)
                slug = re.sub(r"-[0-9a-f]{8}$", "", m.group(1)) if m else ""
                r["gateText"] = (r.get("raw") or "") + " " + slug.replace("-", " ")
                if not r.get("title") or len(r["title"]) > 90:
                    r["title"] = slug.replace("-", " ")
                    r["titleFromSlug"] = True
                r["url"] = key
                r["company"] = ""                       # card order varies; the posting page names the employer
                r["needsDetail"] = True
                rows.append(r)
            try:
                page.mouse.wheel(0, 2500)
                page.wait_for_timeout(700)
            except Exception:                               # noqa: BLE001
                break
        log("    %-66s %3d on page, %3d new" % (u.replace("https://justjoin.it", "")[:66], len(on_page), len(seen) - before))
        if not on_page:
            diagnose(page, u, log, debug)
    return rows
