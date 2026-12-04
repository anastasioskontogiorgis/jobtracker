#!/usr/bin/env python3
"""
Regression tests for verify.py, with no network: every page and employer job
list is canned, shaped like the real ones checked on 23 Nov 2026.

    python3 tests/test_verify.py
"""
import os
import sys
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import verify as V

TODAY = date(2026, 11, 23)
fails = 0


def check(name, got, want):
    global fails
    ok = got == want if not callable(want) else want(got)
    if not ok:
        fails += 1
    print("%s  %-64s %s" % ("ok  " if ok else "FAIL", name[:64], got if not ok or len(str(got)) < 40 else ""))


AD = ("<html><head><title>%s</title></head><body><h1>%s</h1>" + "<p>You will build reinforcement learning models and "
      "evaluate them carefully with the research team. We value curiosity and rigour.</p>" * 12 + "%s</body></html>")
PAGES = {
    "https://b.test/live": (200, AD % ("ML Researcher", "Machine Learning Researcher", "")),
    "https://b.test/gone404": (404, "not here"),
    "https://www.startupjobs.cz/nabidka/1/x": (200, AD % ("Junior Data Scientist", "Junior Data Scientist", "<div>Nabídce vypršela platnost nebo již není aktuální.</div>")),
    "https://himalayas.app/companies/x/jobs/dead": (200, "<html><head><title>120,623 Remote Jobs | Himalayas</title></head><body>" + "<a>Senior React Developer</a> <a>Product Manager</a> remote jobs worldwide " * 80 + "</body></html>"),
    "https://b.test/with-link": (200, AD % ("x", "Machine Learning Researcher", '<a href="https://boards.greenhouse.io/acme/jobs/555?gh_src=abc">Apply now</a><a href="https://twitter.com/acme">tw</a>')),
    "https://boards.greenhouse.io/acme/jobs/555?gh_src=abc": (200, AD % ("x", "Machine Learning Researcher", "")),
    "https://b.test/with-dead-link": (200, AD % ("x", "Machine Learning Researcher", '<a href="https://boards.greenhouse.io/acme/jobs/1">Apply</a>')),
    "https://boards.greenhouse.io/acme/jobs/1": (200, "<html><body>jobs</body></html>", "https://job-boards.greenhouse.io/acme?error=true"),
    "https://b.test/expired-ld": (200, AD % ("x", "Machine Learning Researcher", '<script type="application/ld+json">{"@type":"JobPosting","title":"Machine Learning Researcher","validThrough":"2026-10-01","datePosted":"2026-06-01"}</script>')),
    "https://b.test/blocked": (403, ""),
    "https://b.test/shell": (200, "<html><head><title>App</title></head><body><div id=app></div></body></html>"),
}


def fetch(url, **kw):
    hit = PAGES.get(url)
    if not hit:
        return {"status": 0, "url": url, "text": "", "error": "unreachable"}
    return {"status": hit[0], "url": hit[2] if len(hit) > 2 else url, "text": hit[1], "error": "" if hit[0] < 400 else "HTTP %d" % hit[0]}


class FakeEmployers(V.Employers):
    BOARDS = {
        ("greenhouse", "acme"): {"name": "Acme", "jobs": [{"title": "Machine Learning Researcher", "url": "https://job-boards.greenhouse.io/acme/jobs/555", "id": "555", "location": "Remote", "posted": "2026-11-15"},
                                                           {"title": "Backend Engineer", "url": "https://job-boards.greenhouse.io/acme/jobs/9", "id": "9", "location": "", "posted": "2026-11-01"}]},
        ("ashby", "examplecli"): {"name": "", "jobs": [{"title": "Fullstack Data Scientist", "url": "https://jobs.ashbyhq.com/examplecli/abc", "id": "abc", "location": "", "posted": "2023-05-02"}]},
    }

    def __init__(self):
        self.d = {"boards": {}, "companies": {}}
        self.fresh = 0

    def save(self):
        pass

    def board(self, ats, slug, max_age_hours=20):
        return self.BOARDS.get((ats, slug))


def run(url, title="Machine Learning Researcher", company="Acme", kind="aggregator", **extra):
    row = {"url": url, "title": title, "company": company, "description": extra.pop("description", ""), **extra}
    return V.assess(row, kind, FakeEmployers(), fetch, extra.pop("memory", None) if False else None, TODAY)


print("=== the posting page ===")
h = run("https://b.test/gone404"); check("404 is closed", (h["closed"], h["level"], h["risk"]), (True, "closed", 100))
h = run("https://www.startupjobs.cz/nabidka/1/x", "Junior Data Scientist", "X", "direct"); check("StartupJobs expiry wording is closed", h["closed"], True)
h = run("https://himalayas.app/companies/x/jobs/dead", company="Nobody Known"); check("Himalayas soft 404 -> high risk, not 'closed'", (h["closed"], h["level"]), (False, "high"))
h = run("https://b.test/blocked", company="Nobody Known"); check("403 is 'could not check', never closed", (h["closed"], h["level"] != "closed"), (False, True))
h = run("https://b.test/shell", company="Nobody Known"); check("app shell is 'needs a browser', not closed", h["closed"], False)
h = run("https://b.test/expired-ld", company="Nobody Known"); check("validThrough in the past raises risk", h["risk"] >= 60, True)

