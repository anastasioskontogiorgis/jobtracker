"""
Shared browser helpers, used by every adapter.

  prepare(page, url, log)        open a page the way a person's browser would:
                                 dismiss the cookie wall, wait for content,
                                 scroll to trigger lazy loading
  card_rows(page, ...)           turn posting links on a listing page into rows
  fetch_detail(ctx, page, url)   read ONE posting's own page and return its real
                                 title, company, location and full ad text
  diagnose(page, url, log)       when a page yields nothing, say what it was
  canon_url(url)                 one key per posting, whatever the tracking params

fetch_detail is what makes the language check real. A listing card cannot
tell you whether a posting requires Czech; the ad text can. Most boards embed
a schema.org JobPosting block in the page for Google Jobs, which carries the
title, employer, location and full description in a fixed structure that does
not change when the site is redesigned -- so that is read first, and the
rendered page is only a fallback.
"""

import html as htmlmod
import json
import os
import re
from urllib.parse import urljoin, urlparse, urlunparse

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
HEADERS = {"user-agent": UA, "accept-language": "en-GB,en;q=0.9,cs;q=0.8"}

# ------------------------------------------------------------------ URLs

def canon_url(url):
    """
    Strip query and fragment. Jobs.cz appends a fresh ?searchId= to every
    result, so the same posting found by two search terms had two URLs and
    was counted twice; every posting URL on these boards carries its id in
    the path, so the query is never needed to identify it.
    """
    if not url:
        return ""
    p = urlparse(url)
    path = p.path or "/"
    return urlunparse((p.scheme or "https", p.netloc.lower(), path, "", "", ""))


JOB_SEGMENT = re.compile(r"/(jobs?|job-offer|offers?|positions?|vacanc(?:y|ies)|openings?|career|careers|rpd|nabidka)(/|-|$)", re.I)
HAS_ID = re.compile(r"/\d{3,}|[?&]id=\d+|-\d{4,}|-[0-9a-f]{8}\b")
HAS_SLUG = re.compile(r"/[a-z0-9]+(?:-[a-z0-9]+){2,}", re.I)
NOISE_URL = re.compile(r"(login|signin|sign-in|signup|register|cookie|privacy|terms|/about|/blog|newsletter|/faq|/pricing|/contact|facebook|twitter|linkedin\.com/company|instagram)", re.I)
CATEGORY_TEXT = re.compile(
    r"^(all|view|see|browse|more|next|prev|previous|back|show|load|filter|search)\b"
    r"|\b(jobs|vacancies|openings|offers|positions)\s*$", re.I)


def looks_like_posting(url, text):
    """True if this link plausibly points at ONE job ad rather than a listing page."""
    if NOISE_URL.search(url) or not JOB_SEGMENT.search(url):
        return False
    if not (HAS_ID.search(url) or HAS_SLUG.search(url)):
        return False
    t = " ".join((text or "").split())
    if len(t) < 6 or len(t) > 300 or CATEGORY_TEXT.search(t.split("\n")[0]):
        return False
    return " " in t

# -------------------------------------------------------------- browsing

CONSENT_SELECTORS = [
    "#didomi-notice-agree-button", "#onetrust-accept-btn-handler",
    "#CybotCookiebotDialogBodyLevelButtonLevelOptinAllowAll",
    "button[id*='accept' i]", "button[class*='accept' i]", "[data-testid*='accept' i]",
]
CONSENT_TEXTS = [
    "Souhlasím", "Přijmout vše", "Přijmout všechny", "Povolit vše", "Rozumím",
    "Accept all", "Accept All", "Accept cookies", "Allow all", "I agree", "Got it",
]
WALL_WORDS = re.compile(
    r"(just a moment|checking your browser|enable javascript|access denied|"
    r"are you a robot|captcha|cloudflare|403 forbidden|rate limit)", re.I)
NOT_FOUND_WORDS = re.compile(r"(stránka nenalezena|stranka nenalezena|page not found|\b404\b|nebyla nalezena)", re.I)


