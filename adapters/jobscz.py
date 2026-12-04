"""
Jobs.cz -- one search per keyword, Czech and English.

Two page layouts are in use, and on 26-30 Nov 2026 the site served both:

  OLD (www.jobs.cz, seen on 30 Nov 2026)
    * search is /prace/?q%5B%5D=<term>, 30 results a page, &page=2 for more;
    * each posting's title is the link inside an h2, pointing at
      /rpd/<id>/?searchId=... (the searchId changes on every search);
    * about a third of /rpd/ pages redirect to an employer's branded
      <employer>.jobs.cz template.

  NEW (beta.jobs.cz, seen in the 26 Nov debug page)
    * searches redirect to beta.jobs.cz/prace/?keywords[]=<term>, 25 a page;
    * result links are <employer>.jobs.cz/pd/<id>, /nabidka/<uuid>/ or
      /firma/<id>-<slug>/nabidka/<uuid>/ -- 10 of 25 were the /nabidka/ kind,
      which the adapter used to reject (Dr.Max "Group Data Scientist" among them);
    * the page carries every result as data (Next.js "flight" payload): title,
      advert language (en/cs), city, ON_SITE / PARTIALLY_REMOTE / FULL_REMOTE,
      salary, employer, publication and update dates, and the Jobs.cz
      professions the employer filed it under ("Data scientist", "Machine
      Learning Engineer", "Datový analytik"). search_payload() reads that, so
      employer, place and date no longer depend on opening the advert.

The posting page (standard frame) reads

    ...site menu...
    <title>
    Společnost
    <employer>
    <street address, town>
    Aktualizováno <date> / Odpovědět / Uložit nabídku / <share dialog> ... Poslat na e-mail
    Úvodní představení / Pracovní nabídka
    <the advert>
    Informace o pozici / ... / Požadované jazyky / Čeština (Výborná), Angličtina (Pokročilá) / ...
    <share dialog again> ... site footer

parse_detail reads that. The share dialog carries a long Czech GDPR notice
(and the Alma Career addresses in Prague), so it is cut out before the
advert is judged. "Požadované jazyky" is kept: filters.language_check reads
it as the employer's language requirement.
"""

import html as htmlmod
import json
import os
import re
from datetime import date, timedelta

from .generic import card_rows, diagnose, prepare

LINK = ("h2 a[href*='/rpd/'], h2 a[href*='/pd/'], h2 a[href*='/nabidka/'], h3 a[href*='/pd/'], "
        "a[href*='/rpd/'], a[href*='/pd/'], a[data-testid='advert-link']")
WAIT = "a[href*='/rpd/'], a[href*='/pd/'], a[href*='/nabidka/'], article[id^='advert-']"
POSTING = re.compile(r"/r?pd/\d+|/nabidka/[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
# The card is the <article>. The old selector also accepted [class*='SearchResultCard'], which
# matched the h2 title itself, so the "card" text was only the title and no employer or place was read.
CARD = "article"
PAGE_SIZE = 30

_END = ("Kontaktní údaje", "Pošleme Vám obdobné nabídky", "Dostávejte e-mailem nové nabídky")
_SKIP = ("Do 2 týdnů", "Odpovědět", "Uložit nabídku", "Odpověděli", "Aktualizováno", "Zveřejněno", "O této společnosti",
         "Máte šanci", "Na tuto nabídku", "Plat ")
_DIALOG_START = ("Odpovědět", "Uložit nabídku", "Další možnosti")
_DIALOG_END = "Poslat na e-mail"
_FOOTER = ("Webovou stránku stránku pro klienta vytvořila", "Webovou stránku pro klienta vytvořila", "Powered by Alma Career",
           "Nahlásit nezákonný obsah", "VŠECHNY POZICE", "Další pozice v této společnosti", "Zobrazit všechny pozice",
           "ZOBRAZIT VŠECHNY POZICE", "Všechny volné pozice", "Zpět na výpis")
_WORK_TYPE = {"FULL_REMOTE": "Remote", "PARTIALLY_REMOTE": "Hybrid", "ON_SITE": ""}

# ------------------------------------------------------------ dates in Czech

_MONTHS = {"ledna": 1, "unora": 2, "brezna": 3, "dubna": 4, "kvetna": 5, "cervna": 6, "cervence": 7, "srpna": 8,
           "zari": 9, "rijna": 10, "listopadu": 11, "prosince": 12}


def _fold(s):
    import unicodedata
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in s if not unicodedata.combining(c)).lower()


