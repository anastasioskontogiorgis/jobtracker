#!/usr/bin/env python3
"""
Is this posting still open, and where is the employer's own copy of it?

    python3 verify.py                 # re-check everything in the review queue
    python3 verify.py --key <url>     # re-check one posting

For each posting this gathers evidence from four places and turns it into a
"stale risk" between 0 and 100, with the evidence listed so the number can be
argued with:

  1. THE POSTING PAGE ITSELF. A 404/410, a redirect to the board's listing, the
     board's own "expired" wording (in English or Czech), a structured
     validThrough date in the past, or a page that no longer mentions the job
     at all (Himalayas serves its generic listing for dead postings).
  2. THE EMPLOYER'S OWN POSTING. If the board page links to the employer's
     applicant-tracking system, that link is followed and checked.
  3. THE EMPLOYER'S PUBLIC JOB LIST. Greenhouse, Lever and Ashby publish every
     open job of a company at a predictable address. If the employer has such
     a list and the job is on it, it is live and we have the original link;
     if the list exists and the job is NOT on it, that is the strongest
     ghost-job signal there is.
  4. AGE AND WORDING. Posted long ago, "reposted", evergreen talent-pool or
     expert-network wording, an application deadline that has passed.

It is an estimate, not a measurement. "Closed" is only said when a page says
so. Everything else is a risk level, and the weights below are first guesses
to be tuned against what you actually dismiss as stale (the Sweeps tab shows
that comparison).

Standard library only; no browser. A site that refuses a plain request is
reported as "could not check", never as closed.
"""

import gzip
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)

import filters  # noqa: E402

OUT = os.path.join(ROOT, "out")
EMPLOYERS = os.path.join(OUT, "employers.json")     # cache: which employer has which public job list
CACHE_DAYS = 5

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


# ----------------------------------------------------------------- fetching