def dismiss_consent(page, log=None):
    for sel in CONSENT_SELECTORS:
        try:
            loc = page.locator(sel).first
            if loc.count() and loc.is_visible():
                loc.click(timeout=2500)
                page.wait_for_timeout(800)
                if log:
                    log("    consent dismissed (%s)" % sel)
                return True
        except Exception:                                   # noqa: BLE001
            continue
    for text in CONSENT_TEXTS:
        try:
            loc = page.get_by_role("button", name=text, exact=False).first
            if loc.count() and loc.is_visible():
                loc.click(timeout=2500)
                page.wait_for_timeout(800)
                if log:
                    log("    consent dismissed (%r)" % text)
                return True
        except Exception:                                   # noqa: BLE001
            continue
    return False


def prepare(page, url, log, wait_for=None, scrolls=3, quiet=False, fast=False):
    """
    Open `url` and give it a fair chance to render. Order matters: navigate,
    dismiss the consent wall, THEN wait for content, because on several of
    these boards the listing does not load until consent is given.

    fast=True is for boards whose listing is in the HTML the server sends
    (Built In, Jobs.cz): wait briefly for the posting links and move on. The
    19 Nov sweep spent 450s on Built In because every empty search waited out
    two ten-second timeouts.
    """
    try:
        resp = page.goto(url, wait_until="domcontentloaded", timeout=45000)
    except Exception as e:                                  # noqa: BLE001
        log("    ! navigation failed: %s" % str(e).split("\n")[0])
        return False
    if resp is not None and resp.status >= 400:
        log("    ! HTTP %d for %s" % (resp.status, url))
        return False
    page.wait_for_timeout(500 if fast else 900)
    dismiss_consent(page, None if quiet else log)
    found = False
    if wait_for:
        try:
            page.wait_for_selector(wait_for, timeout=3500 if fast else 10000)
            found = True
        except Exception:                                   # noqa: BLE001
            if not quiet:
                log("    (no %r on the page)" % wait_for)
    if not fast and not found:
        try:
            page.wait_for_load_state("networkidle", timeout=10000)
        except Exception:                                   # noqa: BLE001
            pass
    for _ in range(scrolls):
        try:
            page.mouse.wheel(0, 3000)
            page.wait_for_timeout(600)
        except Exception:                                   # noqa: BLE001
            break
    return True


NO_RESULTS = re.compile(
    r"(no (jobs|results|offers|matching)|0 (jobs|results|offers)|nothing found|we couldn.t find|"
    r"nena[sš]li jsme|[zž][aá]dn[eéaá] nab[ií]dk|nebyly nalezeny|nic jsme nena[sš]li|0 nab[ií]dek|"
    r"zkuste (zm[eě]nit|upravit)|try (adjusting|changing|different))", re.I)


def is_empty_result(page):
    """True when the page itself says the search matched nothing -- not a fault."""
    try:
        return bool(NO_RESULTS.search(page.inner_text("body")[:6000]))
    except Exception:                                       # noqa: BLE001
        return False