def parse_cz_date(text, today=None):
    """'dnes', 'včera', '24. listopadu', '24. 11. 2026', '2026-11-24' -> 'YYYY-MM-DD', or ''."""
    today = today or date.today()
    t = _fold(text).strip()
    if not t:
        return ""
    if t.startswith(("dnes", "today")):
        return today.isoformat()
    if t.startswith(("vcera", "yesterday")):
        return (today - timedelta(days=1)).isoformat()
    m = re.search(r"pred (\d+) (dn|den)", t)
    if m:
        return (today - timedelta(days=int(m.group(1)))).isoformat()
    m = re.search(r"(\d{4})-(\d{2})-(\d{2})", t)
    if m:
        return "%s-%s-%s" % m.groups()
    m = re.search(r"(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})", t)
    try:
        if m:
            return date(int(m.group(3)), int(m.group(2)), int(m.group(1))).isoformat()
        m = re.search(r"(\d{1,2})\.\s*([a-z]+)(\s+(\d{4}))?", t)
        if m and m.group(2) in _MONTHS:
            year = int(m.group(4)) if m.group(4) else today.year
            d = date(year, _MONTHS[m.group(2)], int(m.group(1)))
            if not m.group(4) and d > today:           # "28. prosince" read in January
                d = date(year - 1, d.month, d.day)
            return d.isoformat()
    except ValueError:
        return ""
    return ""

# --------------------------------------------------- the new layout's data


def _flight(html_text):
    """The Next.js flight payload of a page, as one string ('' when there is none)."""
    out = []
    for c in re.findall(r'self\.__next_f\.push\(\[1,"(.*?)"\]\)\s*</script>', html_text or "", re.S):
        try:
            out.append(json.loads('"' + c + '"'))
        except ValueError:
            try:
                out.append(json.loads('"' + c.replace("\\'", "'").replace("\\x", "\\u00") + '"'))
            except ValueError:
                continue
    return "".join(out)


def _article_links(html_text):
    """{advert uuid: the result's link} from <article id="advert-<uuid>"> ... <a href=...>."""
    links = {}
    for m in re.finditer(r'<article[^>]*\bid="advert-([0-9a-f-]{36})"(.*?)</article>', html_text or "", re.S):
        h = re.search(r'<a[^>]+href="([^"]+)"', m.group(2))
        if h:
            links[m.group(1)] = htmlmod.unescape(h.group(1))
    return links


def _salary(s):
    if not isinstance(s, dict) or not (s.get("min") or s.get("max")):
        return ""
    fmt = lambda v: "{:,}".format(int(v)).replace(",", " ")      # noqa: E731
    lo, hi = s.get("min"), s.get("max")
    amount = fmt(lo) + ("–" + fmt(hi) if hi and hi != lo else "") if lo else fmt(hi)
    per = {"MONTH": "month", "YEAR": "year", "HOUR": "hour"}.get(str(s.get("period") or "").upper(), "")
    return "%s %s%s" % (amount, s.get("currency") or "", "/" + per if per else "")


