"""
What the user's own decisions say about a new posting.

Every promote and every dismiss in the Review tab is a labelled example. This
turns them into a small, readable model: for each word in a title, each
employer and each channel, how much more often it appears in what was promoted
than in what was dismissed (smoothed log-odds, naive-Bayes style). A new
posting's words are summed into a nudge of at most +-5 points on the ranking,
and the words that drove it are shown, so it can always be checked.

Deliberately modest: it needs 8 promotions and 8 preference dismissals before
it says anything, dismissals for "stale", "ghost" or "duplicate" are not
counted (they say nothing about taste), and it never removes a posting. Generic words ("researcher", "postdoc",
"senior") are ignored: in testing they marked every postdoc down after
postdocs in an unrelated field had been dismissed. And it never counts
against a posting in the stated focus (filters.rank sees to that).
"""

import math
import re

import filters

MIN_EACH = 8
MAX_POINTS = 5
NOT_TASTE = {"stale", "ghost", "duplicate", "location", "language"}
_STOP = set("""and the for with of in to a an at on or by m f d w h remote contract europe emea eu prague praha czech
czechia full time part hybrid based fully anywhere job role position new team global home office senior junior medior
mid lead years ref no ph phd postdoc postdoctoral researcher research scientist engineer machine learning ml ai data
science deep reinforcement optimization optimisation statistics applied artificial intelligence""".split())
_TOK = re.compile(r"[a-z][a-z+#&]{1,}")


def tokens(row):
    t = filters.fold_title(row.get("title") or "")
    words = [w for w in _TOK.findall(t) if w not in _STOP]
    feats = set(words)
    feats.update(a + " " + b for a, b in zip(words, words[1:]))
    c = filters.fold(row.get("company") or "").strip()
    if c:
        feats.add("@" + c)
    if row.get("channel"):
        feats.add("#" + row["channel"])
    return feats


def learn(review, applications=None):
    """review: out/review.json. Returns a model dict, or None when there is too little to go on."""
    pos, neg = [], []
    for key, d in (review or {}).items():
        if not isinstance(d, dict) or not d.get("title"):
            continue
        if d.get("state") == "promoted":
            pos.append(tokens(d))
        elif d.get("state") == "dismissed" and (d.get("reason") or "") not in NOT_TASTE:
            neg.append(tokens(d))
    # Pipeline entries added by hand are deliberately not used: they may predate the
    # current focus and would teach the model to like what the search has moved away from.
    if len(pos) < MIN_EACH or len(neg) < MIN_EACH:
        return None
    vocab = set().union(*pos, *neg)
    w = {}
    for f in vocab:
        p = sum(1 for x in pos if f in x)
        n = sum(1 for x in neg if f in x)
        if p + n < 3:
            continue                                   # seen once or twice: not evidence
        w[f] = round(math.log((p + 0.5) / (len(pos) + 1)) - math.log((n + 0.5) / (len(neg) + 1)), 3)
    return {"weights": w, "promoted": len(pos), "dismissed": len(neg)}


def points(model, row):
    """(points in [-5, 5], {"up": [...], "down": [...]})"""
    if not model:
        return 0, {"up": [], "down": []}
    w = model["weights"]
    hits = [(f, w[f]) for f in tokens(row) if f in w and abs(w[f]) >= 0.4]
    raw = sum(v for _, v in hits)
    pts = int(round(max(-MAX_POINTS, min(MAX_POINTS, raw * 2))))
    nice = lambda f: f[1:] if f[0] in "@#" else f      # noqa: E731
    up = [nice(f) for f, v in sorted(hits, key=lambda x: -x[1]) if v > 0][:4]
    down = [nice(f) for f, v in sorted(hits, key=lambda x: x[1]) if v < 0][:4]
    return pts, {"up": up, "down": down}
