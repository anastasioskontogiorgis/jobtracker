"""
Hacker News "Ask HN: Who is hiring?" -- the monthly thread, via the public
Algolia HN API (verified 26 Nov 2026).

Each top-level comment is one employer's advert, by convention starting
"Company | Role | Location | Remote/Onsite | ...". There are no fields, so the
first line is parsed: the company is the first segment, the role the first
segment that looks like a job title, the location whichever segments name a
place or say remote. Small (a few hundred adverts a month) but written by the
hiring teams themselves, and strong on research-flavoured and remote roles.
"""

import re
from urllib.parse import quote

from .generic import HEADERS, html_to_text

API = "https://hn.algolia.com/api/v1/search_by_date"
ROLE = re.compile(r"engineer|scientist|research|developer|\bml\b|machine learning|\bai\b|data|analyst|quant|statistic|"
                  r"robotic|founding|software|backend|full[- ]?stack", re.I)
TARGET = re.compile(r"((applied|research|staff|senior|principal|lead|founding)\s+)?(machine learning|ml|ai|data|research|applied|"
                    r"quantitative|reinforcement learning|robotics)\s+(engineers?|scientists?|researchers?|analysts?)", re.I)
PLACE = re.compile(r"remote|onsite|on-site|hybrid|europe|\beu\b|emea|worldwide|anywhere|\b[A-Z][a-z]+, [A-Z]{2}\b|london|berlin|"
                   r"prague|czech|brno|vienna|amsterdam|paris|zurich|munich|usa|\bus\b|uk\b|canada|germany", re.I)


def parse_first_line(text):
    first = next((l.strip() for l in text.split("\n") if l.strip()), "")
    segs = [s.strip() for s in re.split(r"\s*[|•·]\s*|\s+[-–—]\s+", first) if s.strip()]
    if not segs:
        return "", "", ""
    company = re.sub(r"\s*\(.*?\)\s*$", "", segs[0])[:80]
    roles = [s for s in segs[1:] if ROLE.search(s) and not re.match(r"https?://", s)]
    places = [s for s in segs[1:] if PLACE.search(s) and s not in roles]
    return company, (roles[0] if roles else ""), " | ".join(places)


def collect(page, urls, log, ctx=None):
    ctx = ctx or {}
    req = ctx.get("request")
    hdr = {**HEADERS, "accept": "application/json"}
    try:
        r = req.get(API + "?tags=story,author_whoishiring&hitsPerPage=8", headers=hdr, timeout=30000)
        threads = [h for h in r.json().get("hits", []) if str(h.get("title", "")).startswith("Ask HN: Who is hiring")]
    except Exception as e:                                  # noqa: BLE001
        log("    ! could not find the thread: %s" % str(e).split("\n")[0])
        return []
    if not threads:
        log("    ! no 'Who is hiring' thread in the latest stories")
        return []
    rows, seen = [], set()
    months = threads[:1] if ctx.get("quick") else threads[:2]       # this month and last
    terms = ((ctx.get("channel") or {}).get("search") or {}).get("queries") or ["machine learning"]
    for th in months:
        sid = th["objectID"]
        n = 0
        for q in terms:
            for pg in range(0, 3):
                try:
                    r = req.get("%s?tags=comment,story_%s&query=%s&hitsPerPage=100&page=%d" % (API, sid, quote('"%s"' % q), pg),
                                headers=hdr, timeout=30000)
                    d = r.json()
                except Exception:                           # noqa: BLE001
                    break
                for h in d.get("hits", []):
                    if str(h.get("parent_id")) != str(sid) or h["objectID"] in seen:      # replies are not adverts
                        continue
                    seen.add(h["objectID"])
                    text = html_to_text((h.get("comment_text") or "").replace("<p>", "\n"))
                    company, role, where = parse_first_line(text)
                    if not role or not TARGET.search(role):
                        m = TARGET.search(text)             # the target role may be further down the advert
                        role = m.group(0).strip() if m else role
                    # one comment often lists several roles: the first line stands for all of them
                    rows.append({"title": role or ("%s -- several roles, see advert" % company), "titleUncertain": not role,
                                 "gateText": text[:1500], "company": company, "location": where or text[:300],
                                 "url": "https://news.ycombinator.com/item?id=%s" % h["objectID"], "raw": text[:400],
                                 "description": text, "datePosted": str(h.get("created_at") or "")[:10],
                                 "board": "hn", "detailSource": "api"})
                    n += 1
                if pg + 1 >= int(d.get("nbPages") or 1):
                    break
        log("    %-66s %3d advert(s) matching %d search(es)" % (th.get("title", "")[:66], n, len(terms)))
    return rows