def diagnose(page, url, log, debug_dir=None):
    """
    Say what a page that yielded nothing actually was. The 19 Nov version of
    this called a 441-character page with an empty <title> "real content";
    an empty title on a near-empty page is an app shell that never rendered.
    """
    try:
        title = page.title()
        final = page.url
        body = page.inner_text("body")
        anchors = page.eval_on_selector_all("a[href]", "els => els.length")
    except Exception as e:                                  # noqa: BLE001
        log("    ! could not inspect the page: %s" % e)
        return
    log("    diagnosis: title=%r, %d links, %d characters of text" % (title[:70], anchors, len(body)))
    if final.rstrip("/") != url.rstrip("/"):
        log("               redirected to %s" % final)
    wall = WALL_WORDS.search(body[:5000])
    if wall:
        log("               -> a WALL: the text contains %r" % wall.group(0))
    elif NOT_FOUND_WORDS.search(title + " " + body[:600]):
        log("               -> the URL is WRONG: the site says page not found")
    elif not title.strip() and len(body) < 1500:
        log("               -> an app SHELL that never rendered (empty title, almost no text)")
    elif anchors < 10 or len(body) < 600:
        log("               -> almost empty: probably a shell that never filled")
    else:
        log("               -> the page has content, so the SELECTOR is what is wrong")
    log("               first text: %r" % " ".join(body.split())[:160])
    # The commonest link shapes on the page: whatever the postings look like,
    # they are in this list, so a wrong selector can be corrected from the log.
    try:
        hrefs = page.eval_on_selector_all("a[href]", "els => els.map(e => e.getAttribute('href'))")
        shapes = {}
        for h in hrefs:
            path = urlparse(urljoin(url, h or "")).path
            shape = re.sub(r"/[^/]*\d[^/]*", "/<id>", path)
            shape = "/".join(seg if seg in ("", "<id>") or i < 3 else "<slug>" for i, seg in enumerate(shape.split("/")))
            shapes[shape] = shapes.get(shape, 0) + 1
        top = sorted(shapes.items(), key=lambda kv: -kv[1])[:6]
        log("               link shapes: " + ", ".join("%s x%d" % kv for kv in top))
    except Exception:                                       # noqa: BLE001
        pass
    try:
        # Some apps draw their rows as clickable elements rather than links.
        attrs = page.evaluate("""() => { const c = {}; for (const e of document.querySelectorAll('[hx-get],[hx-post],[data-href],[data-url],[onclick],[role=link],[role=row]')) {
            for (const a of ['hx-get','hx-post','data-href','data-url','role']) { const v = e.getAttribute(a); if (v) { const k = a + '=' + v.replace(/[0-9]{2,}/g,'<n>').slice(0,60); c[k] = (c[k]||0)+1; } } }
            return Object.entries(c).sort((a,b)=>b[1]-a[1]).slice(0,6); }""")
        if attrs:
            log("               clickable non-links: " + ", ".join("%s x%d" % (k, n) for k, n in attrs))
        # the same, with every path segment after the second generalised, plus one real example of each
        shapes = page.evaluate("""() => { const c = {}; for (const e of document.querySelectorAll('[hx-get],[data-href],[data-url]')) {
            const v = e.getAttribute('hx-get') || e.getAttribute('data-href') || e.getAttribute('data-url'); if (!v) continue;
            const k = v.split('?')[0].split('/').map((s,i) => i > 2 && s ? '*' : s).join('/');
            (c[k] = c[k] || {n:0, ex:v, html:e.outerHTML.replace(/\\s+/g,' ').slice(0,420)}).n++; }
            return Object.entries(c).sort((a,b)=>b[1].n-a[1].n).slice(0,4).map(([k,o]) => [k,o.n,o.ex,o.html]); }""")
        for k, n, ex, sample in shapes or []:
            log("               row shape %s x%d   e.g. %s" % (k, n, ex[:90]))
            log("                 html: %s" % sample)
    except Exception:                                       # noqa: BLE001
        pass
    if debug_dir:
        os.makedirs(debug_dir, exist_ok=True)
        stem = re.sub(r"[^a-z0-9]+", "-", (urlparse(url).netloc + urlparse(url).path + "-" + urlparse(url).query).lower()).strip("-")[:70]
        try:
            with open(os.path.join(debug_dir, stem + ".html"), "w", encoding="utf-8") as f:
                f.write(page.content())
            page.screenshot(path=os.path.join(debug_dir, stem + ".png"), full_page=True)
            log("               dumped %s.html and .png into %s" % (stem, debug_dir))
        except Exception as e:                              # noqa: BLE001
            log("               (could not dump the page: %s)" % e)

# ------------------------------------------------------------ listing cards

BADGE_LINE = re.compile(r"^(new|nov[aá]|top|hot|featured|super offer|doporu\w*|promoted|sponsored|"
                        r"\d+\s*(min|h|d|days?|hours?|hodin\w*|dn[ýy]|dnem)\b.*|p[řr]ed .*|reposted.*|"
                        r"\d+ (days?|hours?|months?) ago|yesterday|today|aktualizov\w*.*|odpov\w*.*)$", re.I)
