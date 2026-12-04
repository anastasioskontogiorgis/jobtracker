#!/usr/bin/env python3
"""
Local server for the job tracker.

Serves index.html and acts as the storage backend the page talks to, keeping
every entry in data/applications.json as plain, readable JSON. Standard
library only -- no pip install needed.

    python3 serve.py                 # http://127.0.0.1:8765
    python3 serve.py --port 9000
    python3 serve.py --no-browser

API (the page uses these; so can you, with curl):
    GET    /api/review                -> the latest sweep: queue, dropped rows, funnel, history
    POST   /api/review/<action>       -> star | unstar | dismiss | restore | rescue | promote
                                         body: {"keys": [...], "reason": "stale"}   (reason only for dismiss)
    POST   /api/verify                -> re-check that postings are still open   body: {"keys": [...]} or {}
    GET    /api/verify/status         -> progress of that check
    POST   /api/sweep/run             -> start a sweep in the background   body: {"quick": true}
    GET    /api/sweep/status          -> is one running, and the tail of its log
    GET    /api/applications          -> {"applications": [...]}
    PUT    /api/applications/<id>     -> replace one entry
    PATCH  /api/applications/<id>     -> shallow-merge fields into one entry
    DELETE /api/applications/<id>     -> remove one entry

Writes are atomic (temp file + rename) and serialised behind a lock, and every
write first copies the previous file into data/backups/, so a bad edit from a
script is always recoverable.
"""

import argparse
import http.server
import json
import os
import shutil
import socketserver
import threading
import time
import urllib.parse
import webbrowser
from datetime import datetime, timezone

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, "data", "applications.json")
BACKUPS = os.path.join(ROOT, "data", "backups")
LOCK = threading.Lock()
MAX_BYTES = 32 * 1024 * 1024  # refuse absurd request bodies

# Field set the page knows about. Unknown keys are preserved on write rather
# than dropped, so adding a field in a script does not lose it.
KNOWN_FIELDS = [
    "role", "company", "applied", "area", "status", "fit", "companyType",
    "level", "source", "location", "link", "contact", "notes", "adText",
    "created", "updated",
]


def now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def load():
    if not os.path.exists(DATA):
        return {"applications": []}
    with open(DATA, encoding="utf-8") as f:
        store = json.load(f)
    if isinstance(store, list):               # tolerate a bare array
        store = {"applications": store}
    store.setdefault("applications", [])
    return store


def save(store):
    os.makedirs(BACKUPS, exist_ok=True)
    if os.path.exists(DATA):
        stamp = time.strftime("%Y%m%d-%H%M%S")
        shutil.copy2(DATA, os.path.join(BACKUPS, "applications-%s.json" % stamp))
        # keep the 30 most recent backups
        keep = sorted(os.listdir(BACKUPS))[:-30]
        for old in keep:
            try:
                os.remove(os.path.join(BACKUPS, old))
            except OSError:
                pass
    store["count"] = len(store["applications"])
    store["savedAt"] = now_iso()
    tmp = DATA + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(store, f, indent=1, ensure_ascii=False)
        f.write("\n")
    os.replace(tmp, DATA)


# ------------------------------------------------------------------ review
#
# The Review tab works on out/latest.json (written by sweep.py) plus
# out/review.json, which holds the decisions: starred, dismissed, promoted,
# rescued. Decisions are keyed by posting URL, so they survive later sweeps.

OUT = os.path.join(ROOT, "out")
LATEST = os.path.join(OUT, "latest.json")
REVIEW = os.path.join(OUT, "review.json")
HISTORY = os.path.join(OUT, "history.json")
SWEEP_LOG = os.path.join(OUT, "sweep.log")
SWEEP = {"proc": None, "started": None, "args": []}


def _read(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _profile():
    """data/profile.json, or the example profile until one has been written."""
    p = os.path.join(ROOT, "data", "profile.json")
    return _read(p if os.path.exists(p) else os.path.join(ROOT, "data", "profile.example.json"), {})


def _write_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)


