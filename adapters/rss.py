"""
Generic adapter for RSS / Atom job feeds (We Work Remotely, NoDesk).

    "fetch": {"adapter": "rss"},
    "rss":   {"titleSplit": ": ",          # "Company: Role"  -> company, role
              "titleSplitAt": " at ",      # "Role at Company" -> role, company
              "location": ["region", "country"]}

Every item carries its description, so no posting page needs opening.
"""

import re
import xml.etree.ElementTree as ET
from email.utils import parsedate_to_datetime

from .generic import HEADERS, html_to_text


def _local(tag):
    return tag.rsplit("}", 1)[-1].lower()


def _date(s):
    try:
        return parsedate_to_datetime(s).date().isoformat()
    except Exception:                                       # noqa: BLE001
        return (s or "")[:10]


def collect(page, urls, log, ctx=None):
    ctx = ctx or {}
    req = ctx.get("request")
    ch = ctx.get("channel") or {}
    cfg = ch.get("rss") or {}
    rows, seen = [], set()
    for u in urls:
        short = u.split("//", 1)[-1][:66]
        try:
            r = req.get(u, headers={**HEADERS, "accept": "application/rss+xml, application/xml, text/xml"}, timeout=45000)
            if not r.ok:
                log("    %-66s ! HTTP %d" % (short, r.status))
                continue
            root = ET.fromstring(re.sub(rb"^\s+", b"", r.body()))
        except Exception as e:                              # noqa: BLE001
            log("    %-66s ! %s" % (short, str(e).split("\n")[0][:90]))
            continue
        items = [e for e in root.iter() if _local(e.tag) in ("item", "entry")]
        n = 0
        for it in items:
            f = {}
            for c in it:
                k = _local(c.tag)
                v = (c.text or "").strip() or c.attrib.get("href", "")
                if v and k not in f:
                    f[k] = v
            title, url = f.get("title", ""), f.get("link") or f.get("guid") or f.get("id", "")
            if not title or not url or url in seen:
                continue
            seen.add(url)
            company = ""
            if cfg.get("titleSplit") and cfg["titleSplit"] in title:
                company, title = [x.strip() for x in title.split(cfg["titleSplit"], 1)]
            elif cfg.get("titleSplitAt") and cfg["titleSplitAt"] in title:
                title, company = [x.strip() for x in title.rsplit(cfg["titleSplitAt"], 1)]
            where = " | ".join(f[k] for k in cfg.get("location") or ["region", "country", "location"] if f.get(k))
            rows.append({"title": title, "company": company, "location": where, "url": url,
                         "raw": "tags: %s %s" % (f.get("category", ""), f.get("skills", "")),
                         "description": html_to_text(f.get("description") or f.get("summary") or f.get("content") or ""),
                         "datePosted": _date(f.get("pubdate") or f.get("published") or f.get("updated") or ""),
                         "validThrough": _date(f["expires_at"]) if f.get("expires_at") else "",
                         "board": ch.get("id", "rss"), "detailSource": "api"})
            n += 1
        log("    %-66s %3d item(s), %3d new" % (short, len(items), n))
    return rows