print("\n=== the employer's own posting ===")
h = run("https://b.test/with-link"); check("employer link found, tracking stripped", h["employerUrl"], "https://boards.greenhouse.io/acme/jobs/555")
check("...and it is low risk", h["level"], "low")
h = run("https://b.test/with-dead-link"); check("Greenhouse ?error=true redirect is closed", h["closed"], True)

print("\n=== the employer's public job list ===")
h = run("https://b.test/live"); check("aggregator, no link: found on employer's Greenhouse list", h["employerUrl"], "https://job-boards.greenhouse.io/acme/jobs/555")
check("...evidence says so", any("job list right now" in e["text"] for e in h["evidence"]), True)
h = run("https://b.test/live", title="Quantum Chemist"); check("employer's list exists but lacks the job -> high risk", (h["level"], h["employerUrl"]), ("high", ""))
h = run("https://b.test/live", title="Fullstack Data Scientist (Remote)", company="ExampleCLI")
check("ExampleCLI: listed at employer but published in 2023 -> not low", (bool(h["employerUrl"]), h["ageDays"] > 1000, h["level"] != "low"), (True, True, True))
h = run("https://b.test/live", company="Nobody Known"); check("no public list: page-up only, low/medium", h["level"] in ("low", "medium"), True)

print("\n=== wording, age, deadline ===")
h = run("https://b.test/live", title="Expert Talent Pool, Agents and Reinforcement Learning", company="Nobody Known"); check("talent pool is flagged evergreen", any("Evergreen" in e["text"] for e in h["evidence"]), True)
h = run("https://b.test/live", company="Nobody Known", datePosted="2026-06-01"); check("posted 175 days ago raises risk", h["risk"] >= 50, True)
h = run("https://b.test/live", company="Nobody Known", description="Apply via our form. Application deadline: 30 November 2026."); check("deadline parsed (EN)", h["deadline"], "2026-11-30")
h = run("https://b.test/live", company="Nobody Known", description="Přihlášky zasílejte do 15. 10. 2026 na adresu..."); check("deadline parsed (CZ) and passed -> high", (h["deadline"], h["level"]), ("2026-10-15", "high"))
for text, want in [("Deadline: 2026-12-05", "2026-12-05"), ("Closing date December 1, 2026", "2026-12-01"), ("Applications close 7 Dec 2026", "2026-12-07"),
                   ("Uzávěrka přihlášek: 31.12.2026", "2026-12-31"), ("We were founded on 1 May 2019", None)]:
    d = V.find_deadline(text); check("find_deadline(%r)" % text, d.isoformat() if d else None, want)
h = V.assess({"url": "https://b.test/live", "title": "Machine Learning Researcher", "company": "Nobody Known"}, "aggregator", FakeEmployers(), fetch,
             {"nobody known": {"ghost": 2}}, TODAY)
check("two earlier 'ghost' dismissals of this employer add risk", any("dismissed 2 earlier" in e["text"] for e in h["evidence"]), True)

print("\n=== helpers ===")
check("ats_of greenhouse", V.ats_of("https://job-boards.greenhouse.io/gitlab/jobs/8638232002"), ("greenhouse", "gitlab", "8638232002"))
check("ats_of lever", V.ats_of("https://jobs.lever.co/spotify/0a1b2c3d-0000-1111-2222-333344445555")[:2], ("lever", "spotify"))
check("ats_of ashby", V.ats_of("https://jobs.ashbyhq.com/examplecli/e9325115-9657-46a2-96a5-56c8618a8c62/application")[:2], ("ashby", "examplecli"))
check("company_slugs", V.company_slugs("Featherless AI"), ["featherlessai", "featherless-ai", "featherless"])
check("company_slugs strips legal form", V.company_slugs("Tether Operations Limited")[:1] + V.company_slugs("Tether Operations Limited")[-1:], ["tetheroperationslimited", "tether"])
check("clean_link", V.clean_link("https://x.com/job/1?utm_source=himalayas&id=7&ref=abc"), "https://x.com/job/1?id=7")
j, s = V.match_job("Machine Learning Engineer (Governance ML Platform)", [{"title": "Machine Learning Engineer, Governance ML Platform"}, {"title": "Machine Learning Engineer"}])
check("match_job prefers the closest title", j and j["title"], "Machine Learning Engineer, Governance ML Platform")
check("match_job refuses a different job", V.match_job("Data Scientist", [{"title": "Backend Engineer"}, {"title": "Data Engineer"}])[0], None)

print("\n%d failed" % fails)
sys.exit(1 if fails else 0)