SENIORITY_BADGE = re.compile(r"^(entry level|junior|mid level|mid|senior level|senior|expert/leader|lead)$", re.I)


def split_card(lines, title):
    """From a card's text lines, pull out (company, location_lines, badges)."""
    rest, badges = [], []
    for l in lines:
        l = " ".join(l.split())
        if not l or l == title:
            continue
        if SENIORITY_BADGE.match(l):
            badges.append(l)
            continue
        if BADGE_LINE.match(l) or len(l) < 2:
            continue
        rest.append(l)
    company = next((l for l in rest if len(l) < 70), "")
    loc = [l for l in rest if l != company][:4]
    return company, loc, badges


def card_rows(page, link_selector, base, board, card_selector="article, li, [class*='card' i], [class*='Card']"):
    """
    One row per posting link. Handles both card shapes seen on these boards:
    a short link whose text IS the title (Jobs.cz), and a link that wraps the
    whole card so its text is title + company + location (JustJoin.it).
    """
    try:
        items = page.eval_on_selector_all(
            link_selector,
            """(els, cardSel) => els.map(e => {
                // Some boards (JustJoin.it) make the link an empty overlay on
                // top of the card, so neither the link nor its nearest
                // "card" ancestor has any text. Climb until something does.
                let card = e.closest(cardSel) || e.parentElement || e;
                let hops = 0;
                while (card && (card.innerText || '').trim().length < 12 && card.parentElement && hops < 6) {
                    card = card.parentElement; hops++;
                }
                card = card || e;
                return {
                    titleAttr: e.getAttribute('title') || e.getAttribute('aria-label') || '',
                    href: e.getAttribute('href'),
                    linkText: (e.innerText || '').trim(),
                    cardText: (card.innerText || '').trim()
                };
            })""",
            card_selector,
        )
    except Exception:                                       # noqa: BLE001
        return []
    rows, seen = [], set()
    for it in items:
        href = it.get("href") or ""
        if not href or href.startswith(("#", "javascript:")):
            continue
        url = urljoin(base, href)
        key = canon_url(url)
        if key in seen:
            continue
        seen.add(key)
        link_lines = [l.strip() for l in (it.get("linkText") or "").split("\n") if l.strip()]
        link_lines = [l for l in link_lines if not BADGE_LINE.match(l)]
        title = (it.get("titleAttr") or "").strip() or (link_lines[0] if link_lines else "")
        card_lines = [l.strip() for l in (it.get("cardText") or "").split("\n") if l.strip()]
        if not title:                         # empty overlay link: first real line of the card
            title = next((l for l in card_lines if not BADGE_LINE.match(l) and len(l) > 3), "")
        if len(link_lines) >= 3:              # link wraps the card
            card_lines = link_lines
        company, loc, badges = split_card(card_lines, title)
        rows.append({
            "title": " ".join(title.split())[:200],
            "company": company,
            "location": " | ".join(loc),
            "badges": badges,
            "url": url,
            "raw": " | ".join(card_lines)[:1500],
            "board": board,
        })
    return rows


def harvest_links(page, base_url, log, strict=True):
    """Fallback: any anchor that looks like one posting."""
    out, seen = [], set()
    try:
        anchors = page.eval_on_selector_all(
            "a[href]", "els => els.map(e => ({href: e.getAttribute('href'), text: (e.innerText||'').trim()}))")
    except Exception as e:                                  # noqa: BLE001
        log("    ! could not read links: %s" % e)
        return out
    for a in anchors:
        href, text = a.get("href") or "", (a.get("text") or "").strip()
        if not href or href.startswith(("#", "mailto:", "javascript:")):
            continue
        url = urljoin(base_url, href)
        if canon_url(url) in seen or (strict and not looks_like_posting(url, text)):
            continue
        seen.add(canon_url(url))
        out.append({"title": " ".join(text.split("\n")[0].split())[:200], "url": url,
                    "company": "", "location": "", "raw": " ".join(text.split())[:600]})
    return out

# ------------------------------------------------------------ detail pages