REASONS = [
    # id, label, key -- the order is the order of the number keys in the Review tab
    ("stale", "Stale or expired"), ("ghost", "Ghost / evergreen posting"), ("low-fit", "Low fit (skills)"),
    ("low-interest", "Not interested in the role"), ("llm", "LLM-focused"), ("wrong-field", "Wrong field"),
    ("level", "Too senior or too junior"), ("location", "Location or eligibility"), ("language", "Language"),
    ("ai-interview", "AI interview / gig platform"), ("crowded", "Too many applicants"), ("duplicate", "Duplicate"),
]
SNAP = ("title", "company", "channel", "channelName", "score")
VERIFY = {"thread": None, "started": None, "total": 0, "done": 0, "error": ""}


def _all_rows():
    """Every row of the latest sweep by key (queue first)."""
    latest = _read(LATEST, {}) or {}
    rows = {}
    for r in latest.get("dropped", []) + latest.get("dismissedEarlier", []) + latest.get("kept", []):
        if r.get("key"):
            rows[r["key"]] = r
    return latest, rows


def _snapshot(row):
    s = {k: row.get(k) for k in SNAP if row.get(k) not in (None, "")}
    h = row.get("health") or {}
    if h:
        s["risk"] = h.get("risk")
    f = row.get("focus") or {}
    if f:
        s["llm"] = f.get("llm")
        s["rl"] = f.get("rl")
    return s


def backfill_review(review):
    """Decisions made before reasons existed carry no title or channel. Recover them from the candidate files once."""
    missing = [k for k, v in review.items() if not v.get("title")]
    if not missing:
        return False
    rows = {}
    try:
        names = sorted(n for n in os.listdir(OUT) if n.startswith("candidates-") and n.endswith(".json"))
    except OSError:
        names = []
    for n in names + ["latest.json"]:
        d = _read(os.path.join(OUT, n), {}) or {}
        for r in d.get("kept", []) + d.get("dismissedEarlier", []) + d.get("dropped", []):
            if r.get("key") in review:
                rows[r["key"]] = r
    changed = False
    for k in missing:
        if k in rows:
            review[k].update(_snapshot(rows[k]))
            changed = True
        else:
            review[k].setdefault("title", "")
    return changed


def review_stats(review, latest):
    """Numbers for the Sweeps tab: what you did with what each channel gave you, and why you dismissed."""
    by_reason, by_channel, risk_by = {}, {}, {"stale": [], "promoted": [], "other": []}
    for v in review.values():
        ch = v.get("channel") or "?"
        c = by_channel.setdefault(ch, {"name": v.get("channelName") or ch, "promoted": 0, "dismissed": 0, "reasons": {}})
        if v.get("state") == "promoted":
            c["promoted"] += 1
            if v.get("risk") is not None:
                risk_by["promoted"].append(v["risk"])
        elif v.get("state") == "dismissed":
            c["dismissed"] += 1
            r = v.get("reason") or "none"
            by_reason[r] = by_reason.get(r, 0) + 1
            c["reasons"][r] = c["reasons"].get(r, 0) + 1
            if v.get("risk") is not None:
                risk_by["stale" if r in ("stale", "ghost") else "other"].append(v["risk"])
    for ch, c in (latest.get("funnel") or {}).items():
        e = by_channel.setdefault(ch, {"name": ch, "promoted": 0, "dismissed": 0, "reasons": {}})
        e["collected"], e["kept"] = c.get("collected", 0), c.get("kept", 0)
        e["seconds"] = (latest.get("timing") or {}).get(ch)
    for r in latest.get("kept", []):
        e = by_channel.get(r.get("channel"))
        if e is not None:
            e["name"] = r.get("channelName") or e["name"]
    avg = lambda xs: round(sum(xs) / len(xs)) if xs else None          # noqa: E731
    return {"byReason": by_reason, "byChannel": by_channel,
            "risk": {k: {"n": len(v), "avg": avg(v)} for k, v in risk_by.items()}}


