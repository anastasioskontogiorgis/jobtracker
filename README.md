# jobtracker

A local job-search assistant. It sweeps job boards and employers' own job lists, filters out postings that do not fit, ranks the rest, checks whether each one is still open, also keeps the postings worth pursuing and statistics in a small application tracker. Everything runs on local machine. Search settings, review decisions and the application pipeline live in plain JSON files.

It was built for a data science, machine learning and research job search based in Prague, so the shipped configuration reads Czech boards, European remote boards and around sixty employers' applicant-tracking systems. The rules and the ranking are configurable, and new boards can often be added by editing a JSON file, so the same pipeline can be pointed at another field or another country.

## Contents

1. [What it does](#what-it-does)
2. [Quick start](#quick-start)
3. [Repository layout](#repository-layout)
4. [Adding your own information](#adding-your-own-information)
5. [Workflow](#workflow)
6. [How a sweep works](#how-a-sweep-works)
7. [The checks](#the-checks)
8. [Is it still open?](#is-it-still-open)
9. [The ranking](#the-ranking)
10. [Boards and adapters](#boards-and-adapters)
11. [Data files and the local API](#data-files-and-the-local-api)
12. [Testing and replaying a sweep](#testing-and-replaying-a-sweep)
13. [Limitations](#limitations)
14. [Responsible use](#responsible-use)
15. [Ideas for further work](#ideas-for-further-work)

## What it does

The app has five tabs, served at `http://127.0.0.1:8765` by `serve.py`.

| Tab | Purpose |
|---|---|
| Review | The queue from the latest sweep, best match first. Each posting can be starred, dismissed (with a reason) or promoted into the pipeline, one at a time or in bulk. A sweep can be started from here. |
| Pipeline | The applications being pursued, with status, deadline, notes and the full advert text saved at the time, since postings disappear. |
| Sweeps | Per-board results of each sweep: how many postings were collected, at which stage the rest were filtered out, why postings were dismissed, and whether the staleness estimate is separating live postings from dead ones. |
| Channels | Every board in `data/channels.json`, how it is read, and what to check by hand. |
| Patterns | Where applications stand, by company type and advertised level, and what rejected applications asked for. |

A sweep never writes to the pipeline directly. It writes `out/latest.json`, which the Review tab shows; promotion into the pipeline is always a decision made in the app.

## Quick start

Python 3.8 or later is required. The app and its server use only the standard library; the sweep needs Playwright, because many boards either block plain HTTP clients or render their listings in the browser.

```bash
git clone <this repository> jobtracker
cd jobtracker
pip install -r requirements.txt
playwright install chromium

cp data/profile.example.json data/profile.json   # then edit it, see below
python3 serve.py                                  # open http://127.0.0.1:8765
```

From the Review tab, "Run quick sweep" searches the core terms on the first page of each board and takes a few minutes. "Run full sweep" reads every board and every search term and takes 15 to 30 minutes, mostly because some boards ask for several seconds between requests. The same sweeps can be run from a terminal:

```bash
python3 sweep.py --list              # boards, how each is read, and the search terms
python3 sweep.py --all --quick       # quick sweep
python3 sweep.py --all               # full sweep
python3 sweep.py --channel jobscz    # one board only
```

Until `data/profile.json` exists, the sweep and the server fall back to `data/profile.example.json` and say so in the log.

## Repository layout

```
index.html              the app (single page, no build step)
serve.py                local server: storage, review decisions, runs sweeps in the background
sweep.py                collect -> filter -> read adverts -> rank -> check still open -> out/latest.json
filters.py              every filtering rule and the ranking, in one file
verify.py               stale-risk estimate and the employer's own posting
taste.py                what past promote and dismiss decisions say about a new posting
replay.py               re-judge a saved sweep with the current rules, without scraping again
adapters/               one module per way of reading a board (sitemap, JSON feed, HTML listing,
                        RSS, applicant-tracking systems, Hacker News, browser-only boards)
tests/                  regression tests for the rules, the adapters and the staleness check
data/profile.example.json   search profile template (copy to data/profile.json)
data/channels.json      the boards and how each is read
data/companies.json     employers whose own job lists are read directly
out/                    created by the first sweep: latest.json, dated candidate files,
                        review.json (decisions), history.json, cached employer lists, debug dumps
```

`data/profile.json`, `data/applications.json`, `data/backups/` and `out/` are listed in `.gitignore`, so personal settings, the pipeline and review decisions are not committed.

## Adding your own information

### The search profile (`data/profile.json`)

Copy `data/profile.example.json` to `data/profile.json` and edit it. Every section is optional; a section that is left out keeps the built-in defaults.

**`languages`** gives a level from 1 to 6 for each language (1 basic, 2 elementary, 3 intermediate, 4 advanced, 5 excellent, 6 native). Any language at level 4 or above counts as a working language, so a posting asking for it is not dropped as "needs another language". Czech is handled in more detail, because the Czech boards state language requirements in structured fields: a posting is dropped when it asks for more Czech than the stated level, from intermediate upwards. Below level 4, an advert written in Czech is kept only if it shows English or international signals (see [Language](#language)). At level 4 or above, Czech adverts are treated like English ones.

```json
"languages": { "english": 6, "czech": 1, "german": 4 }
```

**`focus`** defines what the ranking rewards. `primary` and `applied` are lists of regular expressions matched against the lower-cased, accent-free title and advert. A primary-focus match in the title earns up to 15 of the 22 focus points, matches in the advert text fewer; applied-focus matches earn up to 6; an advert that values a PhD or a research record earns 4. The defaults favour reinforcement learning, multi-agent and autonomous systems (primary) and forecasting, causal inference and experimentation (applied). `llmPenalty` controls whether adverts centred on large language models are ranked down; set it to `false` if those are the target.

```json
"focus": {
  "primary": ["supply chain", "demand (planning|forecast)", "inventory optimi[sz]ation"],
  "applied": ["forecast", "time[- ]series", "causal", "a/b test"],
  "llmPenalty": false
}
```

**`seniority`** has one switch. Lead, principal, staff, head, manager and director titles are always dropped, as are junior and intern titles. `"keepSenior": true` (the default) keeps plain "Senior" titles in a separate, lower-ranked group; `false` drops them.

**`scoring`** holds keyword weights. `positive` keywords feed the "Keywords" part of the score (at most 12 of 100 points, a match in the title counting twice). `negative` keywords are subtracted as the "Gaps" penalty, which suits tools or requirements you do not have, for example `"databricks": -4`.

**`searchTerms`** lists the terms sent to boards that search by keyword: `core` (every sweep, including quick ones), `broad` (full sweeps), `cz` (Czech terms for the Czech boards), and `api` / `apitags` for the remote-job feeds. Boards read in full from a sitemap or listing (StartupJobs, Cocuma, Jobstack, ResearchJobs) do not use search terms; every posting on them goes through the filters.

### Target employers

An employer added to the Pipeline with status "Target" (a company to approach speculatively) is marked as a target company. Its postings earn the full employer points in the ranking, are never suggested for dismissal, and show a "target company" tag in the queue.

### Boards and employers

`data/channels.json` lists every board. Each entry has a `fetch` block saying which adapter reads it and how, an optional `search` block with URL templates, and `filters` such as `"assume": "cz"` (postings without a parsed location are on a Czech board) or `"requireRemote": true` (keep only remote roles). `data/companies.json` lists employers whose Greenhouse, Lever, Ashby, Workable or Recruitee job lists are read directly. Both files ship with a Prague-oriented selection; see [Boards and adapters](#boards-and-adapters) for adding entries.

### Rules that are still in code

The role vocabulary (which titles count as data science, machine learning, research or analyst roles), the location rules (Prague, Czech towns, remote scope) and the Czech-language patterns are in `filters.py`. They are grouped into named, commented regular-expression lists (`STRONG`, `WEAK`, `HARD_EXCLUDE`, `PRAGUE`, `CZ`, `EU_SCOPE` and so on), so a different field or city is mostly a matter of editing those lists. After any change, add a case to `tests/test_filters.py` and run the tests.

## Workflow

1. **Sweep.** Run a quick sweep on most days and a full sweep once or twice a week. The log streams into the Review tab. Each sweep ends by checking that what it kept is still open, which `--no-verify` skips.
2. **Review the queue.** Postings are ordered by score, with those that look stale pushed down. Hovering a row shows the key facts (employer, place, language, level, salary and deadline when stated, why it ranks, whether it looks open), so many postings can be decided without opening them. The chips above the queue narrow it: core roles, wider net, Senior titles, Czech adverts, relocation, primary focus, looks live, unverified, stale risk, LLM-heavy, gigs, suggested dismissals and others.
3. **Decide.** Tick rows (shift-click ticks a range, `a` ticks everything shown), then promote, star or dismiss. Dismissing asks for a reason in one keystroke; "no reason" is allowed. Every action can be undone, and Sweeps → "Recently dismissed" can restore a posting.
4. **Look at what the rules removed.** "Filtered out by the rules" at the bottom of the Review tab lists dropped postings with the stage and reason. "Rescue" puts one into the queue anyway. A good posting in that list means a rule needs fixing.
5. **Track applications.** In the Pipeline tab, promoted postings carry their advert text, link and notes; status, deadline and contact can be edited there.

Keyboard: `j`/`k` move, `space` ticks, `a` ticks all, `Enter` opens, `s` stars, `p` promotes, `x` dismisses (then `1` to `9` for the reason), `o` opens the posting, `Esc` clears.

A dismissed posting does not come back. A posting that is neither dismissed nor promoted stays in the queue, marked new only on the day it first appeared. Decisions are stored in `out/review.json`, keyed by posting URL, so they survive later sweeps.

## How a sweep works

```
collect  -> gate on the card  -> read the posting page -> gate again -> language -> deduplicate -> rank -> still open?
```

1. **Collect.** Each board in `data/channels.json` is read by its adapter: a sitemap, a JSON feed, an RSS feed, HTML listing pages, a keyword search in a headless browser, or an employer's applicant-tracking system.
2. **Gate on the card.** The role, seniority and location checks run on whatever the listing shows. Postings that clearly fail are dropped before any further request is made.
3. **Read the posting page.** For survivors that need it, the posting's own page is read (at most 400 per sweep, `--max-details` to change) for the real title, employer, address and advert text. Structured data (JSON-LD) is preferred, then a board-specific parser, then the rendered page.
4. **Gate again** on the full information, and add the field check for research posts.
5. **Language check** on the advert text.
6. **Deduplicate.** The same advert re-posted under a new id, or found on two boards, is shown once with "also posted N more times". Postings already in the pipeline are set aside.
7. **Rank** each survivor from 0 to 100.
8. **Still open?** `verify.py` estimates a stale risk for each queued posting and removes any that are positively closed.

Every dropped posting is kept in the output with its stage and reason, which is what the Sweeps tab and the "Filtered out" list show.

## The checks

### Role

Titles are first normalised: accents removed, Czech gendered forms ("Datový/á analytik/čka (m/ž)") reduced to one form. A **strong** match (data scientist, machine learning, research scientist or engineer, postdoc, statistician, datový analytik, pricing or BI analyst, and similar) is a target role on its own. A **weak** match (AI, research, algorithm, optimisation, simulation) counts only if nothing in the title says the role is really sales, backend development, support or similar. Some roles are always out: recruiting, product management, QA, front-end, SAP, DevOps and MLOps-only roles, pure data engineering, project management. "R&D" alone is treated as a department name, not a role.

Titles that fail but describe adjacent technical work touching machine learning, research, quantitative or scientific methods are kept in a **wider net** tier, ranked lower and shown under their own chip. On Jobs.cz, a title that says nothing specific but is filed by the employer under a data profession ("Data scientist", "Datový analytik", "Statistik") also goes into the wider net.

### Seniority

Lead, principal, staff, head, chief, director, manager, CTO, co-founder and level III or above are dropped. Junior, intern, trainee, graduate and "absolvent" titles are dropped, with exceptions for research titles where "junior" means something else ("Junior Researcher" is a postdoc title at Czech Academy of Sciences institutes; "Junior Quant Researcher" is a common first title after a PhD). Titles open to two levels ("Senior/Medior", "Mid/Senior") are kept. Plain "Senior" titles are kept in their own lower-ranked group unless the profile says otherwise. A board's "Junior" badge counts; a "Senior" badge on an ordinary title is kept and flagged.

### Location

The defaults keep Prague and hybrid Prague, remote roles with Czechia, the EU, Europe or EMEA in scope, and, for research posts, anywhere in Czechia. On-site roles elsewhere in Czechia (recognised from town names and postcodes) or abroad are dropped. A remote role restricted to a list of countries without Czechia is dropped; a remote role whose scope is not stated is kept and flagged "eligibility?". Some boards set an assumption in `channels.json`: `"assume": "remote"` for remote-only boards, `"assume": "cz"` for Czech boards, `"assume": "abroad"` for research boards whose postings are kept as relocation options.

### Field (research posts)

A research post whose title or institute names an unrelated discipline (structural biology, chemistry, law, history and so on) is dropped unless its advert has substantial machine-learning content, in which case it is kept and marked "ML applied in another field".

### Language

The language check reads the advert text, not the page around it, because an English advert on a Czech board sits inside Czech menus and footers. Whether an advert is "written in Czech" is decided by which language's function words dominate, together with letters only Czech uses.

In order:

1. The boards' structured language fields are read as requirements: Jobs.cz "Požadované jazyky" ("Čeština (Výborná), Angličtina (Pokročilá)") and Jobstack "Jazyky" ("Česky – domluvit se"). Czech above the profile's level, from intermediate upwards, drops the posting.
2. A Czech requirement stated in the prose ("plynulá čeština", "fluent Czech", "Czech required", "češtinu (podmínka)") drops the posting. A requirement softened in the same clause ("Czech is a plus", "znalost češtiny výhodou") does not.
3. An advert written in German, French, Spanish or Portuguese, or Polish is dropped as needing that language, unless the profile lists it.
4. An advert written in Czech is kept, in the lower-ranked "Czech adverts" group, only if it shows an English or international signal: the board lists English and not Czech, English is used at work (presenting, meetings, a C1 level), the team or environment is international, or part of the advert is in English. A bare "znalost AJ" (some English) or "part of an international group" does not count. Research posts are exempt and are kept with a note, since university groups often advertise in Czech and work in English.
5. Everything else passes, with a note saying whether English is stated as the working language.

## Is it still open?

Every posting in the queue gets a stale risk from 0 to 100%, an estimate that it has expired, been filled, or is an evergreen advert with no real vacancy. The evidence is listed when a row is opened.

| Evidence | Effect |
|---|---|
| Posting page gone (404/410), or says the offer has expired or the position is filled | closed, removed from the queue |
| Page loads but shows something else (a board's soft 404) | strongly up |
| Stated application deadline passed, or still ahead | strongly up, or down |
| The employer's own posting (linked from the advert) is up, or gone | strongly down, or up |
| The job is on, or missing from, the employer's public Greenhouse, Lever or Ashby list | strongly down, or up |
| Age over 30, 60 or 120 days, or no date at all | up, increasingly |
| "Always hiring", "talent pool", "future opportunities", reposted | up |
| Republished by a staffing or AI-interview platform with no employer named | up |
| Earlier postings from this employer were dismissed as stale or ghost | up |

Each row shows "looks live" (something positively confirmed it), "unverified" (nothing bad found, nothing confirmed), or "stale? N%". For postings found on aggregators, the check also looks for the employer's own posting, and when it finds one the row links to it, so applications go to the original. "Re-check all" in the Review tab, or `python3 verify.py`, runs the check without a sweep.

## The ranking

The score orders the queue; it is a triage aid, not a judgement of fit. It is built from named parts so the app can show why each posting sits where it does ("Why it ranks" under each row).

| Part | Max | What earns it |
|---|---|---|
| Role | 26 | core role title 26; adjacent engineering role 19; analyst role 11; gig or expert-pool platform 9; wider-net role 7 |
| Focus | 22 | primary-focus terms in the title or advert; applied-focus terms; a PhD or research record valued |
| Keywords | 12 | overlap with the profile's positive keywords |
| Level | 8 | mid-level stated; mixed levels; not stated; 0 for a plain Senior title |
| Location | 10 | Prague; remote with Europe in scope (6 if only an aggregator says so); research post elsewhere in Czechia; Czech board with the town unknown; remote with eligibility unconfirmed |
| Language | 8 | English stated as the working language; advert in English; Czech advert kept for its signals |
| Employer | 6 | target company; startup board; research post |
| Freshness | 8 | posted within a week, three weeks, six weeks |
| LLM | 0 to −14 | LLM-centred role (−7 if it welcomes general ML researchers); a mention without primary-focus content −4 |
| Gaps | 0 to −8 | negative keywords from the profile found in the advert |
| History | 0 to −12 | earlier postings from this employer dismissed for fit or interest |
| Your decisions | −5 to +5 | similarity to what was promoted or dismissed before (`taste.py`) |
| Senior, Czech advert | −5 each | the two lower-ranked groups |

The default order in the Review tab is the score minus a penalty that grows with stale risk above 35%.

**Learning from decisions.** `taste.py` treats every promote and dismiss as a labelled example. Once there are at least eight of each, it compares how often each title word, employer and board appears among promoted and dismissed postings (smoothed log-odds) and nudges new postings by up to five points either way, naming the words responsible. Generic words are ignored, dismissals for staleness or duplication do not count, and it never counts against a posting in the primary focus.

**Suggested dismissals.** The app marks postings it would dismiss, with the reason it would record: LLM-centred with no opening for general ML researchers, another field, an expert-pool platform like ones dismissed before, a wider-net role with little matching, or a very low score. "Tick N suggested dismissals" selects them; nothing is dismissed without confirmation.

## Boards and adapters

The shipped `data/channels.json` reads the following.

| Board | How it is read |
|---|---|
| Employers' own job lists (about 60) | Greenhouse, Lever, Ashby, Workable and Recruitee public APIs, from `data/companies.json` |
| StartupJobs.cz | its sitemap, which lists every live offer with the title in the URL |
| Jobs.cz | one search per term in English and Czech; on the current site layout, each result's employer, city, work type, advert language, dates and professions are read from data embedded in the search page |
| Built In (Prague) | one search per term in two categories |
| Cocuma, Jobstack.it | every listing page |
| ResearchJobs.cz | its sitemap, five seconds between requests as the site asks |
| Working Nomads, Jobicy, Himalayas, Remote OK, Arbeitnow, 4 Day Week | public JSON feeds |
| We Work Remotely, NoDesk | RSS feeds |
| JustJoin.it | AI and data categories, remote roles only |
| Hacker News "Who is hiring" | the monthly threads through the Algolia API |
| ELLIS, Open Robotics | research job listings, kept as relocation options |
| foorilla | in a browser, best effort |

Boards whose robots.txt closes job pages to automated clients (EURAXESS, Jobgether, Welcome to the Jungle and others) are listed as manual channels in the Channels tab and are not swept.

**Adding a board without code.** Three shapes need only an entry in `data/channels.json`:

- `"adapter": "sitemap"` with a `linkPattern`, for a sitemap whose URLs contain the job titles;
- `"adapter": "jsonapi"` with an `api` block naming the list and the fields (title, company, URL, location, description, date), for a public JSON feed;
- `"adapter": "listing"` with a `linkPattern` and optionally `pageTemplate` and `pages`, for plain HTML listing pages.

An RSS feed uses `"adapter": "rss"`. Copy an existing entry of the same kind as a starting point. Other boards need a small adapter module in `adapters/`; `adapters/__init__.py` lists the interface.

**Adding an employer.** Open the employer's careers page and see where a job link points (`job-boards.greenhouse.io/<slug>`, `jobs.lever.co/<slug>`, `jobs.ashbyhq.com/<slug>`, `apply.workable.com/<slug>`, `<slug>.recruitee.com`), then add a line to `data/companies.json`. Employers found by the staleness check on one of these systems are added automatically.

**When a board returns nothing.** `python3 sweep.py --channel <id> --debug` diagnoses each empty page (a consent or bot wall, a wrong URL, a page that never rendered, or a broken selector) and saves its HTML and a screenshot to `out/debug/`.

## Data files and the local API

`data/applications.json` holds the pipeline as one object with an `applications` array. Each entry keeps the full advert text under `adText`, because postings are taken down and a rejection is easier to learn from when the advert can still be read. Every write is atomic, and the previous file is first copied into `data/backups/`.

`serve.py` exposes the pipeline and the review queue over a small REST API, on `127.0.0.1:8765` by default (`--host` and `--port` change it):

```bash
curl localhost:8765/api/applications
curl -X PATCH -H 'content-type: application/json' \
     -d '{"status":"Interviewing"}' localhost:8765/api/applications/<id>
curl localhost:8765/api/review
```

`PUT` and `PATCH` create the entry if the id does not exist. Sweep output is in `out/`: `latest.json` (the queue, dismissed and dropped postings, and the per-board funnel), a dated `candidates-<date>.json` per sweep, `review.json` (decisions), `history.json` (funnel history) and `employers.json` (a cache of employers' job lists).

## Testing and replaying a sweep

```bash
python3 tests/test_filters.py     # role, seniority, location, language, field rules and the ranking
python3 tests/test_adapters.py    # JSON feeds, RSS, applicant-tracking systems, Jobs.cz parsing
python3 tests/test_verify.py      # the staleness estimate
```

The tests need no network. Most cases come from real postings that were once misjudged, each with a comment saying what went wrong.

`replay.py` re-judges a saved sweep with the current rules, without contacting any board:

```bash
python3 replay.py                                   # out/latest.json: what would change, and why
python3 replay.py out/candidates-2026-11-30.json    # any saved sweep
python3 replay.py --apply                           # make the result the Review tab's queue
```

It prints the queue size before and after, the per-board mix of the top 50, and every posting that would move in or out with the reason. `--apply` keeps the previous file as `out/latest-before-replay-<time>.json`. Postings that now pass on their title but whose advert was never read are judged on the title alone and marked "title only" until the next sweep reads them.

## Limitations

- **Boards change.** Adapters that read rendered pages break when a site is redesigned. Sitemaps and JSON feeds last longer than CSS selectors, which is why they are preferred, but any board can stop working. An empty board is reported in the log rather than silently treated as "no jobs".
- **Some adapters are less tested than others.** foorilla, ELLIS and Lever's EU host were built against the pages' known structure and only partly confirmed against the live sites.
- **Rules are heuristics.** Role, seniority, location and language are judged with regular expressions. They will sometimes drop a good posting or keep a poor one; the "Filtered out" list and "Rescue" exist for that reason, and `replay.py` shows the effect of any change.
- **Language detection is approximate.** Bilingual adverts, very short adverts and adverts whose language requirement is only implied can be misjudged. Aggregators' summaries ("English required") do not rule out a second required language, so the employer's own posting should be read before applying.
- **Eligibility claims on aggregators are unreliable.** Remote boards' country lists are often wider than the employer's real scope. The ranking discounts them, but eligibility still has to be confirmed on the employer's page.
- **The stale-risk estimate is an estimate.** It cannot see every closed posting, especially on sites that block plain requests ("unverified").
- **Coverage is bounded.** Several large boards (LinkedIn among them) cannot be swept, some boards' search results are capped at one page, and some employers use systems without a public job list. Those are listed in the Channels tab and in `data/companies.json` under `notOnThese` for manual checking.
- **The defaults are regional.** The location rules, Czech-language handling and board list assume a search based in Prague. Elsewhere they need editing.
- **Single user, local only.** There is no authentication, and the server listens on `127.0.0.1` by default. It is not designed to be exposed to a network.

## Responsible use

The adapters prefer the routes boards offer for machines: sitemaps, public JSON and RSS feeds, and applicant-tracking APIs. Boards whose robots.txt closes job pages to automated clients are not swept. Requests are paced, crawl delays published by a site are honoured, and a feed that answers HTTP 429 is waited out before retrying. Please keep to these principles when adding boards, check each site's terms of use, and run full sweeps no more often than the search needs.

## Ideas for further work

- Move the remaining role and location vocabularies from `filters.py` into the profile, so another field or country needs no code changes.
- A "still open?" check on Pipeline entries, not only on the review queue.
- Tune the stale-risk weights and the dismissal suggestions from recorded dismissal reasons.
- An optional search-API key for finding an employer's own posting when the advert has no link.
- Use the Jobs.cz search filters for advert language and profession once their URL parameters are known, to cut down the number of pages read.
- Age cut-offs for boards that never expire adverts (Jobstack's posting ids encode their creation time).
- More applicant-tracking systems (Workday, Teamtailor, SmartRecruiters, Personio).
- Notifications for postings with a deadline within ten days.
- Export of the pipeline to CSV, and import from other trackers.