_SCRIPT_LD = re.compile(r"<script[^>]+application/ld\+json[^>]*>(.*?)</script>", re.I | re.S)
_TAGS = re.compile(r"<(script|style|noscript)[^>]*>.*?</\1>", re.I | re.S)
_ANYTAG = re.compile(r"<[^>]+>")
_BLOCK = re.compile(r"</?(p|div|br|li|ul|ol|h[1-6]|tr|section|article)[^>]*>", re.I)


def html_to_text(s):
    if not s:
        return ""
    s = _TAGS.sub(" ", s)
    s = _BLOCK.sub("\n", s)
    s = _ANYTAG.sub(" ", s)
    s = htmlmod.unescape(s)
    lines = [" ".join(l.split()) for l in s.split("\n")]
    return "\n".join(l for l in lines if l)


def _walk(o):
    if isinstance(o, dict):
        yield o
        for v in o.values():
            yield from _walk(v)
    elif isinstance(o, list):
        for v in o:
            yield from _walk(v)


def _is_jobposting(d):
    t = d.get("@type")
    return t == "JobPosting" or (isinstance(t, list) and "JobPosting" in t)


def _place(loc):
    """schema.org jobLocation (dict or list) -> 'Praha, CZ'."""
    out = []
    for p in (loc if isinstance(loc, list) else [loc]):
        if not isinstance(p, dict):
            continue
        a = p.get("address", p)
        if isinstance(a, str):
            out.append(a)
            continue
        if isinstance(a, dict):
            bits = [a.get("addressLocality"), a.get("addressRegion"), a.get("addressCountry")]
            bits = [b.get("name") if isinstance(b, dict) else b for b in bits]
            out.append(", ".join(str(b) for b in bits if b))
    return "; ".join(o for o in out if o)


def extract_jobposting(page_html):
    """The schema.org JobPosting embedded in a page, flattened, or None."""
    for block in _SCRIPT_LD.findall(page_html or ""):
        try:
            data = json.loads(block.strip())
        except Exception:                                   # noqa: BLE001
            continue
        for d in _walk(data):
            if not _is_jobposting(d):
                continue
            org = d.get("hiringOrganization") or {}
            arl = d.get("applicantLocationRequirements") or []
            arl_names = [(a.get("name") if isinstance(a, dict) else str(a)) for a in (arl if isinstance(arl, list) else [arl])]
            remote = str(d.get("jobLocationType", "")).upper() == "TELECOMMUTE"
            loc = _place(d.get("jobLocation"))
            if remote:
                loc = ("Remote" + (" (" + ", ".join(n for n in arl_names if n) + ")" if any(arl_names) else "")
                       + ("; " + loc if loc else ""))
            return {
                "title": html_to_text(str(d.get("title") or "")).strip(),
                "company": (org.get("name") if isinstance(org, dict) else str(org)) or "",
                "location": loc,
                "description": html_to_text(str(d.get("description") or "")),
                "datePosted": str(d.get("datePosted") or ""),
                "validThrough": str(d.get("validThrough") or ""),
                "employmentType": str(d.get("employmentType") or ""),
                "detailSource": "json-ld",
            }
    return None


def _meta(page_html, name):
    m = re.search(r'<meta[^>]+(?:property|name)=["\']%s["\'][^>]+content=["\']([^"\']*)' % re.escape(name), page_html or "", re.I)
    if not m:
        m = re.search(r'<meta[^>]+content=["\']([^"\']*)["\'][^>]+(?:property|name)=["\']%s["\']' % re.escape(name), page_html or "", re.I)
    return htmlmod.unescape(m.group(1)).strip() if m else ""


_MAIN = re.compile(r"<(main|article)\b[^>]*>(.*)</\\1>", re.I | re.S)
_H1 = re.compile(r"<h1\b[^>]*>(.*?)</h1>", re.I | re.S)
WORKPLACE = re.compile(r"\b(fully remote|100% remote|remote[- ]first|remote|hybrid|home ?office|na dalku|z domova)\b", re.I)