def review_payload():
    latest = _read(LATEST, None)
    review = _read(REVIEW, {})
    history = _read(HISTORY, [])
    if backfill_review(review):
        _write_json(REVIEW, review)
    reasons = [{"id": i, "label": l} for i, l in REASONS]
    if not latest:
        return {"sweep": None, "queue": [], "dropped": [], "history": history, "reasons": reasons,
                "stats": review_stats(review, {}), "counts": {}}
    state = lambda r: (review.get(r.get("key")) or {}).get("state")          # noqa: E731
    queue = []
    for r in latest.get("kept", []):
        st = state(r)
        if st in ("dismissed", "promoted"):
            continue
        queue.append({**r, "starred": st == "starred"})
    rescued = [r for r in latest.get("dropped", []) if state(r) in ("rescued", "starred")]
    if rescued:
        try:
            import filters
            import verify
            profile = _profile()
            filters.configure(profile)
            mem = verify.dismissal_memory(review)
            for r in rescued:
                rk = filters.rank(r, profile, mem)
                queue.append({**r, "score": rk["total"], "rank": rk, "rescued": True, "starred": state(r) == "starred"})
        except Exception:                                   # noqa: BLE001
            pass
    dropped = [{k: r.get(k) for k in ("key", "title", "company", "channel", "channelName", "url", "location",
                                      "dropStage", "dropReason", "detailLocation")}
               for r in latest.get("dropped", []) if state(r) not in ("rescued", "starred", "promoted")]
    counts = {"dismissed": sum(1 for v in review.values() if v.get("state") == "dismissed"),
              "promoted": sum(1 for v in review.values() if v.get("state") == "promoted"),
              "starred": sum(1 for r in queue if r.get("starred"))}
    meta = {k: latest.get(k) for k in ("sweptAt", "seconds", "quick", "funnel", "timing", "channels", "filterVersion", "partial")}
    recent = sorted(((k, v) for k, v in review.items() if v.get("state") == "dismissed"), key=lambda kv: kv[1].get("at", ""), reverse=True)[:60]
    return {"sweep": meta, "queue": queue, "dropped": dropped, "history": history, "counts": counts, "reasons": reasons,
            "stats": review_stats(review, latest),
            "recentDismissed": [{"key": k, **{f: v.get(f) for f in ("title", "company", "channelName", "reason", "at", "score")}} for k, v in recent]}


def review_action(action, keys, reason=""):
    """Apply one action to one or many postings. Returns (result, error)."""
    review = _read(REVIEW, {})
    latest, rows = _all_rows()
    stamp = now_iso()
    keys = [k for k in keys if k]
    if action == "promote":
        import filters
        import sweep
        import verify
        profile = _profile()
        filters.configure(profile)
        mem = verify.dismissal_memory(review)
        todo = []
        for key in keys:
            row = rows.get(key)
            if not row:
                continue
            row = {**row, "starred": (review.get(key) or {}).get("state") == "starred"}
            if "rank" not in row:
                rk = filters.rank(row, profile, mem)
                row["score"], row["rank"] = rk["total"], rk
            todo.append(row)
        if not todo:
            return None, "none of those postings are in the latest sweep"
        with LOCK:
            added = sweep.promote_rows(todo)                    # also records state=promoted
        review = _read(REVIEW, {})
        for row in todo:
            review.setdefault(row["key"], {"state": "promoted", "at": stamp}).update(_snapshot(row))
        _write_json(REVIEW, review)
        return {"ok": True, "added": added, "already": len(todo) - len(added)}, None
    if action not in ("star", "unstar", "dismiss", "restore", "rescue"):
        return None, "unknown action %r" % action
    valid = {i for i, _ in REASONS}
    for key in keys:
        row = rows.get(key, {})
        if action in ("star", "dismiss", "rescue"):
            entry = {"state": {"star": "starred", "dismiss": "dismissed", "rescue": "rescued"}[action], "at": stamp}
            entry.update(_snapshot(row))
            if action == "dismiss" and reason in valid:
                entry["reason"] = reason
            review[key] = entry
        elif action == "unstar" and any(r.get("key") == key for r in latest.get("dropped", [])):
            review[key] = {"state": "rescued", "at": stamp, **_snapshot(row)}     # still rescued, just not starred
        else:
            review.pop(key, None)
    _write_json(REVIEW, review)
    return {"ok": True, "n": len(keys)}, None


