"""
Generic adapter for boards whose listing pages are plain server-rendered
HTML: read every page of the listing and take the links that match a
pattern. Configured in data/channels.json:

    "search": {"urls": ["https://www.cocuma.cz/jobs/"],
               "pageTemplate": "https://www.cocuma.cz/jobs/page/{n}/", "pages": 12},
    "fetch":  {"adapter": "listing", "linkPattern": "/job/[^/]+/\\d+/"}

Pages are fetched without a browser; paging stops at the first page that
adds nothing new. If the plain request finds no links at all, the first
page is retried in the browser, in case the board renders by script.

Used for Cocuma and Jobstack.it. On both, the link wraps the whole card, so
its text is "<company> <title> <city> <type>" in some order. The link's
title attribute is used as the job title where the board sets one (Cocuma
does); otherwise the whole card text stands in for the title until the
posting page gives the real one, and the role filter runs on that text.
"""

import re
from urllib.parse import urljoin

from .generic import HEADERS, card_rows, diagnose, html_to_text, prepare

_A = re.compile(r"<a\b([^>]*)>(.*?)</a>", re.I | re.S)
_HREF = re.compile(r'href\s*=\s*["\']([^"\']+)', re.I)
_TITLE = re.compile(r'\btitle\s*=\s*"([^"]+)"|\btitle\s*=\s*\'([^\']+)\'', re.I)


def parse_links(html_text, base, pat):
    out = []
    for attrs, inner in _A.findall(html_text or ""):
        h = _HREF.search(attrs)
        if not h:
            continue
        url = urljoin(base, h.group(1).replace("&amp;", "&"))
        if not pat.search(url):
            continue
        t = _TITLE.search(attrs)
        title_attr = (t.group(1) or t.group(2)) if t else ""
        lines = [l for l in html_to_text(inner).split("\n") if l.strip()]
        out.append((url, html_to_text(title_attr).strip(), lines))
    return out


def collect(page, urls, log, ctx=None):
    ctx = ctx or {}
    req = ctx.get("request")
    ch = ctx.get("channel") or {}
    f = ch.get("fetch") or {}
    s = ch.get("search") or {}
    pat = re.compile(f.get("linkPattern") or r"/job/")
    board = ch.get("id", "listing")
    pages = list(urls)
    if s.get("pageTemplate"):       # plain HTTP, a few seconds for the whole board: never worth cutting short
        pages += [s["pageTemplate"].replace("{n}", str(n)) for n in range(2, int(s.get("pages") or 1) + 1)]
    rows, seen = [], set()
    empty_streak = 0
    for i, u in enumerate(pages):
        html_text = ""
        if req is not None:
            try:
                r = req.get(u, headers=HEADERS, timeout=30000)
                if r.ok:
                    html_text = r.text()
                elif r.status == 404 and i > 0:
                    break                                   # ran past the last page
            except Exception as e:                          # noqa: BLE001
                log("    ! %s: %s" % (u, str(e).split("\n")[0]))
        links = parse_links(html_text, u, pat)
        new = 0
        for url, title_attr, lines in links:
            key = url.split("?")[0]
            if key in seen:
                continue
            seen.add(key)
            text = " | ".join(lines)
            title = title_attr or (lines[0] if lines else "")
            # Company: with a title attribute the card reads "<company> <title> <city>"
            # (Cocuma); without one it reads "<title> <company> <city>" (Jobstack).
            others = [l for l in lines if l != title and len(l) < 60]
            where = text
            if title_attr:
                # Cocuma's card can arrive as ONE line: "2N R&D Manager - SW Development Praha Full-time".
                # The title attribute says where the title is, so the employer is what precedes it.
                for l in lines:
                    i = l.find(title_attr)
                    if i > 0:
                        others = [l[:i].strip(" -|·")] + others
                        where = l[i + len(title_attr):]
                        break
            rows.append({
                "title": title,
                "titleUncertain": not title_attr,
                "gateText": text,
                "company": others[0] if others else "",
                "location": where,
                "url": url,
                "raw": text[:800],
                "board": board,
                "needsDetail": True,
            })
            new += 1
        log("    %-66s %3d link(s), %3d new" % (u.split("//")[-1][:66], len(links), new))
        if i == 0 and not links:
            log("    nothing in the plain HTML; trying the browser")
            if prepare(page, u, log, scrolls=4):
                found = [r for r in card_rows(page, "a[href]", u, board) if pat.search(r["url"])]
                for r in found:
                    r["needsDetail"] = True
                    r["gateText"] = r.get("raw", "")
                rows.extend(found)
                log("    browser found %d posting link(s)" % len(found))
                if not found:
                    diagnose(page, u, log, ctx.get("debug_dir"))
            break
        empty_streak = empty_streak + 1 if new == 0 else 0
        if empty_streak >= 2:
            break
    return rows
