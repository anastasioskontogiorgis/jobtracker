"""
Per-board adapters. Each exposes  collect(page, urls, log, ctx) -> list[dict]

ctx carries: ctx["request"] (shared HTTP client), ctx["channel"] (this
channel's entry from channels.json), ctx["debug_dir"], ctx["quick"].

Three adapters are generic and driven by channels.json alone, so a new board
of one of these shapes needs configuration, not code:

    sitemap   every posting is in a sitemap and the URL slug is the title
              (StartupJobs.cz, ResearchJobs.cz)
    jsonapi   a public JSON feed (Working Nomads, Jobicy, Himalayas, RemoteOK)
    listing   plain server-rendered listing pages (Cocuma, Jobstack.it, ELLIS)
    rss       an RSS/Atom feed (We Work Remotely, NoDesk)

Two more are specific but need no browser:

    ats       employers' own job lists, from data/companies.json
    hnhiring  the monthly Hacker News "Who is hiring?" thread

The rest need a browser and know one board each. An adapter module may also
define parse_detail(html, text) to read its board's posting pages.
"""

from . import ats, builtin, foorilla, generic, hnhiring, jobscz, jsonapi, justjoinit, listing, rss, sitemap  # noqa: F401

REGISTRY = {
    "builtin": builtin, "jobscz": jobscz, "justjoinit": justjoinit, "foorilla": foorilla,
    "sitemap": sitemap, "jsonapi": jsonapi, "listing": listing, "generic": generic,
    "ats": ats, "rss": rss, "hnhiring": hnhiring,
    # names used by older channels.json files
    "startupjobs": sitemap, "workingnomads": jsonapi,
}


def get(name):
    return REGISTRY.get(name or "generic", generic)
