#!/usr/bin/env python3
"""
Sweep the job channels and build the review queue.

    python3 sweep.py --list                  # channels, how each is read, the search terms
    python3 sweep.py --all                   # full sweep: every channel, every search term
    python3 sweep.py --all --quick           # core terms, first page of each
    python3 sweep.py --channel jobscz --debug
    python3 serve.py                         # then review the queue in the app

A sweep never writes to the pipeline. It writes out/latest.json, which the
app's Review tab shows; you star, dismiss or promote from there (or promote
a whole file with --promote out/candidates-<date>.json [--starred]).

How a posting is judged, in order -- the first failing stage drops it, and
the stage and reason are kept:

  1. role       is the title a target role? (filters.role_check)
  2. seniority  not senior/lead/junior, unless also open to mid-level
  3. location   Prague, remote with Czechia/EU in scope, or (research) Czechia
  4. detail     the posting's own page is read for the real title, employer,
                location and ad text, and stages 1-3 run again on that
  5. language   no Czech requirement; for industry roles, not written in Czech
                unless it says English is the working language

Survivors are ranked 0-100 (filters.rank) from named parts -- role, topics,
level, location, language, employer, freshness, gaps -- so the app can show
why each sits where it does. The rank orders the queue; it is not a fit
judgement. That still comes from reading the ad.
"""

import argparse
import json
import os
import re
import sys
import time
from collections import Counter, OrderedDict
from datetime import date, datetime, timezone
from urllib.parse import quote

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

import filters  # noqa: E402
import taste
import verify  # noqa: E402

DATA = os.path.join(ROOT, "data")
OUT = os.path.join(ROOT, "out")
CHANNELS = os.path.join(DATA, "channels.json")
PROFILE = os.path.join(DATA, "profile.json")
if not os.path.exists(PROFILE):                  # first run: the example profile until you write your own
    PROFILE = os.path.join(DATA, "profile.example.json")
APPS = os.path.join(DATA, "applications.json")
SEEN = os.path.join(OUT, "seen.json")          # posting key -> date first seen
REVIEW = os.path.join(OUT, "review.json")      # decisions made in the Review tab
HISTORY = os.path.join(OUT, "history.json")    # one line of statistics per sweep

NO_FETCH = {"robots_disallowed"}
STAGES = ["collected", "duplicate", "pipeline", "role", "seniority", "location", "language", "seen", "new"]


def log(msg=""):
    print(msg, flush=True)


def load_json(path, default=None):
    if not os.path.exists(path):
        if default is not None:
            return default
        sys.exit("missing file: %s" % path)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def all_channels(cfg):
    for group in cfg.get("groups", []):
        for ch in group.get("channels", []):
            ch = dict(ch)
            ch["group"] = group.get("name", "")
            yield ch


def sweepable(ch):
    f = ch.get("fetch") or {}
    return f.get("status") not in NO_FETCH and bool(f.get("adapter"))


# ------------------------------------------------------------- listing

def cmd_list(cfg, profile):
    terms = profile.get("searchTerms", {})
    log("Channels in data/channels.json (checked %s)\n" % cfg.get("checkedOn", "?"))
    for ch in all_channels(cfg):
        f = ch.get("fetch") or {}
        if sweepable(ch):
            log("  %-14s sweep   %-8s %3d request(s)   %s" % (ch["id"], f.get("method") or f.get("adapter"),
                                                           len(expand_urls(ch, terms, False)), ch.get("name", "")))
        else:
            log("  %-14s manual  %s" % (ch["id"], (f.get("obstacle") or "no adapter")[:80]))
    log("\nSearch terms (data/profile.json -> searchTerms):")
    for k, v in terms.items():
        if isinstance(v, list):
            log("  %-8s %2d: %s" % (k, len(v), ", ".join(v)))


# ----------------------------------------------------- search URL expansion

def term_slug(t):
    return re.sub(r"[^a-z0-9]+", "-", filters.fold(t)).strip("-")


