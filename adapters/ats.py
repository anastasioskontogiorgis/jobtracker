"""
Employers' own job lists, read first-hand.

Most tech employers run their careers page on an applicant-tracking system
that publishes the list of open jobs as plain JSON, no key needed. Reading it
directly beats any job board: nothing is stale (a job leaves the list when it
closes), nothing is re-worded, and a posting appears the day it opens.

The watchlist is data/companies.json:

    {"name": "Rohlik Group", "ats": "ashby", "slug": "rohlik", "tags": ["prague"]}

ats is one of  greenhouse | lever | lever-eu | ashby | workable | recruitee.
To add an employer, open its careers page, look at where a job link points
(job-boards.greenhouse.io/<slug>, jobs.lever.co/<slug>, jobs.ashbyhq.com/<slug>,
apply.workable.com/<slug>, <slug>.recruitee.com) and add a line.

Boards that the staleness check discovers while verifying postings
(out/employers.json) are swept as well, so the watchlist grows by itself.

Verified 26 Nov 2026: endpoints and field names for all six. Big boards are
several megabytes (Wayve 3 MB), which is fine.

Only postings in Czechia or open to remote work are passed on; an on-site job
in London or Berlin is counted and skipped here, because the location rule
would drop it anyway. Set "keepElsewhere": ["reinforcement learning", ...] in
the channel to let named topics through regardless (they are then flagged
"elsewhere -- relocation").
"""

import html as htmlmod
import json
import os
import re
from datetime import datetime, timezone

from .generic import HEADERS, html_to_text

URLS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true",
    "lever": "https://api.lever.co/v0/postings/{slug}?mode=json",
    "lever-eu": "https://api.eu.lever.co/v0/postings/{slug}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{slug}",
    "workable": "https://apply.workable.com/api/v1/widget/accounts/{slug}",
    "recruitee": "https://{slug}.recruitee.com/api/offers/",
}
NEAR = re.compile(r"prague|praha|czech|brno|\bcz\b|remote|emea|europe|\beu\b|anywhere|worldwide|global|home[- ]based|distributed|"
                  r"work from home|multiple locations|various", re.I)


def _day(v):
    if isinstance(v, (int, float)):
        try:
            return datetime.fromtimestamp(v / 1000 if v > 1e11 else v, timezone.utc).date().isoformat()
        except Exception:                                   # noqa: BLE001
            return ""
    return str(v or "")[:10]


def _greenhouse(d):
    for j in d.get("jobs", []):
        yield {"title": j.get("title"), "url": j.get("absolute_url"), "location": (j.get("location") or {}).get("name", ""),
               "datePosted": _day(j.get("first_published") or j.get("updated_at")),
               "description": html_to_text(htmlmod.unescape(j.get("content") or "")), "company": j.get("company_name")}


def _lever(d):
    for j in d if isinstance(d, list) else []:
        c = j.get("categories") or {}
        where = " | ".join(x for x in [c.get("location"), " / ".join(c.get("allLocations") or []), j.get("workplaceType"), j.get("country")] if x)
        yield {"title": j.get("text"), "url": j.get("hostedUrl"), "location": where, "datePosted": _day(j.get("createdAt")),
               "description": (j.get("descriptionPlain") or "") + "\n" + "\n".join(
                   "%s\n%s" % (l.get("text", ""), html_to_text(l.get("content", ""))) for l in j.get("lists") or [])}


def _ashby(d):
    for j in d.get("jobs", []):
        if j.get("isListed") is False:
            continue
        sec = " / ".join(str((s or {}).get("location") or "") for s in j.get("secondaryLocations") or [])
        where = " | ".join(x for x in [j.get("location"), sec, "Remote" if j.get("isRemote") else "", j.get("workplaceType")] if x)
        yield {"title": j.get("title"), "url": j.get("jobUrl"), "location": where, "datePosted": _day(j.get("publishedAt")),
               "description": j.get("descriptionPlain") or html_to_text(j.get("descriptionHtml") or "")}


def _workable(d):
    for j in d.get("jobs", []):
        locs = " / ".join(", ".join(x for x in [l.get("city"), l.get("country")] if x) for l in j.get("locations") or [])
        where = " | ".join(x for x in [", ".join(x for x in [j.get("city"), j.get("country")] if x), locs,
                                       "Remote" if j.get("telecommuting") else ""] if x)
        yield {"title": j.get("title"), "url": j.get("url") or j.get("shortlink"), "location": where,
               "datePosted": _day(j.get("published_on") or j.get("created_at")), "description": "", "needsDetail": True}