def search_payload(html_text, base="https://www.jobs.cz"):
    """
    (rows, total) from a new-layout search page, or ([], None) on the old layout.
    Rows carry everything the card shows plus the advert language and professions.
    """
    flight = _flight(html_text)
    i = flight.find('"currentPageItems":')
    if i < 0:
        return [], None
    try:
        items, _ = json.JSONDecoder().raw_decode(flight, i + len('"currentPageItems":'))
    except ValueError:
        return [], None
    m = re.search(r'"totalItems":(\d+)', flight)
    total = int(m.group(1)) if m else None
    links = _article_links(html_text)
    rows = []
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict):
            continue
        adv = it.get("advert") or {}
        meta = it.get("metadata") or {}
        comp = it.get("company") or {}
        ext = it.get("extended") or {}
        dep = it.get("deprecated") or {}
        uuid = meta.get("advertId") or ""
        rid = dep.get("recruitmentId")
        url = links.get(uuid) or (ext.get("careerPage") or {}).get("url") or ("%s/nabidka/%s/" % (base, uuid) if uuid else "")
        if url.startswith("/"):
            url = base + url
        title = " ".join(str(adv.get("title") or "").split())
        if not url or not title:
            continue
        wl = adv.get("workLocation") or {}
        places = [p.get("label") or p.get("city") for p in (wl.get("places") or []) if isinstance(p, dict)]
        kind = _WORK_TYPE.get(str(wl.get("type") or ""), "")
        where = [kind] + places + (["Czechia"] if kind == "Remote" else [])
        professions = [str(x) for x in (adv.get("professionTitles") or [])]
        rows.append({
            "title": title,
            "company": str(comp.get("publicName") or ""),
            "location": " | ".join(w for w in where if w),
            "badges": [],
            "url": url,
            "keyUrl": "https://www.jobs.cz/rpd/%s/" % rid if rid else "",
            "raw": " | ".join(x for x in [title, str(comp.get("publicName") or ""), " / ".join(places), kind,
                                          "professions: " + ", ".join(professions) if professions else ""] if x),
            "board": "jobs.cz",
            "datePosted": str(meta.get("publishedAt") or "")[:10],
            "dateUpdated": str(meta.get("updated") or "")[:10],
            "advertLanguage": str(adv.get("language") or ""),
            "professions": professions,
            "salary": _salary(adv.get("salary")),
            "promoted": bool((it.get("searchInfo") or {}).get("isPromoted")),
        })
    return rows, total


def _key_for(url):
    """Old-layout key for a branded /pd/<id> link, so a posting keeps its key whichever layout served it."""
    m = re.search(r"/r?pd/(\d+)", url or "")
    return "https://www.jobs.cz/rpd/%s/" % m.group(1) if m else ""


def _labelled(lines):
    """Card or page lines like 'Lokalita' ':' 'Praha-Chodov' or 'Název firmy: R4U s.r.o.' -> {label: value}."""
    out = {}
    labels = {"lokalita": "location", "nazev firmy": "company", "adresa": "location", "location": "location",
              "misto vykonu prace": "location", "misto prace": "location", "pracoviste": "location",
              "companyname": "company", "spolecnost": "company"}
    for i, l in enumerate(lines):
        m = re.match(r"^\s*([^:]{3,25}?)\s*:\s*(.*)$", l)
        key = _fold(m.group(1)).strip() if m else _fold(l).strip()
        if key not in labels or labels[key] in out:
            continue
        val = (m.group(2) if m else "").strip()
        j = i + 1
        while not val and j < len(lines) and j <= i + 2:
            val = lines[j].strip().lstrip(":").strip()
            j += 1
        if val and len(val) < 120:
            out[labels[key]] = val
    for l in lines:
        m = re.match(r"^\s*(Aktualizováno|Zveřejněno|Přidáno)\s+(.+)$", l)
        if m and "date" not in out:
            out["date"] = parse_cz_date(m.group(2))
    return out

# ------------------------------------------------------------ posting page


def _cut_dialogs(lines):
    """Drop every 'Odpovědět ... Poslat na e-mail' share-dialog block (it holds a long Czech GDPR notice)."""
    out, skipping = [], False
    for l in lines:
        if not skipping and l.startswith(_DIALOG_START):
            skipping = True
        if skipping:
            if l == _DIALOG_END:
                skipping = False
            continue
        out.append(l)
    return out if len(out) > 5 else [l for l in lines if not l.startswith(_DIALOG_START)]