def expand_urls(ch, terms, quick):
    """
    A channel's search block is either a fixed list of urls, or templates
    expanded once per search term:

      "templates": [{"url": "...?q={q}", "terms": ["core", "cz"]}],
      "pages": 2, "pageSuffix": "&page={page}"

    {q} is the URL-encoded term, {slug} the hyphenated ASCII form.
    --quick keeps only the "core" terms and the first page.
    """
    s = ch.get("search") or {}
    urls = list(s.get("urls") or [])
    pages = 1 if quick else int(s.get("pages") or 1)
    suffix = s.get("pageSuffix") or ""
    for tpl in s.get("templates") or []:
        tpl_pages = 1 if quick else int(tpl.get("pages") or pages)
        groups = tpl.get("terms") or ["core"]
        words = []
        if quick:
            if "core" in groups:
                words = list(terms.get("core", []))
            elif not any(g in ("broad", "cz") for g in groups):
                words = [w for g in groups for w in terms.get(g, [])][:3]   # a feed's own terms: first few
            else:
                continue
        else:
            for g in groups:
                words += terms.get(g, [])
        for w in OrderedDict.fromkeys(words):
            base = tpl["url"].replace("{q}", quote(w)).replace("{slug}", term_slug(w))
            urls.append(base)
            for p in range(2, tpl_pages + 1):
                if suffix:
                    urls.append(base + suffix.replace("{page}", str(p)))
    if quick:
        urls = [u for u in urls if "page=" not in u]
    return list(OrderedDict.fromkeys(urls))


# ------------------------------------------------------------- sweeping

def run_channels(ids, headful, cfg, terms, run_ctx, quick):
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        sys.exit("Playwright is not installed. Run:\n  pip install playwright\n  playwright install chromium")
    import adapters

    wanted = list(all_channels(cfg))
    if ids:
        wanted = [c for c in wanted if c["id"] in set(ids)]
        for m in set(ids) - {c["id"] for c in wanted}:
            log("  ? no channel called %r in channels.json" % m)

    rows = []
    pw = sync_playwright().start()
    browser = pw.chromium.launch(headless=not headful)
    context = browser.new_context(
        locale="en-GB", viewport={"width": 1400, "height": 1000},
        user_agent=("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"),
    )
    page = context.new_page()
    run_ctx.update({"request": context.request, "page": page, "_pw": (pw, browser, context),
                    "quick": quick, "channels": {}, "timing": {}})

    for ch in wanted:
        f = ch.get("fetch") or {}
        if f.get("status") in NO_FETCH or not f.get("adapter"):
            continue
        urls = expand_urls(ch, terms, quick)
        log("\n%s  [%s, %d url(s)]" % (ch["id"], f.get("method") or f.get("adapter"), len(urls)))
        mod = adapters.get(f["adapter"])
        run_ctx["channel"] = ch
        run_ctx["channels"][ch["id"]] = ch
        t0 = time.time()
        try:
            found = mod.collect(page, urls, log, run_ctx)
        except Exception as e:                              # noqa: BLE001
            log("    ! adapter raised: %s" % e)
            found = []
        run_ctx["timing"][ch["id"]] = round(time.time() - t0)
        log("    -> %d row(s) in %.0fs" % (len(found), time.time() - t0))
        if not found:
            log("    nothing collected. Re-run this channel with --debug to see what the page served.")
        filt = ch.get("filters") or {}
        for r in found:
            r["channel"] = ch["id"]
            r["channelName"] = ch.get("name", ch["id"])
            r["channelGroup"] = ch.get("group", "")
            r["title"] = filters.clean(r.get("title"))
            r["company"] = filters.clean(r.get("company"))
            r["_assume"] = filt.get("assume")
            r["_requireRemote"] = bool(filt.get("requireRemote"))
        rows.extend(found)
    manual = [c["id"] for c in wanted if not sweepable(c)]
    if manual and not ids:
        log("\nnot swept (browse by hand): " + ", ".join(manual))
    return rows


def close(run_ctx):
    pw, browser, context = run_ctx.get("_pw", (None, None, None))
    for thing in (context, browser):
        try:
            thing and thing.close()
        except Exception:                                   # noqa: BLE001
            pass
    try:
        pw and pw.stop()
    except Exception:                                       # noqa: BLE001
        pass


