#!/usr/bin/env python3
"""
Re-judge a saved sweep with the current rules, without scraping again.

    python3 replay.py                                  # out/latest.json: what would change, and why
    python3 replay.py out/candidates-2026-11-30.json   # any saved sweep
    python3 replay.py --apply                          # also make the result the Review tab's queue

Every posting the sweep collected is in its file -- the queue, the ones you
dismissed, and the ones the rules dropped, with the stage and reason -- so a
change to filters.py can be checked against real postings before the next
sweep. --apply writes the re-judged queue to out/latest.json and keeps the
previous file as out/latest-before-replay-<time>.json.

What a replay cannot do:
  * read an advert the sweep never opened. Postings dropped on their title
    before their page was read have no advert text in the file; if they now
    pass, they are judged on the title alone and marked "title only" -- the
    next sweep reads them properly.
  * see postings the old rules never collected (new search results, new
    boards, Jobs.cz results the old adapter could not parse).
  * re-check whether a posting is still open. Rows that were checked keep
    their result; new rows show "not checked" until Re-check or a sweep.
"""

import argparse
import os
import re
import sys
import time
from collections import Counter, defaultdict

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

import filters  # noqa: E402
import sweep    # noqa: E402
import taste    # noqa: E402
import verify   # noqa: E402

# fields the judging writes; cleared so that nothing from the old rules survives
DERIVED = ("tier", "tierNote", "seniorityNote", "locationNote", "languageNote", "fieldNote", "research", "focus", "gig",
           "scoreHits", "gapHits", "tasteWords", "facts", "suggest", "score", "rank", "ageDays", "sourceKind", "replayed",
           "dropStage", "dropReason", "alsoAt")
KEEP_DROPPED = ("pipeline", "closed")          # a replay does not revisit these