def _recruitee(d):
    for j in d.get("offers", []):
        where = " | ".join(x for x in [j.get("location"), "Remote" if j.get("remote") else ""] if x)
        yield {"title": j.get("title"), "url": j.get("careers_url"), "location": where,
               "datePosted": _day(j.get("published_at") or j.get("created_at")),
               "description": html_to_text((j.get("description") or "") + " " + (j.get("requirements") or ""))}


PARSERS = {"greenhouse": _greenhouse, "lever": _lever, "lever-eu": _lever, "ashby": _ashby, "workable": _workable, "recruitee": _recruitee}


def watchlist(root):
    """data/companies.json plus boards the staleness check has identified with confidence."""
    boards, seen = [], set()
    try:
        with open(os.path.join(root, "data", "companies.json"), encoding="utf-8") as f:
            for c in json.load(f).get("companies", []):
                if c.get("ats") in URLS and c.get("slug") and not c.get("off"):
                    boards.append(c)
                    seen.add((c["ats"], c["slug"]))
    except (OSError, ValueError):
        pass
    try:
        with open(os.path.join(root, "out", "employers.json"), encoding="utf-8") as f:
            for name, hit in (json.load(f).get("companies") or {}).items():
                if hit.get("ats") in URLS and hit.get("confident") and (hit["ats"], hit["slug"]) not in seen:
                    boards.append({"name": name.title(), "ats": hit["ats"], "slug": hit["slug"], "tags": ["discovered"]})
                    seen.add((hit["ats"], hit["slug"]))
    except (OSError, ValueError):
        pass
    return boards


def collect(page, urls, log, ctx=None):
    ctx = ctx or {}
    req = ctx.get("request")
    ch = ctx.get("channel") or {}
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    keep_else = [k.lower() for k in (ch.get("filters") or {}).get("keepElsewhere") or []]
    boards = watchlist(root)
    if req is None or not boards:
        log("    no HTTP client or an empty watchlist (data/companies.json)")
        return []
    rows, seen, failed, empty = [], set(), [], []
    total = far = 0
    for b in boards:
        url = URLS[b["ats"]].format(slug=b["slug"])
        try:
            r = req.get(url, headers={**HEADERS, "accept": "application/json"}, timeout=60000)
            data = r.json() if r.ok else None
        except Exception:                                   # noqa: BLE001
            data = None
        if data is None:
            failed.append("%s (%s/%s)" % (b["name"], b["ats"], b["slug"]))
            continue
        n = kept = 0
        for j in PARSERS[b["ats"]](data):
            if not j.get("title") or not j.get("url"):
                continue
            n += 1
            if j["url"] in seen:
                continue
            seen.add(j["url"])
            where = j.get("location") or ""
            near = bool(NEAR.search(where)) or not where.strip()
            if not near:
                blob = (j["title"] + " " + (j.get("description") or "")[:1500]).lower()
                if not any(k in blob for k in keep_else):
                    far += 1
                    continue
                j["elsewhere"] = True
            j["company"] = b["name"] if b.get("tags") != ["discovered"] or not j.get("company") else j["company"]
            j.update({"board": b["ats"], "detailSource": "ats", "employerBoard": "%s/%s" % (b["ats"], b["slug"]),
                      "raw": "tags: " + ", ".join(b.get("tags") or [])})
            rows.append(j)
            kept += 1
        total += n
        if not n:
            empty.append(b["name"])
        log("    %-28s %-10s %4d open, %3d in Czechia / remote%s" % (b["name"][:28], b["ats"], n, kept, "" if n else "   (board is empty)"))
    log("    %d employer board(s) read, %d open jobs; %d on-site elsewhere skipped" % (len(boards) - len(failed), total, far))
    if failed and len(failed) == len(boards):
        log("    ! none of the %d boards answered -- that is the network (offline, proxy, firewall), not the watchlist" % len(boards))
    elif failed:
        log("    ! could not read %d board(s) -- the slug may have changed; fix or remove in data/companies.json:" % len(failed))
        for f in failed:
            log("        " + f)
    return rows
