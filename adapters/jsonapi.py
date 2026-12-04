"""
Generic adapter for boards with a public JSON feed. Configured entirely in
data/channels.json, so adding or repairing one needs no code:

    "fetch":  {"adapter": "jsonapi"},
    "api":    {"list": "jobs",            # key holding the records; "" if the top level is the list
               "skipFirst": false,        # RemoteOK puts a legal notice in element 0
               "urlTemplate": "",         # build the posting URL from record fields: ".../t/{slug}/{id}"
               "skipIf": "",              # skip records where this field is truthy
               "fields": {"title": "jobTitle", "company": "companyName", "url": "url",
                          "location": "jobGeo", "description": "jobDescription",
                          "date": "pubDate", "level": "jobLevel", "tags": "jobIndustry"}}

A field may be a list of names to try in order, and a name may be a dotted
path ("company.name", "topic_list.topics"). "remote" names a true/false field
that, when true, puts "Remote" in front of the location. Lists in the data are joined
with ", ". Dates given as Unix seconds are converted. Every record already
carries its full description, so no posting page needs to be opened.
"""

import time
from datetime import datetime, timezone

from .generic import HEADERS, html_to_text

# 30 Nov 2026: Himalayas answered HTTP 429 (too many requests) to 16 of its 48
# searches, so those terms were never searched. The adapter now waits between
# requests once a feed has refused one, honours Retry-After, and tries again.
RETRIES = 3
BACKOFF = 12          # seconds before the first retry when the feed does not say
SLEEP = time.sleep    # replaced in the tests


def _retry_after(r):
    try:
        v = (r.headers or {}).get("retry-after")
        return min(90, max(1, int(float(v)))) if v else None
    except Exception:                                       # noqa: BLE001
        return None


def _fetch(req, url, log, short, state):
    """GET with polite back-off on 429/503. state["gap"] is the pause kept between requests after a refusal."""
    if state.get("gap"):
        SLEEP(state["gap"])
    r = None
    for attempt in range(RETRIES + 1):
        r = req.get(url, headers={**HEADERS, "accept": "application/json"}, timeout=45000)
        if r.status not in (429, 503) or attempt == RETRIES:
            return r
        wait = _retry_after(r) or BACKOFF * (attempt + 1)
        state["gap"] = max(state.get("gap") or 0, 3.0)
        log("    %-66s   HTTP %d, waiting %ds and trying again" % (short, r.status, wait))
        SLEEP(wait)
    return r


def _dig(rec, path):
    """'company.name' walks into nested objects; a list of objects is flattened to its text values."""
    v = rec
    for part in str(path).split("."):
        if isinstance(v, dict):
            v = v.get(part)
        else:
            return None
    return v


def _flat(v):
    if isinstance(v, dict):
        return ", ".join(str(x) for x in v.values() if isinstance(x, (str, int, float)) and not isinstance(x, bool) and str(x))
    return str(v)


def _get(rec, name):
    for n in (name if isinstance(name, list) else [name]):
        if not n:
            continue
        v = _dig(rec, n)
        if v not in (None, "", []):
            if isinstance(v, list):
                return " | ".join(_flat(x) for x in v)
            if isinstance(v, bool):
                return "yes" if v else ""
            return v
    return ""


def _date(v):
    if isinstance(v, (int, float)) or (isinstance(v, str) and v.isdigit()):
        try:
            return datetime.fromtimestamp(int(v), timezone.utc).isoformat(timespec="seconds")
        except Exception:                                   # noqa: BLE001
            return ""
    return str(v or "")


def collect(page, urls, log, ctx=None):
    ctx = ctx or {}
    req = ctx.get("request")
    api = (ctx.get("channel") or {}).get("api") or {}
    fields = api.get("fields") or {}
    board = (ctx.get("channel") or {}).get("id", "api")
    rows, seen = [], set()
    state = {"gap": float(((ctx.get("channel") or {}).get("fetch") or {}).get("delay") or 0)}
    for u in urls:
        if req is None:
            log("    ! no HTTP client available")
            break
        short = u.split("//", 1)[-1][:66]
        try:
            r = _fetch(req, u, log, short, state)
        except Exception as e:                              # noqa: BLE001
            log("    ! request failed: %s" % str(e).split("\n")[0])
            continue
        if not r.ok:
            log("    %-66s ! HTTP %d" % (short, r.status))
            continue
        try:
            data = r.json()
        except Exception:                                   # noqa: BLE001
            log("    %-66s ! not JSON (first bytes: %r)" % (short, r.text()[:60]))
            continue
        key = api.get("list") or ""
        recs = (_dig(data, key) or []) if (key and isinstance(data, dict)) else data
        if not isinstance(recs, list):
            log("    %-66s ! expected a list under %r, got %s; keys: %s" % (
                short, key, type(recs).__name__, list(data)[:8] if isinstance(data, dict) else ""))
            continue
        if api.get("skipFirst"):
            recs = recs[1:]
        n = usable = 0
        for j in recs:
            if not isinstance(j, dict):
                continue
            url = str(_get(j, fields.get("url", "url")))
            if api.get("urlTemplate"):          # e.g. Discourse: "https://host/t/{slug}/{id}"
                try:
                    url = api["urlTemplate"].format(**{k: v for k, v in j.items() if isinstance(v, (str, int))})
                except (KeyError, IndexError):
                    url = ""
            title = " ".join(str(_get(j, fields.get("title", "title"))).split())
            if not url or not title:
                continue
            if api.get("skipIf") and j.get(api["skipIf"]):      # e.g. pinned forum topics
                continue
            where = str(_get(j, fields.get("location", "location")))
            if fields.get("remote") and _get(j, fields["remote"]):
                where = ("Remote | " + where).strip(" |")
            usable += 1
            if url in seen:
                continue
            seen.add(url)
            level = str(_get(j, fields.get("level", "")))
            rows.append({
                "title": title,
                "company": str(_get(j, fields.get("company", "company"))),
                "location": where,
                "badges": [level] if level else [],
                "url": url,
                "raw": "tags: %s" % _get(j, fields.get("tags", "tags")),
                "description": html_to_text(str(_get(j, fields.get("description", "description")))),
                "datePosted": _date(_get(j, fields.get("date", "date"))),
                "board": board,
                "detailSource": "api",
            })
            n += 1
        if recs and not usable:
            log("    %-66s ! %d records but none had the configured title/url fields; record keys: %s" % (
                short, len(recs), list(recs[0])[:12] if isinstance(recs[0], dict) else ""))
        else:
            log("    %-66s %3d record(s), %3d new" % (short, len(recs), n))
    return rows