def verify_start(keys):
    """Re-check postings in the background (posting page, employer page, employer's job list)."""
    t = VERIFY["thread"]
    if t is not None and t.is_alive():
        return False
    import verify
    latest = _read(LATEST, {}) or {}
    review = _read(REVIEW, {})
    gone = {k for k, v in review.items() if v.get("state") in ("dismissed", "promoted")}
    todo = [r for r in latest.get("kept", []) if r.get("key") not in gone and (not keys or r.get("key") in keys)]
    cfg = _read(os.path.join(ROOT, "data", "channels.json"), {})
    VERIFY.update(started=now_iso(), total=len(todo), done=0, error="")

    def work():
        try:
            def tick(_msg):
                pass
            # one at a time through assess_many's pool, counting as they finish
            orig = verify.assess

            def counted(*a, **kw):
                try:
                    return orig(*a, **kw)
                finally:
                    VERIFY["done"] += 1
            verify.assess = counted
            try:
                verify.assess_many(todo, verify.channel_kinds(cfg), verify.dismissal_memory(review), tick)
            finally:
                verify.assess = orig
            # merge into the file as it is NOW (a sweep may have rewritten it meanwhile)
            with LOCK:
                cur = _read(LATEST, {}) or {}
                fresh = {r["key"]: r.get("health") for r in todo if r.get("health")}
                for r in cur.get("kept", []):
                    if r.get("key") in fresh:
                        r["health"] = fresh[r["key"]]
                        if fresh[r["key"]].get("deadline") and not r.get("deadline"):
                            r["deadline"] = fresh[r["key"]]["deadline"]
                _write_json(LATEST, cur)
        except Exception as e:                              # noqa: BLE001
            VERIFY["error"] = str(e)[:200]

    VERIFY["thread"] = threading.Thread(target=work, daemon=True)
    VERIFY["thread"].start()
    return True


def verify_status():
    t = VERIFY["thread"]
    return {"running": t is not None and t.is_alive(), "started": VERIFY["started"], "total": VERIFY["total"],
            "done": min(VERIFY["done"], VERIFY["total"]), "error": VERIFY["error"]}


def sweep_start(quick, channels):
    p = SWEEP["proc"]
    if p is not None and p.poll() is None:
        return False
    import subprocess
    import sys as _sys
    args = [_sys.executable, "-u", os.path.join(ROOT, "sweep.py")]
    args += sum((["--channel", c] for c in channels), []) if channels else ["--all"]
    if quick:
        args.append("--quick")
    os.makedirs(OUT, exist_ok=True)
    logf = open(SWEEP_LOG, "w", encoding="utf-8")
    SWEEP.update({"proc": subprocess.Popen(args, cwd=ROOT, stdout=logf, stderr=subprocess.STDOUT),
                  "started": now_iso(), "args": args[2:]})
    return True


def sweep_status():
    p = SWEEP["proc"]
    running = p is not None and p.poll() is None
    tail = ""
    try:
        with open(SWEEP_LOG, encoding="utf-8", errors="replace") as f:
            tail = "".join(f.readlines()[-40:])
    except OSError:
        pass
    return {"running": running, "started": SWEEP["started"], "args": SWEEP["args"],
            "exitCode": None if (p is None or running) else p.returncode, "log": tail}