def static_page(html_text):
    """
    Title and main text of a server-rendered page, without a browser.
    Returns {} when the HTML is an app shell with no real text in it.
    """
    if not html_text:
        return {}
    m = _MAIN.search(html_text)
    body = html_to_text(m.group(2) if m else html_text)
    h = _H1.search(html_text)
    title = html_to_text(h.group(1)).replace("\n", " ").strip() if h else ""
    if len(body) < 600 or not title:
        return {}
    out = {"title": title or _meta(html_text, "og:title"), "description": body[:20000],
           "full_text": html_to_text(html_text)}
    og = _meta(html_text, "og:title") or ""
    m = re.search(r"(?:Práce v|Prace v|at|@|\bu\b)\s+(.{2,60}?)\s*(?:\||$)", og)
    if m and "–" in og or (m and " - " in og):
        out["company"] = m.group(1).strip()
    return out


def _finish(d, source):
    d = {k: v for k, v in d.items() if v and k != "full_text"}
    d.setdefault("detailSource", source)
    # A workplace word near the top of the ad ("Fully remote", "Hybrid") is
    # often the only place a board states it.
    if not d.get("location") or not WORKPLACE.search(d.get("location", "")):
        m = WORKPLACE.search((d.get("description") or "")[:1500])
        if m:
            d["workplaceHint"] = m.group(1)
    return d


def fetch_detail(ctx, page, url, log, parser=None):
    """
    Read one posting's own page. In order of preference:

      1. schema.org JobPosting data in the HTML the server sends
      2. the board's own parser (e.g. Jobs.cz) on that HTML
      3. the page's <h1> and <main> text, if the server rendered them
      4. a full browser render, then 1-3 again on the result

    Steps 1-3 need no browser and take a fraction of a second; on 19 Nov all
    94 Jobs.cz postings went to step 4 at about four seconds each.
    `parser(html, text)` returns a dict like extract_jobposting's, or None.
    """
    req = (ctx or {}).get("request")
    html_text = ""
    if req is not None:
        try:
            r = req.get(url, headers=HEADERS, timeout=25000)
            if r.ok:
                html_text = r.text()
        except Exception:                                   # noqa: BLE001
            html_text = ""

    def attempt(h, rendered_text=None, tag=""):
        jp = extract_jobposting(h)
        if jp and len(jp.get("description", "")) > 150:
            return _finish(jp, "json-ld" + tag)
        text = rendered_text if rendered_text is not None else html_to_text(h)
        if parser:
            try:
                d = parser(h, text)
            except Exception:                               # noqa: BLE001
                d = None
            if d and len(d.get("description", "")) > 150:
                if jp:
                    for k, v in jp.items():
                        d.setdefault(k, v)
                return _finish(d, "board parser" + tag)
        if rendered_text is None:
            sp = static_page(h)
            if sp:
                return _finish(sp, "page html")
        return None

    got = attempt(html_text)
    if got:
        return got

    if not prepare(page, url, log, scrolls=1, quiet=True):
        return {}
    try:
        html_text = page.content()
        body_text = page.inner_text("body")
    except Exception:                                       # noqa: BLE001
        return {}
    got = attempt(html_text, body_text, " (rendered)")
    if got:
        return got
    try:
        h1 = page.eval_on_selector("h1", "e => e.innerText") or ""
    except Exception:                                       # noqa: BLE001
        h1 = ""
    try:
        main = page.eval_on_selector("main, article, [role=main]", "e => e.innerText") or ""
    except Exception:                                       # noqa: BLE001
        main = ""
    return _finish({
        "title": " ".join((h1 or _meta(html_text, "og:title")).split()),
        "description": (main or body_text).strip()[:20000],
    }, "rendered page")

# ------------------------------------------------------- fallback adapter

def collect(page, urls, log, ctx=None):
    rows = []
    debug = (ctx or {}).get("debug_dir")
    for u in urls:
        log("    open %s" % u)
        if not prepare(page, u, log):
            continue
        found = harvest_links(page, u, log)
        for f in found:
            f["board"] = urlparse(u).netloc
        log("    %d posting link(s)" % len(found))
        if not found:
            diagnose(page, u, log, debug)
        rows.extend(found)
    return rows