def http_get(url, timeout=20, max_bytes=1_500_000, accept="text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8"):
    """Returns {"status", "url" (after redirects), "text", "error"}. Never raises."""
    out = {"status": 0, "url": url, "text": "", "error": ""}
    try:
        req = urllib.request.Request(url, headers={
            "user-agent": UA, "accept": accept, "accept-language": "en-GB,en;q=0.9,cs;q=0.8",
            "accept-encoding": "gzip, deflate"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read(max_bytes)
            enc = (r.headers.get("content-encoding") or "").lower()
            if enc == "gzip":
                raw = gzip.decompress(raw) if raw[:2] == b"\x1f\x8b" else raw
            elif enc == "deflate":
                try:
                    raw = zlib.decompress(raw)
                except zlib.error:
                    raw = zlib.decompress(raw, -zlib.MAX_WBITS)
            charset = r.headers.get_content_charset() or "utf-8"
            out.update(status=r.status, url=r.geturl(), text=raw.decode(charset, "replace"))
    except urllib.error.HTTPError as e:
        out.update(status=e.code, url=getattr(e, "url", url) or url, error="HTTP %d" % e.code)
        try:
            out["text"] = e.read(200_000).decode("utf-8", "replace")
        except Exception:                                   # noqa: BLE001
            pass
    except Exception as e:                                  # noqa: BLE001
        out["error"] = type(e).__name__ + ": " + str(e)[:120]
    return out


# ------------------------------------------------------- reading a page

_TAGS = re.compile(r"<(script|style|noscript|svg)[^>]*>.*?</\1>", re.I | re.S)
_ANY = re.compile(r"<[^>]+>")
_A = re.compile(r"<a\b([^>]*)>(.*?)</a>", re.I | re.S)
_HREF = re.compile(r'href\s*=\s*["\']([^"\']+)', re.I)
_LD = re.compile(r"<script[^>]+application/ld\+json[^>]*>(.*?)</script>", re.I | re.S)


def page_text(html):
    import html as htmlmod
    return " ".join(htmlmod.unescape(_ANY.sub(" ", _TAGS.sub(" ", html or ""))).split())


# What a board says when a posting is gone. Matched on folded text (lower case,
# no diacritics). "Nabídce vypršela platnost nebo již není aktuální" is
# StartupJobs' wording, verified 23 Nov 2026.
CLOSED_WORDS = re.compile(
    r"no longer (accepting|available|open|active|listed)|position (has been|is|was) (filled|closed)|"
    r"(job|posting|position|vacancy|listing|offer|ad) (has|is) (expired|closed|been removed|been filled|ended)|"
    r"(this|the) (job|position|posting|role|vacancy) (is )?(no longer|not) (available|open|accepting)|"
    r"applications? (are|is|have|has) (now )?closed|job (not found|expired)|expired job|"
    r"sorry.{0,40}(job|position|page).{0,30}(not found|no longer|expired|removed)|"
    r"nabidce vyprsela platnost|jiz neni aktualni|nabidka (jiz )?neni (aktualni|dostupna|k dispozici)|"
    r"inzerat (jiz )?(neni|byl ukoncen|vyprsel)|pozice (je|byla) (jiz )?obsazen|nabidka byla (ukoncena|stazena)|"
    r"vyberove rizeni (bylo|je) ukonceno|stranka nenalezena|tato nabidka uz neplati")
NOT_FOUND_TITLE = re.compile(r"page not found|\b404\b|not found|stranka nenalezena|nenalezeno", re.I)


def jsonld_posting(html):
    for block in _LD.findall(html or ""):
        try:
            data = json.loads(block.strip())
        except Exception:                                   # noqa: BLE001
            continue
        stack = [data]
        while stack:
            d = stack.pop()
            if isinstance(d, list):
                stack.extend(d)
            elif isinstance(d, dict):
                t = d.get("@type")
                if t == "JobPosting" or (isinstance(t, list) and "JobPosting" in t):
                    return d
                stack.extend(v for v in d.values() if isinstance(v, (dict, list)))
    return None


def parse_day(s):
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(s or ""))
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def title_tokens(title):
    return [t for t in re.findall(r"[a-z0-9]{3,}", filters.fold_title(title))
            if t not in ("the", "and", "for", "with", "remote", "full", "time", "senior", "junior")]


def page_liveness(resp, original_url, title):
    """
    ("closed" | "gone?" | "open" | "unknown", evidence, extras) for one fetched page.
    "gone?" means the page loaded but no longer mentions the job -- a soft 404.
    """
    st, text = resp["status"], resp["text"]
    if resp["error"] and not st:
        return "unknown", "could not be reached (%s)" % resp["error"], {}
    if st in (404, 410):
        return "closed", "the page returns %d (removed)" % st, {}
    if st in (401, 403, 429) or st >= 500:
        return "unknown", "the site refused an automated check (HTTP %d)" % st, {}
    if "error=true" in resp["url"] and "greenhouse" in resp["url"]:
        return "closed", "the employer's Greenhouse page redirects to its job list with an error (job removed)", {}
    plain = page_text(text)
    folded = filters.fold(plain[:60000])
    extras = {}
    jp = jsonld_posting(text)
    if jp:
        vt = parse_day(jp.get("validThrough"))
        if vt:
            extras["validThrough"] = vt.isoformat()
        dp = parse_day(jp.get("datePosted"))
        if dp:
            extras["datePosted"] = dp.isoformat()
    m = CLOSED_WORDS.search(folded)
    if m:
        return "closed", "the page itself says: \"%s\"" % folded[max(0, m.start() - 20): m.end() + 30].strip(), extras
    head = re.search(r"<title[^>]*>(.*?)</title>", text or "", re.I | re.S)
    if head and NOT_FOUND_TITLE.search(head.group(1)) and len(plain) < 4000:
        return "closed", "the page is a 'not found' page", extras
    # Redirected away from the posting to a listing?
    a, b = urllib.parse.urlparse(original_url), urllib.parse.urlparse(resp["url"])
    if a.netloc.replace("www.", "") == b.netloc.replace("www.", "") and len(b.path.rstrip("/")) + 8 < len(a.path.rstrip("/")):
        return "closed", "the link now redirects to %s (the posting is gone)" % (b.path or "/"), extras
    toks = title_tokens(title)
    if toks:
        hit = sum(1 for t in set(toks) if t in folded) / len(set(toks))
        if hit >= 0.5:
            return "open", "the posting page is up and still shows the job", extras
        if len(plain) > 1500:       # plenty of text, none of it about this job
            return "gone?", "the page loads but no longer mentions this job (it shows something else)", extras
    if jp:
        return "open", "the posting page is up", extras
    return "unknown", "the page needs a browser to render, so it could not be read here", extras


# ------------------------------------------------ employer-side links

# hosts that are job boards or noise, never the employer
BOARD_HOSTS = re.compile(
    r"(himalayas\.app|remoteok\.com|remoteok\.io|jobicy\.com|workingnomads\.com|builtin\.com|jobs\.cz|prace\.cz|"
    r"startupjobs\.cz|cocuma\.cz|jobstack\.it|researchjobs\.cz|justjoin\.it|foorilla\.com|linkedin\.com|indeed\.|"
    r"glassdoor\.|facebook\.com|twitter\.com|x\.com|instagram\.com|youtube\.com|t\.me|whatsapp\.com|google\.|"
    r"apple\.com|github\.com|medium\.com|crunchbase\.com|wikipedia\.org|schema\.org|w3\.org|gravatar|cloudflare|"
    r"almacareer|profesia\.|teamio\.com|seduo\.|platy\.cz|atmoskop\.cz|euraxess|mailto:)", re.I)
ATS = [
    ("greenhouse", re.compile(r"(?:boards|job-boards)(?:\.eu)?\.greenhouse\.io/(?:embed/job_app\?for=)?([a-z0-9_-]+)(?:/jobs/(\d+))?", re.I)),
    ("lever", re.compile(r"jobs(?:\.eu)?\.lever\.co/([a-z0-9_.-]+)(?:/([0-9a-f-]{36}))?", re.I)),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([^/?#\s]+)(?:/([0-9a-f-]{36}))?", re.I)),
]
OTHER_ATS = re.compile(
    r"(apply\.workable\.com|jobs\.smartrecruiters\.com|\.recruitee\.com|\.teamtailor\.com|\.personio\.(de|com)|"
    r"myworkdayjobs\.com|\.bamboohr\.com|\.breezy\.hr|jobvite\.com|icims\.com|successfactors|taleo\.net|"
    r"join\.com/companies|pinpointhq\.com|\.jobs\.cz|careers\.|/careers?/|/kariera/|/jobs?/)", re.I)
APPLY_TEXT = re.compile(r"apply|application|prihlasit|odpovedet|reagovat|mam zajem|ucházet|view (job|original)|original (post|listing)|company (site|website)", re.I)


def ats_of(url):
    """("greenhouse"|"lever"|"ashby", board slug, job id or "") or None."""
    for name, pat in ATS:
        m = pat.search(url or "")
        if m:
            return name, m.group(1).lower(), (m.group(2) or "")
    return None


def clean_link(url):
    """Drop tracking parameters so the link is the employer's, not the board's."""
    p = urllib.parse.urlparse(url)
    q = [(k, v) for k, v in urllib.parse.parse_qsl(p.query, keep_blank_values=True)
         if not re.match(r"(utm_|ref$|referr|source$|src$|gh_src|lever-source|trk|fbclid|gclid)", k, re.I)]
    return urllib.parse.urlunparse((p.scheme, p.netloc, p.path, "", urllib.parse.urlencode(q), ""))


def employer_links(html, base_url):
    """Outbound links on a board's posting page that plausibly lead to the employer's own posting, best first."""
    base_host = urllib.parse.urlparse(base_url).netloc.replace("www.", "")
    cands = []
    for attrs, inner in _A.findall(html or ""):
        h = _HREF.search(attrs)
        if not h:
            continue
        url = urllib.parse.urljoin(base_url, h.group(1).replace("&amp;", "&"))
        if not url.startswith("http"):
            continue
        host = urllib.parse.urlparse(url).netloc.replace("www.", "")
        if host == base_host or BOARD_HOSTS.search(url):
            continue
        text = filters.fold(page_text(inner))[:80]
        score = 0
        if ats_of(url):
            score += 6
        elif OTHER_ATS.search(url):
            score += 3
        if APPLY_TEXT.search(text) or APPLY_TEXT.search(attrs):
            score += 3
        if score >= 3:
            cands.append((score, url))
    cands.sort(key=lambda c: -c[0])
    seen, out = set(), []
    for _, u in cands:
        if u not in seen:
            seen.add(u)
            out.append(u)
    return out[:3]


# ------------------------------------ the employer's public job list

def company_slugs(company):
    """Plausible board names for a company: 'Featherless AI' -> featherlessai, featherless-ai, featherless."""
    t = filters.fold(company)
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    words = [w for w in t.split() if w not in ("s", "r", "o", "a", "sro", "as", "inc", "ltd", "llc", "gmbh", "se", "ag", "bv", "sa", "plc", "co")]
    core = [w for w in words if w not in ("limited", "operations", "technologies", "technology", "labs", "lab", "systems",
                                          "group", "software", "solutions", "holding", "holdings", "international",
                                          "global", "company", "corporation", "corp", "institution", "czech", "republic", "europe")]
    out = []
    for ws in (words, core):
        if ws:
            for s in ("".join(ws), "-".join(ws)):
                if len(s) >= 3 and s not in out:
                    out.append(s)
    if core and len(core[0]) >= 5 and core[0] not in out:
        out.append(core[0])
    return out[:5]


def _jobs_greenhouse(slug):
    r = http_get("https://boards-api.greenhouse.io/v1/boards/%s/jobs" % slug, accept="application/json", max_bytes=15_000_000)
    if r["status"] != 200:
        return None
    try:
        jobs = json.loads(r["text"]).get("jobs", [])
    except Exception:                                       # noqa: BLE001
        return None
    name = next((j.get("company_name") for j in jobs if j.get("company_name")), "")
    return {"name": name, "jobs": [{"title": j.get("title", ""), "url": j.get("absolute_url", ""), "id": str(j.get("id", "")),
                                    "location": (j.get("location") or {}).get("name", ""),
                                    "posted": str(j.get("first_published") or j.get("updated_at") or "")[:10]} for j in jobs]}


def _jobs_lever(slug):
    r = http_get("https://api.lever.co/v0/postings/%s?mode=json" % slug, accept="application/json", max_bytes=15_000_000)
    if r["status"] != 200:
        return None
    try:
        jobs = json.loads(r["text"])
    except Exception:                                       # noqa: BLE001
        return None
    if not isinstance(jobs, list):
        return None
    def day(ms):
        try:
            return datetime.fromtimestamp(int(ms) / 1000, timezone.utc).date().isoformat()
        except Exception:                                   # noqa: BLE001
            return ""
    return {"name": "", "jobs": [{"title": j.get("text", ""), "url": j.get("hostedUrl", ""), "id": str(j.get("id", "")),
                                  "location": (j.get("categories") or {}).get("location", ""),
                                  "posted": day(j.get("createdAt"))} for j in jobs if isinstance(j, dict)]}


def _jobs_ashby(slug):
    r = http_get("https://api.ashbyhq.com/posting-api/job-board/%s" % slug, accept="application/json", max_bytes=15_000_000)
    if r["status"] != 200:
        return None
    try:
        jobs = json.loads(r["text"]).get("jobs", [])
    except Exception:                                       # noqa: BLE001
        return None
    return {"name": "", "jobs": [{"title": j.get("title", ""), "url": j.get("jobUrl", ""), "id": str(j.get("id", "") or j.get("jobUrl", "")[-36:]),
                                  "location": j.get("location", ""), "posted": str(j.get("publishedAt") or "")[:10]}
                                 for j in jobs if isinstance(j, dict) and j.get("isListed", True)]}


READERS = {"greenhouse": _jobs_greenhouse, "lever": _jobs_lever, "ashby": _jobs_ashby}


class Employers:
    """Cache of public job lists, keyed 'ats/slug', and of which list belongs to which company name."""

    def __init__(self, path=EMPLOYERS):
        self.path = path
        try:
            with open(path, encoding="utf-8") as f:
                self.d = json.load(f)
        except (OSError, ValueError):
            self.d = {}
        self.d.setdefault("boards", {})
        self.d.setdefault("companies", {})
        self.fresh = time.time() - CACHE_DAYS * 86400

    def save(self):
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(self.d, f, ensure_ascii=False)
        os.replace(tmp, self.path)

    def board(self, ats, slug, max_age_hours=20):
        key = "%s/%s" % (ats, slug)
        hit = self.d["boards"].get(key)
        if hit and hit.get("at", 0) > time.time() - max_age_hours * 3600:
            return hit.get("data")
        data = READERS[ats](slug)
        self.d["boards"][key] = {"at": time.time(), "data": data}
        return data

    def find(self, company):
        """The public job list of `company`, or None. Returns (ats, slug, data, confident)."""
        ck = filters.fold(company)
        if not ck:
            return None
        hit = self.d["companies"].get(ck)
        if hit and hit.get("at", 0) > self.fresh:
            if not hit.get("ats"):
                return None
            data = self.board(hit["ats"], hit["slug"])
            return (hit["ats"], hit["slug"], data, hit.get("confident", False)) if data else None
        slugs = company_slugs(company)
        found = None
        for i, slug in enumerate(slugs):
            for ats in ("greenhouse", "lever", "ashby"):
                data = self.board(ats, slug, max_age_hours=CACHE_DAYS * 24)
                if not data or not data["jobs"]:
                    continue
                # Is this really that company's list? Greenhouse states the company name;
                # for the others, only an exact form of the name counts as confident.
                if data.get("name"):
                    a, b = set(filters.fold(data["name"]).split()), set(ck.split())
                    confident = bool(a & b)
                    if not confident:
                        continue
                else:
                    confident = i < 2 and len(slug) >= 5
                found = (ats, slug, data, confident)
                break
            if found:
                break
        self.d["companies"][ck] = ({"at": time.time(), "ats": found[0], "slug": found[1], "confident": found[3]}
                                   if found else {"at": time.time(), "ats": None})
        return found


def match_job(title, jobs):
    """The job in `jobs` whose title is closest to `title`, if close enough."""
    want = set(title_tokens(title))
    best, best_s = None, 0.0
    for j in jobs:
        have = set(title_tokens(j.get("title")))
        if not want or not have:
            continue
        s = len(want & have) / max(1, min(len(want), len(have)))
        s -= 0.15 * (abs(len(want) - len(have)) / max(len(want), len(have)))
        if s > best_s:
            best, best_s = j, s
    return (best, best_s) if best_s >= 0.72 else (None, best_s)


# ------------------------------------------------------------ wording

EVERGREEN = re.compile(
    r"talent (pool|pipeline|community|network)|expert (network|pool|talent)|general application|future (openings|opportunities|roles)|"
    r"always (hiring|looking)|open application|speculative application|join our (network|community|bench)|"
    r"open positions in|expression of interest|we are always", re.I)
GIG = re.compile(
    r"\bai train(er|ing)\b|task auditor|data annotat|\brater\b|freelance|\bcontract(or)?\b|per (task|hour)|hourly|"
    r"expert \(msc|stem expert|subject matter expert|\bgig\b|side (income|project)|flexible hours|part[- ]time project", re.I)
AI_INTERVIEW = re.compile(
    r"ai[- ](interview|interviewer|recruiter|screening)|interview(ed)? (with|by) (an |our )?ai|\bmicro1\b|\bmercor\b|\bzara\b ai|"
    r"automated (video )?interview|one-way video interview|async(hronous)? interview", re.I)
STAFFING = re.compile(r"consultanc|staffing|recruit(ment|ing)|talent (solutions|partners)|headhunt|outsourc|personaln|agentura", re.I)
REPOSTED = re.compile(r"\brepost(ed)?\b|znovu zverejn", re.I)

MONTHS = {m: i for i, m in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"], 1)}
MONTHS.update({m[:3]: i for m, i in list(MONTHS.items())})
MONTHS.update({"ledna": 1, "unora": 2, "brezna": 3, "dubna": 4, "kvetna": 5, "cervna": 6, "cervence": 7, "srpna": 8,
               "zari": 9, "rijna": 10, "listopadu": 11, "prosince": 12})
_TRIGGER = re.compile(
    r"deadline|apply by|applications? (close|due|until|by|are accepted until)|closing date|closes on|submit\w* (by|until)|"
    r"uzaverk\w*|prihlas\w+ (zasilejte |posilejte |podavejte |prijimame )?do|termin\w* (pro )?podani|do terminu|nejpozdeji do")
_DATES = [
    (re.compile(r"(\d{4})-(\d{2})-(\d{2})"), lambda m: (int(m.group(1)), int(m.group(2)), int(m.group(3)))),
    (re.compile(r"(\d{1,2})\s*[./]\s*(\d{1,2})\s*[./]\s*(\d{4})"), lambda m: (int(m.group(3)), int(m.group(2)), int(m.group(1)))),
    (re.compile(r"(\d{1,2})(?:st|nd|rd|th)?\.?\s+(?:of\s+)?([a-z]{3,9})\.?,?\s+(\d{4})"),
     lambda m: (int(m.group(3)), MONTHS.get(m.group(2)) or MONTHS.get(m.group(2)[:3]), int(m.group(1)))),
    (re.compile(r"([a-z]{3,9})\.?\s+(\d{1,2})(?:st|nd|rd|th)?,?\s+(\d{4})"),
     lambda m: (int(m.group(3)), MONTHS.get(m.group(1)) or MONTHS.get(m.group(1)[:3]), int(m.group(2)))),
]


def find_deadline(text):
    """
    An application deadline stated in the advert, as a date, or None. Only a
    date that follows a deadline word within a few words counts, so "founded
    on 1 May 2019" is not a deadline.
    """
    t = filters.fold(text or "")[:20000]
    for trig in _TRIGGER.finditer(t):
        window = t[trig.end(): trig.end() + 48]
        best = None
        for pat, conv in _DATES:
            m = pat.search(window)
            if not m:
                continue
            try:
                y, mo, d = conv(m)
                if mo and (best is None or m.start() < best[0]):
                    best = (m.start(), date(y, mo, d))
            except (ValueError, TypeError):
                continue
        if best:
            return best[1]
    return None


# ------------------------------------------------------------- the verdict

def level_of(risk, closed):
    if closed:
        return "closed"
    return "high" if risk >= 60 else "medium" if risk >= 35 else "low"


def assess(row, kind="aggregator", employers=None, fetch=http_get, memory=None, today=None):
    """
    Returns the row's "health": {risk, level, closed, evidence[], employerUrl, employerVia, deadline, checkedAt}.

    kind: "direct"     -- employers post on this board themselves (StartupJobs, Jobs.cz, Cocuma...);
                          the board posting IS the original.
          "aggregator" -- the board republishes postings from elsewhere (Himalayas, Remote OK...).
    memory: {folded company: {"stale": n, "ghost": n, "ai-interview": n, ...}} from your past dismissals.
    """
    today = today or date.today()
    ev = []                 # (points, text)
    closed = False
    confirmed = False       # did anything positively show the job is still advertised?
    employer_url, via = "", ""
    url, title, company = row.get("url") or "", row.get("title") or "", row.get("company") or ""
    desc = row.get("description") or ""

    # 1. the posting page
    resp = fetch(url) if url else {"status": 0, "url": "", "text": "", "error": "no link"}
    state, why, extras = page_liveness(resp, url, title)
    if state == "closed":
        closed = True
        ev.append((100, "Closed: " + why))
    elif state == "gone?":
        ev.append((55, "Probably removed: " + why))
    elif state == "open":
        confirmed = True
        ev.append((-12, why[0].upper() + why[1:]))
    else:
        ev.append((0, "Posting page not checked: " + why))
    valid = parse_day(extras.get("validThrough") or row.get("validThrough"))
    if valid and valid < today and not closed:
        ev.append((45, "The listing's own expiry date (%s) has passed" % valid.isoformat()))

    # 2. the employer's own posting, if the page links to one
    if resp["text"] and not closed:
        for link in employer_links(resp["text"], resp["url"] or url):
            r2 = fetch(link)
            final = clean_link(r2["url"] or link)
            if BOARD_HOSTS.search(final):
                continue
            s2, why2, _ = page_liveness(r2, link, title)
            employer_url, via = final, "linked from the posting"
            if s2 == "closed":
                closed = True
                ev.append((100, "Closed at the employer: " + why2))
            elif s2 == "gone?":
                ev.append((50, "The employer's page no longer shows this job"))
            elif s2 == "open":
                confirmed = True
                ev.append((-30, "The employer's own posting is up"))
            else:
                ev.append((-5, "Found the employer's link, but could not read it (%s)" % why2))
            break

    # 3. the employer's public job list
    listed = None
    if employers is not None and company and not closed:
        known = ats_of(employer_url)
        found = None
        if known:
            data = employers.board(known[0], known[1])
            if data:
                found = (known[0], known[1], data, True)
        elif kind == "aggregator" or not employer_url:
            try:
                found = employers.find(company)
            except Exception:                               # noqa: BLE001
                found = None
        if found:
            ats, slug, data, confident = found
            job, sim = match_job(title, data["jobs"])
            label = {"greenhouse": "Greenhouse", "lever": "Lever", "ashby": "Ashby"}[ats]
            if job:
                listed = job
                confirmed = True
                if not employer_url or ats_of(employer_url) is None:
                    employer_url, via = clean_link(job["url"]), "found on the employer's %s job list" % label
                ev.append((-40, "Listed on the employer's own %s job list right now (\"%s\")" % (label, job["title"][:60])))
            elif confident:
                ev.append((45, "The employer's %s job list (%d open roles) does not include this job" % (label, len(data["jobs"]))))
            else:
                ev.append((15, "A %s job list that may be this employer's (%s) does not include this job" % (label, slug)))

    # 4. age
    posted = parse_day((listed or {}).get("posted")) or parse_day(extras.get("datePosted")) or parse_day(row.get("datePosted"))
    age = (today - posted).days if posted else None
    if age is not None:
        if age > 120:
            ev.append((40, "Posted %d days ago" % age))
        elif age > 60:
            ev.append((25, "Posted %d days ago" % age))
        elif age > 30:
            ev.append((10, "Posted %d days ago" % age))
        elif age <= 10:
            ev.append((-8, "Posted %d day%s ago" % (age, "" if age == 1 else "s")))
    else:
        ev.append((6, "No posting date given"))
    first = parse_day(row.get("firstSeen"))
    if first and (today - first).days > 30:
        ev.append((10, "First seen by your sweeps %d days ago and still advertised" % (today - first).days))
    if REPOSTED.search(row.get("raw") or "") or REPOSTED.search(row.get("location") or ""):
        ev.append((15, "The board marks it as reposted"))
    n_also = len(row.get("alsoAt") or [])
    if n_also >= 2:
        ev.append((10, "The same advert is posted %d more times" % n_also))

    # 5. wording
    blob = " ".join([title, company, desc[:6000]])
    if EVERGREEN.search(title) or EVERGREEN.search(desc[:1500]):
        ev.append((30, "Evergreen wording (talent pool / open application), not one specific opening"))
    if AI_INTERVIEW.search(blob):
        ev.append((12, "Mentions an AI or automated interview"))
    if STAFFING.search(company) and kind == "aggregator":
        ev.append((12, "Posted by a recruiter or consultancy, not the hiring company"))
    if not company:
        ev.append((10, "No employer named"))

    # 6. deadline in the advert
    dl = find_deadline(desc) or parse_day(row.get("deadline"))
    if dl:
        if dl < today:
            ev.append((70, "The application deadline (%s) has passed" % dl.isoformat()))
        else:
            ev.append((-15, "Application deadline %s, %d day%s away" % (dl.isoformat(), (dl - today).days, "" if (dl - today).days == 1 else "s")))

    # 7. what you did with this employer's postings before
    mem = (memory or {}).get(filters.fold(company)) or {}
    bad = sum(mem.get(k, 0) for k in ("stale", "ghost"))
    if bad:
        ev.append((min(25, 12 * bad), "You dismissed %d earlier posting%s from this employer as stale or ghost" % (bad, "" if bad == 1 else "s")))

    risk = 22 + sum(p for p, _ in ev if p < 100)
    risk = 100 if closed else max(2, min(97, risk))
    ev.sort(key=lambda e: -abs(e[0]))
    return {
        "risk": risk, "level": level_of(risk, closed), "closed": closed,
        # "low" only means "looks live" when something confirmed it; otherwise it is merely "nothing bad found"
        "confirmed": confirmed,
        "evidence": [{"points": p, "text": t} for p, t in ev],
        "employerUrl": employer_url, "employerVia": via,
        "kind": kind, "ageDays": age,
        "deadline": dl.isoformat() if dl else "",
        "aiInterview": bool(AI_INTERVIEW.search(blob)), "gig": bool(GIG.search(title) or GIG.search(desc[:800])),
        "checkedAt": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
    }


def assess_many(rows, kinds, memory=None, log=print, workers=6, fetch=http_get):
    """Check many postings in parallel. kinds: {channel id: "direct"|"aggregator"}."""
    employers = Employers()
    done = [0]
    t0 = time.time()

    def one(r):
        try:
            r["health"] = assess(r, kinds.get(r.get("channel"), "aggregator"), employers, fetch, memory)
        except Exception as e:                              # noqa: BLE001
            r["health"] = {"risk": 30, "level": "low", "closed": False, "employerUrl": "", "employerVia": "",
                           "evidence": [{"points": 0, "text": "Check failed: %s" % str(e)[:100]}],
                           "checkedAt": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")}
        done[0] += 1
        if done[0] % 20 == 0:
            log("    %d/%d  (%.0fs)" % (done[0], len(rows), time.time() - t0))
        return r

    with ThreadPoolExecutor(max_workers=workers) as ex:
        list(ex.map(one, rows))
    try:
        employers.save()
    except OSError:
        pass
    return rows


def channel_kinds(cfg):
    return {c["id"]: (c.get("kind") or "aggregator") for g in cfg.get("groups", []) for c in g.get("channels", [])}


def dismissal_memory(review):
    """{folded company: {reason: count}} from review.json."""
    mem = {}
    for v in (review or {}).values():
        if v.get("state") == "dismissed" and v.get("company") and v.get("reason"):
            m = mem.setdefault(filters.fold(v["company"]), {})
            m[v["reason"]] = m.get(v["reason"], 0) + 1
    return mem


def main():
    import argparse
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--key", action="append", default=[], help="check only the posting with this key/url (repeatable)")
    args = ap.parse_args()
    latest_path = os.path.join(OUT, "latest.json")
    try:
        latest = json.load(open(latest_path, encoding="utf-8"))
    except (OSError, ValueError):
        sys.exit("no out/latest.json yet -- run a sweep first")
    cfg = json.load(open(os.path.join(ROOT, "data", "channels.json"), encoding="utf-8"))
    try:
        review = json.load(open(os.path.join(OUT, "review.json"), encoding="utf-8"))
    except (OSError, ValueError):
        review = {}
    gone = {k for k, v in review.items() if v.get("state") in ("dismissed", "promoted")}
    rows = [r for r in latest.get("kept", []) if r.get("key") not in gone and (not args.key or r.get("key") in args.key or r.get("url") in args.key)]
    print("checking %d posting(s)..." % len(rows))
    assess_many(rows, channel_kinds(cfg), dismissal_memory(review))
    tmp = latest_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(latest, f, indent=1, ensure_ascii=False)
    os.replace(tmp, latest_path)
    for r in sorted(rows, key=lambda r: -r["health"]["risk"])[:25]:
        h = r["health"]
        print("  %3d%% %-7s %-44s %s" % (h["risk"], h["level"], (r.get("title") or "")[:44], h["evidence"][0]["text"][:70] if h["evidence"] else ""))
    print("done: %d closed, %d high, %d medium, %d low" % tuple(
        sum(1 for r in rows if r["health"]["level"] == lv) for lv in ("closed", "high", "medium", "low")))


if __name__ == "__main__":
    main()