def _branded_company(html_text, text):
    t = (text or "").replace("\xa0", " ")
    for pat in (r"CompanyName:\s*([^\n|]{2,80})", r"kariérní\s+prezentaci\s+společnosti\s+(.+?)\s+na\s+pracovním\s+portálu",
                r"©\s*\d{4}\s+([^|\n]*?[A-Za-zÁ-ž][^|\n]*?)\s+Powered by Alma Career"):
        m = re.search(pat, t)
        if m and re.search(r"[A-Za-zÁ-ž]{2}", m.group(1)):
            name = re.split(r"\.?\s+(?:Všechna práva|All rights)", m.group(1))[0]
            return " ".join(name.split()).strip(" ,")
    m = re.search(r'<meta[^>]+property=["\']og:site_name["\'][^>]+content=["\']([^"\']+)', html_text or "", re.I)
    if m and "jobs.cz" not in m.group(1).lower():
        return htmlmod.unescape(m.group(1)).strip()
    # the employer's own subdomain (kaufland.jobs.cz): the commonest one on the page that is not the site's own
    subs = [x for x in re.findall(r'https?://([a-z0-9-]+)\.jobs\.cz/', html_text or "")
            if x not in ("www", "beta", "my", "static", "img", "cdn", "assets", "media", "api")]
    if subs:
        return max(set(subs), key=subs.count).replace("-", " ").title()
    return ""


def _branded_location(lines):
    lab = _labelled(lines[:60]).get("location")
    if lab:
        return lab
    for l in lines[:40]:
        if re.search(r"Alma Career|IČO|Menclova", l):
            continue
        m = re.search(r"\b\d{3} ?\d{2},?\s+([A-ZÁČĎÉĚÍŇÓŘŠŤÚŮÝŽ][^\n,|]{2,40})", l)
        if m:
            return m.group(0).strip()
    return ""


def parse_detail(html_text, text):
    lines = [l.strip() for l in (text or "").split("\n")]
    nonempty = [l for l in lines if l]
    out = {}
    if "Společnost" in nonempty:
        i = nonempty.index("Společnost")
        if i > 0:
            out["title"] = nonempty[i - 1]
        head = nonempty[i + 1:i + 12]
        rest = [l for l in head if not l.startswith(_SKIP) and l != "Pracovní nabídka"]
        if rest:
            out["company"] = rest[0]
        if len(rest) > 1 and len(rest[1]) < 120 and not rest[1].startswith(("Úvodní představení", "Kam vám")):
            out["location"] = rest[1]
        d = _labelled(head).get("date")
        if d:
            out["datePosted"] = d
        body = _cut_dialogs(nonempty[i + 1:])
        # the advert starts after "Pracovní nabídka" (or the company intro before it)
        for marker in ("Úvodní představení", "Pracovní nabídka"):
            if marker in body[:40]:
                body = body[body.index(marker) + 1:]
                break
        else:
            body = body[2:]
    else:
        if not re.search(r"Alma Career|jobs\.cz", (html_text or "") + " " + (text or "")):
            return None                   # not a Jobs.cz page at all
        # an employer's branded template: no fixed frame, but the same Alma Career footer
        body = _cut_dialogs(nonempty)
        out["company"] = _branded_company(html_text, text)
        loc = _branded_location(body)
        if loc:
            out["location"] = loc
        d = _labelled(body[:40]).get("date")
        if d:
            out["datePosted"] = d
    end = len(body)
    for j, l in enumerate(body):
        # the site's own footer ends the advert wherever it is; navigation words also open some
        # templates ("Zpět na výpis pozic" above the title), so those count only further down
        if j > 0 and ("Powered by Alma Career" in l or "Alma Career Czechia" in l or l.startswith(_END)
                      or l.startswith(("Webovou stránku", "Nahlásit nezákonný obsah"))):
            end = j
            break
        if j > 5 and (l.startswith(_FOOTER) or l.startswith("Alma Career")):
            end = j
            break
    out["description"] = "\n".join(body[:end])
    if not out.get("company"):
        # Branded templates omit the employer line, but the page's canonical
        # address is /fp/<employer-slug>-<id>/<posting id>/.
        m = re.search(r"/fp/([a-z0-9-]+?)-\d+/\d+", html_text or "")
        if m:
            out["company"] = m.group(1).replace("-", " ").title()
    return {k: v for k, v in out.items() if v}