# ------------------------------------------------------------- judging

def norm(s):
    return re.sub(r"\s+", " ", filters.clean(s or "")).strip().lower()


def company_key(s):
    """'Seznam.cz, a.s.' and 'Seznam.cz' are one employer."""
    t = filters.fold(s)
    t = re.sub(r"\b(s\.? ?r\.? ?o\.?|a\.? ?s\.?|spol\.|inc\.?|ltd\.?|gmbh|llc|se|group|cz|czech republic)\b", " ", t)
    return re.sub(r"[^a-z0-9]+", " ", t).strip()


def known_keys(apps):
    """
    What the pipeline already holds. Company alone is NOT a reason to drop:
    a Target company that starts advertising is exactly what a sweep should
    surface, and a Withdrawn lead rejected one role, not the employer.
    """
    from adapters.generic import canon_url
    urls = {canon_url(a.get("link")) for a in apps if a.get("link")}
    by_company = {}
    for a in apps:
        if a.get("company"):
            by_company.setdefault(company_key(a["company"]), []).append((a.get("role") or "", a.get("status") or ""))
    return urls, by_company


def same_role(a, b):
    wa = set(re.findall(r"[a-z0-9]{3,}", filters.fold_title(a)))
    wb = set(re.findall(r"[a-z0-9]{3,}", filters.fold_title(b)))
    if not wa or not wb:
        return False
    return len(wa & wb) / min(len(wa), len(wb)) >= 0.7


def loc_text(r):
    return " | ".join(str(r.get(k) or "") for k in ("location", "detailLocation", "workplaceHint") if r.get(k))


def gate(r, final=False):
    """
    Run the cheap checks. Returns (stage, reason) on failure, else (None, "").

    Before a posting's own page has been read (final=False) some rows only
    have a stand-in title -- a URL slug, or a whole card's text -- so the role
    test runs on that text, and a row with no location yet is not judged on
    location. Once the page has been read (final=True) everything is judged
    on the real title and location.
    """
    provisional = (not final) and (r.get("titleUncertain") or r.get("titleFromSlug"))
    text = (r.get("gateText") or r.get("title")) if provisional else r.get("title")
    research = filters.is_research(text, r.get("company"))
    r["research"] = research
    tier, why = filters.role_tier(text, r.get("professions"))
    if not tier:
        return "role", why
    r["tier"], r["tierNote"] = tier, (why if tier == "wide" else "")
    ok, why = filters.seniority_check(text, r.get("badges") or [])
    if not ok:
        return "seniority", why
    r["seniorityNote"] = why
    if final or r.get("description"):
        ok, why, note = filters.field_check(r.get("title"), r.get("description"), research, r.get("company"))
        if not ok:
            return "field", why
        r["fieldNote"] = note
    lt = loc_text(r)
    if not final and r.get("needsDetail") and not lt.strip():
        return None, ""                                     # decide once the page is read
    if r.get("elsewhere"):
        # an employer-board posting on a topic the channel lets through wherever it is (see adapters/ats.py)
        r["locationNote"] = "elsewhere (%s) -- would mean relocating" % (r.get("location") or "")[:60]
        return None, ""
    ok, why, note = filters.location_check(lt, research, r.get("_assume"), r.get("_requireRemote"))
    if not ok:
        return "location", why
    r["locationNote"] = note
    return None, ""


def enrich(r, run_ctx):
    """Read the posting's own page and fold what it says into the row."""
    import adapters
    from adapters.generic import fetch_detail
    ch = run_ctx.get("channels", {}).get(r["channel"], {})
    mod = adapters.get((ch.get("fetch") or {}).get("adapter"))
    d = fetch_detail(run_ctx, run_ctx["page"], r["url"], log, getattr(mod, "parse_detail", None))
    if not d or not (d.get("description") or d.get("title")):
        r["detailSource"] = "failed"
        return False
    if d.get("title") and (r.get("titleFromSlug") or r.get("titleUncertain") or not r.get("title")):
        r["title"] = filters.clean(d["title"])
    r.pop("titleFromSlug", None)
    r.pop("titleUncertain", None)
    if d.get("company") and (not r.get("company") or r.get("company") in ("Zaměstnavatelé",)):
        r["company"] = filters.clean(d["company"])
    if d.get("location"):
        r["detailLocation"] = d["location"]
    for k in ("description", "datePosted", "validThrough", "employmentType", "detailSource", "workplaceHint"):
        if d.get(k) and not (k == "datePosted" and r.get(k)):     # a board's own date (Jobs.cz data) beats the page's
            r[k] = d[k]
    return True


