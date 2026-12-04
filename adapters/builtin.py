"""
Built In -- the channel that has worked since the first sweep.

Card shape: the COMPANY comes before the job title in the DOM, so the title
is taken from the text of the /job/ link itself, never by position. Cards
also carry a seniority badge ("Mid level", "Senior level", "Expert/Leader")
which the seniority filter reads -- it catches senior roles whose title does
not say so.

Two quirks, flagged per row: remote postings show a location COUNT
("27 Locations") rather than naming countries, and some descriptions sit
behind a login.

The keyword URLs follow the pattern verified for data-science and
machine-learning: /jobs/eu/czechia/prague/<category>/search/<term-slug>.
"""

from urllib.parse import urljoin

from filters import clean

from .generic import SENIORITY_BADGE, diagnose, is_empty_result, prepare

CARD = "div[data-id='job-card'], div[class*='JobCard'], article[class*='job']"
LINK = "a[href*='/job/']"


def collect(page, urls, log, ctx=None):
    rows, seen = [], set()
    empty = 0
    debug = (ctx or {}).get("debug_dir")
    for u in urls:
        if not prepare(page, u, log, wait_for=LINK, quiet=True, fast=True):
            continue
        try:
            cards = page.eval_on_selector_all(
                CARD + ", " + LINK,
                """els => els.map(e => {
                    const a = e.matches("a[href*='/job/']") ? e : e.querySelector("a[href*='/job/']");
                    if (!a) return null;
                    const card = e.closest("div[data-id='job-card'], div[class*='JobCard'], article") || e.parentElement;
                    return {
                        href: a.getAttribute('href'),
                        title: (a.innerText || '').trim(),
                        text: (card ? card.innerText : e.innerText || '').trim()
                    };
                }).filter(Boolean)""",
            )
        except Exception as e:                              # noqa: BLE001
            log("    ! selector failed: %s" % e)
            cards = []
        on_page, n = set(), 0
        for c in cards:
            href = c.get("href")
            if not href:
                continue
            url = urljoin(u, href)
            key = url.split("?")[0]
            title = " ".join((c.get("title") or "").split())
            if not title:
                continue
            on_page.add(key)          # the card and its link both match; count once
            if key in seen:
                continue
            seen.add(key)
            lines = [" ".join(l.split()) for l in (c.get("text") or "").split("\n") if l.strip()]
            company = next((l for l in lines if l != title and len(l) < 60), "")
            badges = [l for l in lines if SENIORITY_BADGE.match(l)]
            blob = " | ".join(lines)
            rows.append({
                "title": title,
                "company": clean(company),
                "location": " | ".join(l for l in lines[1:7] if l not in (title, company)),
                "badges": badges,
                "url": url,
                "raw": blob[:1500],
                "board": "builtin.com",
                "countriesNotNamed": "Locations" in blob,
                "descriptionGated": "Read Full Description" in blob,
                "needsDetail": True,
            })
            n += 1
        if on_page or debug:
            log("    %-66s %3d on page, %3d new" % (u.replace("https://builtin.com", "")[:66], len(on_page), n))
        else:
            empty += 1
        if not on_page and debug:
            # An empty Built In search is normal: most terms match nothing in
            # Prague. Only worth diagnosing when --debug asks for it.
            diagnose(page, u, log, debug)
    if empty:
        log("    %d other search(es) matched nothing in Prague" % empty)
    return rows