def judge(r, cfg_channels, kinds, profile, memory, model):
    """Returns ("kept", None) or (stage, reason). Mutates r like a sweep does."""
    ch = cfg_channels.get(r.get("channel"), {})
    filt = ch.get("filters") or {}
    r["_assume"], r["_requireRemote"] = filt.get("assume"), bool(filt.get("requireRemote"))
    has_text = bool(r.get("description"))
    stage, why = sweep.gate(r, final=True)
    if stage:
        return stage, why
    ok, why, note = filters.language_check(r.get("title"), r.get("description"), r.get("research"),
                                           declared=r.get("advertLanguage"))
    if not ok:
        return "language", why
    r["languageNote"] = note
    if not has_text and r.get("detailSource") not in ("api", "ats"):
        r["replayed"] = "title only -- the advert has not been read yet; the next sweep reads it"
    r["sourceKind"] = kinds.get(r.get("channel"), "aggregator")
    rk = filters.rank(r, profile, memory, model)
    r["score"], r["rank"] = rk["total"], rk
    return "kept", None


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("file", nargs="?", default=os.path.join(ROOT, "out", "latest.json"))
    ap.add_argument("--apply", action="store_true", help="write the re-judged queue to out/latest.json")
    ap.add_argument("--top", type=int, default=50, help="how much of the top of the queue to compare (default 50)")
    ap.add_argument("--list", type=int, default=40, help="how many changed postings to list per direction (default 40)")
    args = ap.parse_args()

    payload = sweep.load_json(args.file)
    cfg = sweep.load_json(sweep.CHANNELS)
    profile = sweep.load_json(sweep.PROFILE, {})
    filters.configure(profile)
    review = sweep.load_review()
    store = sweep.load_json(sweep.APPS, {"applications": []})
    memory = verify.dismissal_memory(review)
    model = taste.learn(review, store.get("applications", []))
    kinds = verify.channel_kinds(cfg)
    cfg_channels = {c["id"]: c for c in sweep.all_channels(cfg)}

    before = {}
    rows = []
    for lst, label in (("kept", "kept"), ("dismissedEarlier", "kept"), ("dropped", None)):
        for r in payload.get(lst) or []:
            before[r["key"]] = (label or r.get("dropStage"), r.get("dropReason") or "", r.get("score"))
            rows.append(dict(r))
    old_rank = {k: i for i, k in enumerate(r["key"] for r in sorted(payload.get("kept") or [], key=lambda x: -(x.get("score") or 0)))}

    kept, dropped, dismissed = [], [], []
    by_identity = {}
    rows.sort(key=lambda r: 0 if kinds.get(r.get("channel")) == "direct" else 1)
    for r in rows:
        prev_stage = before[r["key"]][0]
        if prev_stage in KEEP_DROPPED:
            dropped.append(r)
            continue
        health = r.get("health")
        for k in DERIVED:
            r.pop(k, None)
        stage, why = judge(r, cfg_channels, kinds, profile, memory, model)
        r.pop("_assume", None)
        r.pop("_requireRemote", None)
        if stage != "kept":
            r["dropStage"], r["dropReason"] = stage, why
            dropped.append(r)
            continue
        if health:
            r["health"] = health
        ident = (sweep.company_key(r.get("company")), re.sub(r"[^a-z0-9]+", " ", filters.fold_title(r.get("title"))).strip())
        if ident[0] and ident in by_identity:
            by_identity[ident].setdefault("alsoAt", []).append(r.get("url"))
            continue
        by_identity[ident] = r
        state = (review.get(r["key"]) or {}).get("state")
        if state == "dismissed":
            dismissed.append(r)
        elif state == "promoted":
            r["dropStage"], r["dropReason"] = "pipeline", "promoted from an earlier sweep"
            dropped.append(r)
        else:
            kept.append(r)
    kept.sort(key=lambda r: -(r.get("score") or 0))

    # ------------------------------------------------------------ report
    after = {r["key"]: "kept" for r in kept}
    after.update({r["key"]: "dismissed" for r in dismissed})
    after.update({r["key"]: r["dropStage"] for r in dropped})
    queue_before = {k for k, v in before.items() if v[0] == "kept" and (review.get(k) or {}).get("state") not in ("dismissed", "promoted")}
    queue_after = {r["key"] for r in kept}
    newly = [r for r in kept if r["key"] not in queue_before]
    gone = [r for r in dropped if r["key"] in queue_before]

    print("Replaying %s (swept %s) with filter version %d\n" % (os.path.relpath(args.file, ROOT), payload.get("sweptAt", "?"), filters.FILTER_VERSION))
    print("review queue: %d before -> %d now  (%d newly in, %d newly out)" % (len(queue_before), len(queue_after), len(newly), len(gone)))
    print("  Senior group: %d   Czech adverts kept for their signals: %d   judged on the title only: %d\n" % (
        sum(filters.is_senior_group(r) for r in kept), sum(filters.is_czech_advert(r) for r in kept), sum(bool(r.get("replayed")) for r in kept)))

    chans = sorted({r.get("channel") for r in rows}, key=lambda c: c or "")
    qb = Counter(next((r.get("channel") for r in rows if r["key"] == k), "?") for k in queue_before)
    qa = Counter(r.get("channel") for r in kept)
    top_b = Counter()
    for r in sorted((r for r in rows if r["key"] in queue_before), key=lambda r: old_rank.get(r["key"], 9999))[:args.top]:
        top_b[r.get("channel")] += 1
    top_a = Counter(r.get("channel") for r in kept[:args.top])
    print("%-15s %8s %8s   %8s %8s" % ("per channel", "queue", "now", "top %d" % args.top, "now"))
    for c in sorted(chans, key=lambda c: -(qa.get(c, 0) + qb.get(c, 0))):
        if qb.get(c) or qa.get(c):
            print("  %-13s %8d %8d   %8d %8d" % (c, qb.get(c, 0), qa.get(c, 0), top_b.get(c, 0), top_a.get(c, 0)))

    def line(r, extra):
        return "  %3s  %-46s %-22s %-12s %s" % (r.get("score", ""), (r.get("title") or "")[:46], (r.get("company") or "")[:22],
                                               (r.get("channel") or "")[:12], extra)

    if newly:
        print("\nnewly in the queue (was -> why it is in now):")
        why_in = defaultdict(list)
        for r in newly:
            why_in[before[r["key"]][0]].append(r)
        for st, lst in sorted(why_in.items(), key=lambda kv: -len(kv[1])):
            print(" was dropped at '%s': %d" % (st, len(lst)))
            for r in lst[:args.list]:
                tags = [t for t, on in (("senior", filters.is_senior_group(r)), ("Czech advert", filters.is_czech_advert(r)),
                                        ("title only", r.get("replayed"))) if on]
                print(line(r, ", ".join(tags) or (r.get("languageNote") or "")[:50]))
    if gone:
        print("\nnewly out of the queue (stage: reason):")
        for r in gone[:args.list]:
            print(line(r, "%s: %s" % (r["dropStage"], r["dropReason"][:70])))
    print("\ntop %d now:" % min(args.top, len(kept)))
    for r in kept[:args.top]:
        tags = [t for t, on in (("NEW IN", r["key"] not in queue_before), ("senior", filters.is_senior_group(r)),
                                ("Czech ad", filters.is_czech_advert(r)), ("title only", r.get("replayed"))) if on]
        print(line(r, ",".join(tags)))
    reasons = Counter("%s: %s" % (r["dropStage"], re.sub(r"\s*\(.*$", "", r.get("dropReason") or "").split(":")[0]) for r in dropped)
    print("\ncommonest reasons for dropping now:")
    for reason, n in reasons.most_common(10):
        print("  %4d  %s" % (n, reason))

    if args.apply:
        out = os.path.join(sweep.OUT, "latest.json")
        if os.path.exists(out):
            import shutil
            shutil.copy2(out, os.path.join(sweep.OUT, "latest-before-replay-%s.json" % time.strftime("%Y%m%d-%H%M%S")))
        funnel = defaultdict(Counter)
        for r in kept:
            funnel[r["channel"]]["kept"] += 1
        for r in dismissed:
            funnel[r["channel"]]["dismissed"] += 1
        for r in dropped:
            funnel[r["channel"]][r["dropStage"]] += 1
        for ch, c in (payload.get("funnel") or {}).items():
            for k in ("collected", "duplicate"):
                if c.get(k):
                    funnel[ch][k] = c[k]
        for r in dropped:
            if r.get("dropStage") == "role":
                r.pop("description", None)
        new_payload = dict(payload)
        new_payload.update({"kept": kept, "dismissedEarlier": dismissed, "dropped": dropped,
                            "funnel": {ch: dict(c) for ch, c in funnel.items()}, "filterVersion": filters.FILTER_VERSION,
                            "replayedAt": sweep.now_iso(), "replayedFrom": os.path.relpath(args.file, ROOT)})
        sweep.save_json(out, new_payload)
        print("\nwrote the re-judged queue to %s (previous copy kept alongside). Open the Review tab to see it." % os.path.relpath(out, ROOT))
    else:
        print("\nnothing written. Run with --apply to make this the Review tab's queue.")


if __name__ == "__main__":
    main()