def find(store, doc_id):
    for i, rec in enumerate(store["applications"]):
        if rec.get("id") == doc_id:
            return i
    return -1


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *a, **kw):
        super().__init__(*a, directory=ROOT, **kw)

    # quieter log: one line per request, no HTML noise
    def log_message(self, fmt, *args):
        print("  %s  %s" % (time.strftime("%H:%M:%S"), fmt % args))

    def _json(self, code, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("content-type", "application/json; charset=utf-8")
        self.send_header("content-length", str(len(body)))
        self.send_header("cache-control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _err(self, code, msg):
        self._json(code, {"error": msg})

    def _doc_id(self):
        path = urllib.parse.urlparse(self.path).path
        rest = path[len("/api/applications"):].strip("/")
        return urllib.parse.unquote(rest) if rest else None

    def _body(self):
        length = int(self.headers.get("content-length") or 0)
        if length <= 0:
            return {}
        if length > MAX_BYTES:
            raise ValueError("request body too large")
        raw = self.rfile.read(length)
        obj = json.loads(raw.decode("utf-8"))
        if not isinstance(obj, dict):
            raise ValueError("expected a JSON object")
        return obj

    def do_GET(self):
        path = urllib.parse.urlparse(self.path).path
        if path.rstrip("/") == "/api/applications":
            with LOCK:
                store = load()
            return self._json(200, {"applications": store["applications"],
                                    "count": len(store["applications"])})
        if path == "/api/review":
            return self._json(200, review_payload())
        if path == "/api/sweep/status":
            return self._json(200, sweep_status())
        if path == "/api/verify/status":
            return self._json(200, verify_status())
        if path == "/":
            self.path = "/index.html"
        return super().do_GET()

    def _write(self, mode):
        doc_id = self._doc_id()
        if not doc_id:
            return self._err(400, "no document id in the path")
        try:
            body = self._body() if mode != "delete" else {}
        except ValueError as e:
            return self._err(400, str(e))
        except json.JSONDecodeError as e:
            return self._err(400, "body is not valid JSON: %s" % e)

        with LOCK:
            store = load()
            i = find(store, doc_id)
            if mode == "delete":
                if i < 0:
                    return self._err(404, "no entry with id %r" % doc_id)
                store["applications"].pop(i)
                save(store)
                self.send_response(204)
                self.end_headers()
                return None
            body.pop("id", None)
            body["updated"] = body.get("updated") or now_iso()
            if i < 0:
                rec = {"id": doc_id, "created": body.get("created") or body["updated"]}
                rec.update(body)
                store["applications"].append(rec)
            elif mode == "set":
                rec = {"id": doc_id, "created": store["applications"][i].get("created") or body["updated"]}
                rec.update(body)
                store["applications"][i] = rec
            else:  # patch / merge
                rec = store["applications"][i]
                rec.update(body)
                rec["id"] = doc_id
            store["applications"].sort(key=lambda r: (r.get("applied") or "", r.get("company") or ""),
                                       reverse=True)
            save(store)
        return self._json(200, {"ok": True, "id": doc_id})

    def do_POST(self):
        path = urllib.parse.urlparse(self.path).path.rstrip("/")
        try:
            body = self._body()
        except (ValueError, json.JSONDecodeError) as e:
            return self._err(400, str(e))
        if path == "/api/sweep/run":
            ok = sweep_start(bool(body.get("quick")), [c for c in (body.get("channels") or []) if isinstance(c, str)])
            return self._json(200 if ok else 409, {"ok": ok, **sweep_status()})
        if path == "/api/verify":
            ok = verify_start(set(k for k in (body.get("keys") or []) if isinstance(k, str)))
            return self._json(200 if ok else 409, {"ok": ok, **verify_status()})
        if path.startswith("/api/review/"):
            keys = body.get("keys") or ([body.get("key")] if body.get("key") else [])
            if not keys:
                return self._err(400, "body needs 'key' or 'keys'")
            out, err = review_action(path.rsplit("/", 1)[-1], keys, str(body.get("reason") or ""))
            if err:
                return self._err(404, err)
            return self._json(200, out)
        return self._err(404, "not found")

    def do_PUT(self):
        if not urllib.parse.urlparse(self.path).path.startswith("/api/applications"):
            return self._err(404, "not found")
        return self._write("set")

    def do_PATCH(self):
        if not urllib.parse.urlparse(self.path).path.startswith("/api/applications"):
            return self._err(404, "not found")
        return self._write("patch")

    def do_DELETE(self):
        if not urllib.parse.urlparse(self.path).path.startswith("/api/applications"):
            return self._err(404, "not found")
        return self._write("delete")


class Server(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


def main():
    ap = argparse.ArgumentParser(description="Serve the job tracker locally.")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--no-browser", action="store_true")
    args = ap.parse_args()

    store = load()
    n = len(store["applications"])
    url = "http://%s:%d/" % (args.host, args.port)
    print("Job tracker")
    print("  data   %s  (%d entries)" % (os.path.relpath(DATA, ROOT), n))
    print("  url    %s" % url)
    print("  stop   Ctrl-C")
    print()
    if not args.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    with Server((args.host, args.port), Handler) as httpd:
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nstopped")


if __name__ == "__main__":
    main()