def load_review():
    """Decisions made in the Review tab: {posting key: {"state": starred|dismissed|promoted, "at": iso}}."""
    return load_json(REVIEW, {})


def save_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)


def cmd_sweep(args, cfg, profile):
    os.makedirs(OUT, exist_ok=True)
    from adapters.generic import canon_url

    started = time.time()
    terms = profile.get("searchTerms", {})
    store = load_json(APPS, {"applications": []})
    pipe_urls, pipe_companies = known_keys(store.get("applications", []))
    review = load_review()
    memory = verify.dismissal_memory(review)                # what you dismissed before, per employer and reason
    model = taste.learn(review, store.get("applications", []))   # what your decisions say you like
    if model:
        log("ranking uses your %d promotions and %d dismissals (taste.py)" % (model["promoted"], model["dismissed"]))
    first_seen = load_json(SEEN, {})
    if "urls" in first_seen:                                # ledger format of the previous version
        first_seen = first_seen["urls"]
    first_seen = {k: v for k, v in first_seen.items() if isinstance(v, str)}

    run_ctx = {"debug_dir": os.path.join(OUT, "debug") if args.debug else None}
    funnel = {}

    def bump(ch, stage):
        funnel.setdefault(ch, Counter())[stage] += 1

    def pipeline_check(r):
        if r["key"] in pipe_urls:
            return "this posting is already in the pipeline"
        earlier = pipe_companies.get(company_key(r.get("company")), []) if r.get("company") else []
        if any(same_role(r.get("title"), role) for role, st in earlier if st != "Target"):
            return "same company and role already in the pipeline"
        if any(st == "Target" for _, st in earlier):
            r["targetCompany"] = True
        return ""

    dropped, survivors = [], []

    def drop(r, stage, why):
        bump(r["channel"], stage)
        dropped.append({**r, "dropStage": stage, "dropReason": why})

    try:
        rows = run_channels(args.channel, args.headful, cfg, terms, run_ctx, args.quick)
        seen_keys = set()
        for r in rows:
            bump(r["channel"], "collected")
            # keyUrl: one key per posting when a board serves it under several addresses
            # (Jobs.cz: /rpd/<id>/, <employer>.jobs.cz/pd/<id>, /nabidka/<uuid>/)
            r["key"] = canon_url(r.get("keyUrl") or r.get("url") or "")
            if r["key"] in seen_keys:
                bump(r["channel"], "duplicate")
                continue
            seen_keys.add(r["key"])
            why = pipeline_check(r)
            if why:
                drop(r, "pipeline", why)
                continue
            stage, why = gate(r)
            if stage:
                drop(r, stage, why)
                continue
            survivors.append(r)

        needing = [r for r in survivors if r.get("needsDetail") and not r.get("description")]
        cap = args.max_details
        if needing:
            log("\nreading %d posting page(s) for the real title, employer, location and ad text%s" % (
                min(len(needing), cap), " (capped at %d; raise with --max-details)" % cap if len(needing) > cap else ""))
        t0 = time.time()
        last_host_hit = {}
        for i, r in enumerate(needing[:cap], 1):
            ch = run_ctx.get("channels", {}).get(r["channel"], {})
            delay = float((ch.get("fetch") or {}).get("delay") or 0.3)
            wait = delay - (time.time() - last_host_hit.get(r["channel"], 0))
            if wait > 0:
                time.sleep(wait)                            # be a polite client
            enrich(r, run_ctx)
            last_host_hit[r["channel"]] = time.time()
            if i % 20 == 0:
                log("    %d/%d  (%.0fs)" % (i, min(len(needing), cap), time.time() - t0))
        for r in needing[cap:]:
            r["detailSource"] = "skipped (cap)"
    finally:
        close(run_ctx)

    today = date.today().isoformat()
    kept, dismissed, by_identity = [], [], {}
    # When the same job is on an employer's own list and on an aggregator, keep the employer's copy.
    kinds = verify.channel_kinds(cfg)
    survivors.sort(key=lambda r: 0 if kinds.get(r["channel"]) == "direct" else 1)
    for r in survivors:
        ch = r["channel"]
        read = r.get("detailSource") not in (None, "failed", "skipped (cap)")
        if read and r.get("detailSource") != "api":
            why = pipeline_check(r)                          # employer is only known now for some boards
            if why:
                drop(r, "pipeline", why + " (from the posting page)")
                continue
            stage, why = gate(r, final=True)
            if stage:
                drop(r, stage, why + " (from the posting page)")
                continue
        else:
            stage, why = gate(r, final=True)
            if stage:
                drop(r, stage, why)
                continue
        ok, why, lang_note = filters.language_check(r.get("title"), r.get("description"), r.get("research"),
                                                    declared=r.get("advertLanguage"))
        if not ok:
            drop(r, "language", why)
            continue
        r["languageNote"] = lang_note
        # The same advert re-posted under a new id, or found on two boards.
        ident = (company_key(r.get("company")), re.sub(r"[^a-z0-9]+", " ", filters.fold_title(r.get("title"))).strip())
        if ident[0] and ident in by_identity:
            by_identity[ident].setdefault("alsoAt", []).append(r["url"])
            bump(ch, "duplicate")
            continue
        by_identity[ident] = r
        r["sourceKind"] = kinds.get(ch, "aggregator")
        rk = filters.rank(r, profile, memory, model)
        r["score"], r["rank"] = rk["total"], rk
        r["firstSeen"] = first_seen.setdefault(r["key"], today)
        r["isNew"] = r["firstSeen"] == today
        state = (review.get(r["key"]) or {}).get("state")
        if state == "dismissed" and not args.include_seen:
            bump(ch, "dismissed")
            dismissed.append(r)
            continue
        if state == "promoted":
            drop(r, "pipeline", "promoted from an earlier sweep")
            continue
        bump(ch, "kept")
        if r["isNew"]:
            bump(ch, "new")
        kept.append(r)

    save_json(SEEN, first_seen)

    # Is each survivor still open, and where is the employer's own copy?
    if kept and not args.no_verify:
        log("\nchecking %d posting(s) are still open (posting page, employer's page, employer's job list)" % len(kept))
        t0 = time.time()
        verify.assess_many(kept, verify.channel_kinds(cfg), memory, log)
        still = []
        for r in kept:
            h = r.get("health") or {}
            if h.get("deadline") and not r.get("deadline"):
                r["deadline"] = h["deadline"]
            if h.get("closed"):
                funnel[r["channel"]]["kept"] -= 1
                if r.get("isNew"):
                    funnel[r["channel"]]["new"] -= 1
                drop(r, "closed", (h.get("evidence") or [{}])[0].get("text", "closed"))
            else:
                still.append(r)
        lv = Counter((r.get("health") or {}).get("level") for r in still)
        log("    %d closed and removed; of the rest: %d high stale risk, %d medium, %d low; %d with a link to the employer's own posting  (%.0fs)" % (
            len(kept) - len(still), lv.get("high", 0), lv.get("medium", 0), lv.get("low", 0),
            sum(1 for r in still if (r.get("health") or {}).get("employerUrl")), time.time() - t0))
        kept[:] = still
    kept.sort(key=lambda r: r["score"], reverse=True)
    for lst in (kept, dismissed, dropped):
        for r in lst:
            for k in ("_assume", "_requireRemote", "needsDetail", "gateText", "keyUrl"):
                r.pop(k, None)
            if r.get("description") and len(r["description"]) > 12000:
                r["description"] = r["description"][:12000] + " [...]"
    for r in dropped:                                       # keep the file small: ads only for near misses
        if r["dropStage"] in ("role", "pipeline"):
            r.pop("description", None)
        elif r["dropStage"] in ("seniority", "location") and r.get("description"):
            r["description"] = r["description"][:1500]
        r.pop("raw", None) if r["dropStage"] == "role" else None

    # A sweep of some channels only must not wipe the rest of the queue:
    # carry over what the last sweep found on the channels not swept now.
    if args.channel:
        prev = load_json(os.path.join(OUT, "latest.json"), {}) or {}
        swept = set(args.channel)
        have = {r["key"] for r in kept}
        for r in prev.get("kept", []):
            if r.get("channel") not in swept and r.get("key") not in have:
                r["isNew"] = r.get("firstSeen") == today
                kept.append(r)
        dropped += [r for r in prev.get("dropped", []) if r.get("channel") not in swept]
        dismissed += [r for r in prev.get("dismissedEarlier", []) if r.get("channel") not in swept]
        for ch, c in (prev.get("funnel") or {}).items():
            if ch not in swept:
                funnel[ch] = Counter(c)
        for ch, t in (prev.get("timing") or {}).items():
            run_ctx.setdefault("timing", {}).setdefault(ch, t)
        kept.sort(key=lambda r: r.get("score", 0), reverse=True)
        uniq, idents = [], set()
        for r in kept:                                      # same advert on a carried-over channel
            ident = (company_key(r.get("company")), re.sub(r"[^a-z0-9]+", " ", filters.fold_title(r.get("title"))).strip())
            if ident[0] and ident in idents:
                continue
            idents.add(ident)
            uniq.append(r)
        kept[:] = uniq

    payload = {
        "sweptAt": now_iso(),
        "seconds": round(time.time() - started),
        "quick": bool(args.quick),
        "filterVersion": filters.FILTER_VERSION,
        "channels": sorted(funnel) if args.channel else [c["id"] for c in all_channels(cfg) if sweepable(c)],
        "partial": bool(args.channel),
        "funnel": {ch: dict(c) for ch, c in funnel.items()},
        "timing": run_ctx.get("timing", {}),
        "kept": kept,
        "dismissedEarlier": dismissed,
        "dropped": dropped,
        "note": ("'kept' is the review queue, ranked by a 0-100 triage score whose parts are in each "
                 "row's 'rank'. 'dropped' records the stage and reason for every posting filtered out. "
                 "Review it in the app (python3 serve.py, Review tab) rather than by editing this file."),
    }
    path = os.path.join(OUT, "candidates-%s.json" % today)
    save_json(path, payload)
    save_json(os.path.join(OUT, "latest.json"), payload)

    hist = load_json(HISTORY, [])
    hist.append({"sweptAt": payload["sweptAt"], "seconds": payload["seconds"], "quick": payload["quick"],
                 "partial": bool(args.channel), "funnel": payload["funnel"],
                 "kept": len(kept), "new": sum(1 for r in kept if r["isNew"]), "dropped": len(dropped)})
    save_json(HISTORY, hist[-60:])
    report(funnel, kept, dismissed, dropped, path)