# ------------------------------------------------------------ the search


def _card_fields(rows):
    """Old layout: employer, place and date from the card's labelled lines, never guessed from line order."""
    for r in rows:
        lines = [l.strip() for l in (r.get("raw") or "").split(" | ") if l.strip()]
        lab = _labelled(lines)
        r["company"] = lab.get("company", "")
        r["location"] = lab.get("location", "")
        if lab.get("date"):
            r["datePosted"] = lab["date"]
        r["keyUrl"] = _key_for(r["url"])
    return rows


def collect(page, urls, log, ctx=None):
    """
    23 Nov 2026: every search came back "no results". The speed-up of 19 Nov
    waited only 3.5 seconds for results, which is not enough on the first
    visit (the cookie dialog has to be dismissed and the list re-drawn), and
    the same change had silenced the diagnosis of an empty page -- so the
    whole channel failed without saying so.

    Now: the first page gets the full, patient wait; later pages go fast only
    once a page has actually produced results; an empty page is re-read the
    slow way before it is believed; and if the first three searches are all
    empty the channel stops and says it is broken rather than "no results".

    1 Dec 2026: on the new layout the results are read from the page's data
    (search_payload); the links on the page are only the fallback.
    """
    rows, seen = [], set()
    debug = (ctx or {}).get("debug_dir")
    exhausted = set()            # search terms whose results ran out before the next page
    skipped = worked = empty_run = 0
    layouts = {"data": 0, "links": 0}
    for u in urls:
        base = u.split("&page=")[0]
        if base in exhausted:
            skipped += 1
            continue
        m = re.search(r"&page=(\d+)", u)
        page_no = int(m.group(1)) if m else 1
        short = u.replace("https://www.jobs.cz", "")[:66]
        found, total = [], None
        for attempt in ("fast", "slow") if worked else ("slow",):
            if not prepare(page, u, log, wait_for=WAIT, scrolls=1, quiet=True, fast=(attempt == "fast")):
                break
            try:
                html_text = page.content()
            except Exception:                               # noqa: BLE001
                html_text = ""
            host = re.match(r"https?://([^/]+)", page.url or u)
            found, total = search_payload(html_text, "https://" + (host.group(1) if host else "www.jobs.cz"))
            if found:
                layouts["data"] += 1
                break
            found = _card_fields([r for r in card_rows(page, LINK, u, "jobs.cz", CARD) if POSTING.search(r["url"])])
            if found:
                layouts["links"] += 1
                break
        new = []
        for r in found:
            k = r.get("keyUrl") or r["url"].split("?")[0]
            if k in seen:
                continue
            seen.add(k)
            r["needsDetail"] = True
            new.append(r)
        if not new or (total is not None and page_no * max(len(found), 1) >= total):
            exhausted.add(base)   # a page that only repeats (or is empty) is the last; so is one that reaches the total
        if found:
            worked += 1
            empty_run = 0
            log("    %-66s %3d result(s), %3d new%s" % (short, len(found), len(new), "" if total is None else "  (of %d)" % total))
            rows.extend(new)
            continue
        empty_run += 1
        if not worked and empty_run >= 3:
            log("    %-66s   nothing" % short)
            log("    ! Jobs.cz gave nothing for its first %d searches, including common terms. That is the" % empty_run)
            log("    ! channel failing, not the market. What the page actually was:")
            diagnose(page, u, log, debug or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "out", "debug"))
            log("    ! Stopping this channel. Send the lines above (and out/debug/) to get it fixed.")
            return rows
        if debug:
            diagnose(page, u, log, debug)
        log("    %-66s   no results" % short)
    if skipped:
        log("    (%d later page(s) skipped: their search had already run out of results)" % skipped)
    log("    layout: %d page(s) read from the page data (new layout), %d from the links (old layout)" % (layouts["data"], layouts["links"]))
    return rows
