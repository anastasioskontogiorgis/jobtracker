"""
Generic adapter for boards that publish every posting in a sitemap, where
the URL slug is the job title. Reads the WHOLE board each sweep, so no
search word can make it miss a posting: every slug goes through the role
filter, and only the survivors' pages are opened.

    "search": {"urls": ["https://.../sitemap.xml"]},
    "fetch":  {"adapter": "sitemap", "linkPattern": "/nabidka/\\d+/([^/?#]+)"}

linkPattern's first group is the slug. A sitemap index is followed into its
children (image sitemaps skipped). <lastmod>, where present, is kept as the
posting's last-updated date.

Used for StartupJobs.cz (/nabidka/<id>/<slug>) and ResearchJobs.cz
(/job/<slug>/).
"""

import re

from .generic import HEADERS

_URL = re.compile(r"<url>(.*?)</url>", re.S)
_LOC = re.compile(r"<loc>\s*([^<\s]+)\s*</loc>")
_MOD = re.compile(r"<lastmod>\s*([^<\s]+)\s*</lastmod>")


def _fetch(req, u, log):
    try:
        r = req.get(u, headers=HEADERS, timeout=30000)
    except Exception as e:                                  # noqa: BLE001
        log("    ! %s: %s" % (u, str(e).split("\n")[0]))
        return ""
    if not r.ok:
        log("    ! %s answered HTTP %d" % (u, r.status))
        return ""
    return r.text()


def collect(page, urls, log, ctx=None):
    ctx = ctx or {}
    req = ctx.get("request")
    ch = ctx.get("channel") or {}
    pat = re.compile((ch.get("fetch") or {}).get("linkPattern") or r"/job/([^/?#]+)")
    board = ch.get("id", "sitemap")
    rows, seen = [], set()
    queue = list(urls)
    visited = 0
    while queue and visited < 12 and req is not None:
        u = queue.pop(0)
        visited += 1
        xml = _fetch(req, u, log)
        if not xml:
            continue
        if "<sitemapindex" in xml:
            kids = [l for l in _LOC.findall(xml) if "image" not in l and "news" not in l]
            log("    %s is an index of %d sitemap(s)" % (u.split("//")[-1], len(kids)))
            queue.extend(kids)
            continue
        n = 0
        entries = _URL.findall(xml) or ["<loc>%s</loc>" % l for l in _LOC.findall(xml)]
        for e in entries:
            m = _LOC.search(e)
            if not m:
                continue
            loc = m.group(1).replace("&amp;", "&")
            sm = pat.search(loc)
            if not sm or loc in seen:
                continue
            seen.add(loc)
            mod = _MOD.search(e)
            rows.append({
                "title": sm.group(1).strip("/").replace("-", " "),
                "titleFromSlug": True,
                "company": "",
                "location": "",
                "url": loc,
                "board": board,
                "dateUpdated": mod.group(1) if mod else "",
                "needsDetail": True,
            })
            n += 1
        log("    %-60s %4d posting(s) -- all go through the filters" % (u.split("//")[-1][:60], n))
    return rows