def report(funnel, kept, dismissed, dropped, path):
    cols = ["collected", "duplicate", "pipeline", "role", "seniority", "field", "location", "language", "closed", "dismissed", "kept", "new"]
    log("\nwhere postings went, per channel:")
    log("  %-15s" % "" + "".join("%10s" % c[:9] for c in cols))
    tot = Counter()
    for ch, c in funnel.items():
        log("  %-15s" % ch[:15] + "".join("%10s" % (c.get(k, 0) or "-") for k in cols))
        tot.update(c)
    log("  %-15s" % "TOTAL" + "".join("%10s" % (tot.get(k, 0) or "-") for k in cols))
    if dropped:
        log("\ncommonest reasons for dropping:")
        tally = Counter("%s: %s" % (d["dropStage"], re.sub(r"\s*\(.*$", "", d["dropReason"]).split(":")[0]) for d in dropped)
        for reason, n in tally.most_common(8):
            log("  %4d  %s" % (n, reason))
    new = sum(1 for r in kept if r.get("isNew"))
    log("\n%d in the review queue (%d new today), %d dismissed earlier, %d dropped -> %s" % (
        len(kept), new, len(dismissed), len(dropped), os.path.relpath(path, ROOT)))
    if kept:
        log("\ntop of the review queue:")
        for r in kept[:20]:
            h = r.get("health") or {}
            tags = [t for t, on in (("NEW", r.get("isNew")), ("TARGET CO.", r.get("targetCompany")),
                                    ("RL", (r.get("focus") or {}).get("rl", 0) >= 2), ("LLM", (r.get("focus") or {}).get("llm") == "heavy"),
                                    ("stale %d%%" % h.get("risk", 0), h.get("level") in ("high", "medium")),
                                    ("employer link", bool(h.get("employerUrl"))),
                                    ("research", r.get("research")), ("SENIOR", filters.is_senior_group(r)),
                                    ("mid ok", r.get("seniorityNote") and not filters.is_senior_group(r)),
                                    ("Czech ad", filters.is_czech_advert(r)),
                                    ("remote?", "confirm" in (r.get("locationNote") or ""))) if on]
            log("  %3d  %-44s %-24s %-13s %s" % (r["score"], (r.get("title") or "")[:44],
                                                (r.get("company") or "")[:24], r.get("channel")[:13], ",".join(tags)))
    log("\nnext: python3 serve.py   and open the Review tab to star, dismiss or promote.")


# ------------------------------------------------------------- promote

def slug(s, n=40):
    return (re.sub(r"[^a-z0-9]+", "-", filters.fold(s)).strip("-")[:n]) or "unknown"


def lead_from_row(r, today=None, now=None):
    """Turn a reviewed candidate into a pipeline entry."""
    today = today or date.today().isoformat()
    now = now or now_iso()
    rk = r.get("rank") or {}
    lines = [
        "Added from the %s sweep (%s). Triage score %s/100." % (r.get("firstSeen") or today, r.get("channelName") or r.get("channel", "?"), r.get("score", "?")),
        "",
        "NO FIT NOTE YET -- the ad has not been judged by a person. Fill in: why it fits, which stated "
        "requirements are not met, the PRODUCTION/CLOUD verdict, and what to ask on a first call.",
        "",
        "WHAT THE SWEEP ESTABLISHED:",
        "- Location: %s" % (r.get("locationNote") or "not checked"),
        "- Language: %s" % (r.get("languageNote") or "not checked"),
    ]
    if rk.get("why"):
        lines.append("- Ranking: " + "; ".join(rk["why"]))
    if r.get("targetCompany"):
        lines.append("- This company is on your speculative TARGET list and is now advertising. Mention the earlier interest.")
    if r.get("seniorityNote"):
        lines.append("- Seniority: %s" % r["seniorityNote"])
    if r.get("research"):
        lines.append("- Research-track role: also record RESEARCH QUESTION, LAB OR TEAM, DEADLINE, PhD TIMING, FUNDING.")
    if r.get("validThrough"):
        lines.append("- Listing expires %s (the board's date, not necessarily the application deadline)." % r["validThrough"][:10])
    if r.get("countriesNotNamed"):
        lines.append("- Board lists a location count, not countries: EU eligibility unconfirmed.")
    h = r.get("health") or {}
    if h:
        lines.append("- Still open? stale risk %s%% (%s), checked %s. %s" % (
            h.get("risk", "?"), h.get("level", "?"), (h.get("checkedAt") or "")[:10],
            "; ".join(e["text"] for e in (h.get("evidence") or [])[:3])))
        if h.get("employerUrl"):
            lines.append("- Employer's own posting: %s (%s). Board copy: %s" % (h["employerUrl"], h.get("employerVia", ""), r.get("url", "")))
        elif h.get("kind") == "aggregator":
            lines.append("- Found via an aggregator and the employer's own posting was NOT found: check it exists before applying.")
    fc = r.get("focus") or {}
    if fc.get("llm") == "heavy":
        lines.append("- LLM-focused role%s." % (", but the advert welcomes general ML researchers" if fc.get("openDoor") else ""))
    if r.get("alsoAt"):
        lines.append("- Also posted at: " + ", ".join(r["alsoAt"][:3]))
    lines.append("- Ad text source: %s" % (r.get("detailSource") or "listing card only"))
    return {
        "id": "%s-%s-%s" % (slug(r.get("company"), 24), slug(r.get("title"), 30), today[:7]),
        "role": r.get("title", ""), "company": r.get("company", ""), "applied": today,
        "area": "Research" if r.get("research") else "", "status": "Lead", "fit": "",
        "starred": bool(r.get("starred")),
        "companyType": "Research" if r.get("research") else "",
        "level": "Senior" if filters.is_senior_group(r) else "Mid" if r.get("seniorityNote") else "Not stated",
        "source": r.get("channelName") or r.get("channel", ""),
        "location": r.get("detailLocation") or r.get("location", ""),
        "link": h.get("employerUrl") or r.get("url", ""), "contact": "", "notes": "\n".join(lines),
        "deadline": r.get("deadline") or h.get("deadline") or "",
        "adText": r.get("description") or r.get("raw", ""), "triage": r.get("score"),
        "created": now, "updated": now,
    }


def promote_rows(rows):
    """Append candidates to data/applications.json. Returns the ids added."""
    store = load_json(APPS, {"applications": []})
    apps = store.setdefault("applications", [])
    have = {a.get("id") for a in apps}
    added = []
    for r in rows:
        lead = lead_from_row(r)
        if lead["id"] in have:
            continue
        apps.append(lead)
        have.add(lead["id"])
        added.append(lead["id"])
    if added:
        apps.sort(key=lambda a: (a.get("applied") or "", a.get("company") or ""), reverse=True)
        store["count"] = len(apps)
        if os.path.exists(APPS):
            os.makedirs(os.path.join(DATA, "backups"), exist_ok=True)
            import shutil
            shutil.copy2(APPS, os.path.join(DATA, "backups", "applications-%s.json" % time.strftime("%Y%m%d-%H%M%S")))
        save_json(APPS, store)
    review = load_review()
    for r in rows:
        if r.get("key"):
            review[r["key"]] = {"state": "promoted", "at": now_iso()}
    save_json(REVIEW, review)
    return added


def cmd_promote(path, starred_only=False):
    payload = load_json(path)
    rows = payload.get("kept", [])
    review = load_review()
    if starred_only:
        rows = [r for r in rows if (review.get(r.get("key")) or {}).get("state") == "starred"]
    if not rows:
        sys.exit("nothing to promote in %s%s" % (path, " (no starred rows)" if starred_only else ""))
    added = promote_rows(rows)
    log("promoted %d lead(s) into data/applications.json" % len(added))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--list", action="store_true", help="list channels, how each is read, and the search terms")
    ap.add_argument("--all", action="store_true", help="sweep every channel that has an adapter")
    ap.add_argument("--channel", action="append", default=[], help="sweep one channel by id (repeatable)")
    ap.add_argument("--quick", action="store_true", help="core search terms only, first page only")
    ap.add_argument("--headful", action="store_true", help="show the browser window")
    ap.add_argument("--debug", action="store_true", help="dump HTML + screenshot of any page that yields nothing")
    ap.add_argument("--max-details", type=int, default=400, metavar="N",
                    help="read at most N posting pages per sweep (default 400)")
    ap.add_argument("--include-seen", action="store_true", help="also queue postings you dismissed earlier")
    ap.add_argument("--no-verify", action="store_true", help="skip the still-open check (faster; no stale risk, no employer links)")
    ap.add_argument("--promote", metavar="FILE", help="write a candidate file's queue into the pipeline")
    ap.add_argument("--starred", action="store_true", help="with --promote: only the rows starred in the Review tab")
    args = ap.parse_args()

    cfg = load_json(CHANNELS)
    profile = load_json(PROFILE, {})
    filters.configure(profile)
    if PROFILE.endswith("profile.example.json"):
        log("using data/profile.example.json -- copy it to data/profile.json and edit it for your own search")
    if args.list:
        return cmd_list(cfg, profile)
    if args.promote:
        return cmd_promote(args.promote, args.starred)
    if args.all or args.channel:
        return cmd_sweep(args, cfg, profile)
    ap.print_help()


if __name__ == "__main__":
    main()
