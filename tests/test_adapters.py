"""
Regression tests for the adapters that need no browser: employer boards
(ats), RSS, Hacker News, and the JSON-feed options added on 26 Nov 2026.
They run against canned responses shaped like the real ones.

    python3 tests/test_adapters.py
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from adapters import ats, hnhiring, jobscz, jsonapi, rss  # noqa: E402

FAILED = 0


def check(name, cond, detail=""):
    global FAILED
    if not cond:
        FAILED += 1
    print("%-5s %s %s" % ("ok" if cond else "FAIL", name, "" if cond else detail))


class Resp:
    def __init__(self, body, status=200):
        self._b, self.status, self.ok = body, status, status == 200

    def json(self):
        return json.loads(self._b)

    def text(self):
        return self._b if isinstance(self._b, str) else self._b.decode()

    def body(self):
        return self._b.encode() if isinstance(self._b, str) else self._b


class Req:
    def __init__(self, routes):
        self.routes, self.calls = routes, []

    def get(self, url, **kw):
        self.calls.append(url)
        for frag, body in self.routes:
            if frag in url:
                return Resp(body)
        return Resp("{}", 404)


LOG = []
log = LOG.append

# ---------------------------------------------------------------- employer boards
GH = json.dumps({"jobs": [
    {"title": "Data Scientist, Pricing", "absolute_url": "https://job-boards.greenhouse.io/make/jobs/1", "location": {"name": "Prague, Czech Republic"},
     "first_published": "2026-11-20T10:00:00Z", "content": "&lt;p&gt;Build &lt;b&gt;forecasting&lt;/b&gt; models.&lt;/p&gt;", "company_name": "Make"},
    {"title": "Account Executive", "absolute_url": "https://job-boards.greenhouse.io/make/jobs/2", "location": {"name": "Munich, Germany"}},
    {"title": "Research Engineer, Reinforcement Learning", "absolute_url": "https://job-boards.greenhouse.io/make/jobs/3", "location": {"name": "London"},
     "content": "multi-agent"}]})
LEVER = json.dumps([{"text": "ML Engineer", "hostedUrl": "https://jobs.lever.co/keboola/a", "createdAt": 1795000000000,
                     "categories": {"location": "Prague", "allLocations": ["Prague", "Remote"]}, "workplaceType": "hybrid",
                     "descriptionPlain": "Python", "lists": [{"text": "You have", "content": "<li>SQL</li>"}]}])
ASHBY = json.dumps({"jobs": [{"title": "Applied Scientist", "jobUrl": "https://jobs.ashbyhq.com/rohlik/x", "location": "Remote - Europe",
                              "isRemote": True, "publishedAt": "2026-11-22T08:00:00.000+00:00", "descriptionPlain": "demand forecasting", "isListed": True},
                             {"title": "Hidden", "jobUrl": "https://jobs.ashbyhq.com/rohlik/y", "location": "Prague", "isListed": False}]})
WORK = json.dumps({"name": "Hugging Face", "jobs": [{"title": "ML Engineer - EMEA Remote", "url": "https://apply.workable.com/huggingface/j/1",
                                                     "city": "", "country": "France", "telecommuting": True, "published_on": "2026-11-01"}]})
RECR = json.dumps({"offers": [{"title": "Data Analyst", "careers_url": "https://strv.recruitee.com/o/da", "location": "Prague, Czechia",
                               "remote": False, "published_at": "2026-11-10 09:00:00 UTC", "description": "<p>SQL</p>"}]})

import tempfile  # noqa: E402
root = tempfile.mkdtemp(prefix="jobtracker-test-")
os.makedirs(os.path.join(root, "data"), exist_ok=True)
os.makedirs(os.path.join(root, "out"), exist_ok=True)
json.dump({"companies": [{"name": "Make", "ats": "greenhouse", "slug": "make"}, {"name": "Keboola", "ats": "lever", "slug": "keboola"},
                         {"name": "Rohlik", "ats": "ashby", "slug": "rohlik"}, {"name": "Hugging Face", "ats": "workable", "slug": "huggingface"},
                         {"name": "STRV", "ats": "recruitee", "slug": "strv"}, {"name": "Gone", "ats": "ashby", "slug": "gone"},
                         {"name": "Off", "ats": "ashby", "slug": "off", "off": True}]},
          open(os.path.join(root, "data", "companies.json"), "w"))
json.dump({"companies": {"featherless ai": {"ats": "ashby", "slug": "featherless", "confident": True},
                         "unsure": {"ats": "lever", "slug": "unsure", "confident": False}}},
          open(os.path.join(root, "out", "employers.json"), "w"))
wl = ats.watchlist(root)
check("watchlist: file + confident discoveries, 'off' and unsure skipped", [b["slug"] for b in wl] ==
      ["make", "keboola", "rohlik", "huggingface", "strv", "gone", "featherless"], str([b["slug"] for b in wl]))

real_watchlist = ats.watchlist
ats.watchlist = lambda _root: wl[:6]
req = Req([("greenhouse.io/v1/boards/make", GH), ("lever.co/v0/postings/keboola", LEVER), ("job-board/rohlik", ASHBY),
           ("workable.com/api/v1/widget/accounts/huggingface", WORK), ("strv.recruitee.com", RECR)])
rows = ats.collect(None, [], log, {"request": req, "channel": {"filters": {"keepElsewhere": ["reinforcement learning"]}}})
ats.watchlist = real_watchlist
by = {r["title"]: r for r in rows}
check("greenhouse: Prague job kept, HTML content unescaped to text", "Data Scientist, Pricing" in by and "forecasting" in by["Data Scientist, Pricing"]["description"]
      and "<" not in by["Data Scientist, Pricing"]["description"])
check("greenhouse: on-site Munich skipped", "Account Executive" not in by)
check("greenhouse: RL role in London kept and flagged elsewhere", by.get("Research Engineer, Reinforcement Learning", {}).get("elsewhere") is True)
check("lever: location joins all locations, date from ms", "Remote" in by["ML Engineer"]["location"] and by["ML Engineer"]["datePosted"].startswith("20"))
check("lever: lists folded into the description", "SQL" in by["ML Engineer"]["description"])
check("ashby: unlisted job skipped, remote flagged", "Hidden" not in by and "Remote" in by["Applied Scientist"]["location"])
check("workable: no description, so its page will be read", by["ML Engineer - EMEA Remote"].get("needsDetail") is True)
check("recruitee: read", by["Data Analyst"]["url"].endswith("/o/da"))
check("company name comes from the watchlist", by["Applied Scientist"]["company"] == "Rohlik")
check("a board that fails is reported, not fatal", any("could not read 1 board" in l for l in LOG), "\n".join(LOG[-6:]))

# ---------------------------------------------------------------- rss
WWR = """<?xml version="1.0"?><rss><channel><item><title>Acme: Machine Learning Engineer</title><region>Anywhere in the World</region>
<country>Europe</country><category>Programming</category><description>&lt;p&gt;PyTorch&lt;/p&gt;</description>
<pubDate>Mon, 23 Nov 2026 10:00:00 +0000</pubDate><expires_at>Dec 23, 2026</expires_at><link>https://weworkremotely.com/remote-jobs/acme-mle</link></item>
<item><title>NoColon Title</title><link>https://weworkremotely.com/remote-jobs/x</link></item></channel></rss>"""
rows = rss.collect(None, ["https://weworkremotely.com/remote-jobs.rss"], log,
                   {"request": Req([("weworkremotely", WWR)]), "channel": {"id": "wwr", "rss": {"titleSplit": ": ", "location": ["region", "country"]}}})
check("rss: 'Company: Role' split", rows[0]["company"] == "Acme" and rows[0]["title"] == "Machine Learning Engineer", str(rows[0]))
check("rss: region and country joined, date parsed", rows[0]["location"] == "Anywhere in the World | Europe" and rows[0]["datePosted"] == "2026-11-23")
check("rss: description to text", rows[0]["description"].strip() == "PyTorch")
check("rss: a title without the separator is kept whole", rows[1]["title"] == "NoColon Title" and rows[1]["company"] == "")
ND = """<rss><channel><item><title>Data Scientist at Globex</title><link>https://nodesk.co/remote-jobs/globex-ds/</link></item></channel></rss>"""
rows = rss.collect(None, ["https://nodesk.co/remote-jobs/index.xml"], log, {"request": Req([("nodesk", ND)]), "channel": {"rss": {"titleSplitAt": " at "}}})
check("rss: 'Role at Company' split", rows[0]["title"] == "Data Scientist" and rows[0]["company"] == "Globex")

# ---------------------------------------------------------------- hacker news
check("hn first line: company | role | place", hnhiring.parse_first_line("ThreatMark | ML Engineer | Brno, Czech Republic or REMOTE | Full-time\nmore")
      == ("ThreatMark", "ML Engineer", "Brno, Czech Republic or REMOTE"), str(hnhiring.parse_first_line("ThreatMark | ML Engineer | Brno, Czech Republic or REMOTE | Full-time")))
THREADS = json.dumps({"hits": [{"title": "Ask HN: Who wants to be hired? (November 2026)", "objectID": "1"},
                               {"title": "Ask HN: Who is hiring? (November 2026)", "objectID": "50338728"}]})
COMMENTS = json.dumps({"nbPages": 1, "hits": [
    {"objectID": "9001", "parent_id": 50338728, "story_id": 50338728, "created_at": "2026-11-03T12:00:00Z",
     "comment_text": "ThreatMark | Security / ML | REMOTE (World) or Brno, Czech Republic<p>We are hiring a Machine Learning Engineer for fraud detection."},
    {"objectID": "9002", "parent_id": 9001, "story_id": 50338728, "comment_text": "a reply, not an advert"}]})
rows = hnhiring.collect(None, [], log, {"request": Req([("author_whoishiring", THREADS), ("story_50338728", COMMENTS)]), "quick": True,
                                        "channel": {"search": {"queries": ["machine learning"]}}})
check("hn: the hiring thread is chosen, replies skipped", len(rows) == 1 and rows[0]["url"].endswith("id=9001"), str(rows))
check("hn: role found further down when the first line has none", rows and rows[0]["title"].lower() == "machine learning engineer", rows and rows[0]["title"])
check("hn: company and place from the first line", rows and rows[0]["company"] == "ThreatMark" and "Brno" in rows[0]["location"])

# ---------------------------------------------------------------- json feed options
ARB = json.dumps({"data": [{"slug": "a", "company_name": "Reply", "title": "Machine Learning Engineer", "description": "<p>x</p>", "remote": True,
                            "url": "https://www.arbeitnow.com/jobs/a", "tags": ["ml"], "location": "Munich", "created_at": 1795000000},
                           {"slug": "b", "company_name": "B", "title": "Bookkeeper", "remote": False, "url": "https://www.arbeitnow.com/jobs/b", "location": "Berlin"}]})
ch = {"id": "arbeitnow", "api": {"list": "data", "fields": {"title": "title", "company": "company_name", "url": "url", "location": "location",
                                                             "remote": "remote", "description": "description", "date": "created_at"}}}
rows = jsonapi.collect(None, ["https://www.arbeitnow.com/api/job-board-api?page=1"], log, {"request": Req([("arbeitnow", ARB)]), "channel": ch})
check("json: a true 'remote' field is put in the location", rows[0]["location"] == "Remote | Munich" and rows[1]["location"] == "Berlin", str([r["location"] for r in rows]))
FDW = json.dumps({"data": [{"title": "Data Scientist", "url": "https://4dayweek.io/j/1", "company": {"name": "Ember"}, "posted_at": "2026-11-20",
                            "locations": [{"city": "", "country": "", "continent": "Europe", "work_arrangement": "remote", "is_primary": True}]}]})
ch = {"id": "fourdayweek", "api": {"list": "data", "fields": {"title": "title", "company": "company.name", "url": "url", "location": "locations", "date": "posted_at"}}}
rows = jsonapi.collect(None, ["https://4dayweek.io/api/v2/jobs"], log, {"request": Req([("4dayweek", FDW)]), "channel": ch})
check("json: dotted path and a list of objects", rows[0]["company"] == "Ember" and "Europe" in rows[0]["location"] and "remote" in rows[0]["location"]
      and "True" not in rows[0]["location"], str(rows[0]))
DISC = json.dumps({"topic_list": {"topics": [{"id": 1, "title": "About the jobs category", "slug": "about", "pinned": True},
                                             {"id": 4242, "title": "Robotics Software Engineer - Turin", "slug": "robotics-sw-turin", "created_at": "2026-11-12T00:00:00Z", "excerpt": "ROS 2"}]}})
ch = {"id": "openrobotics", "api": {"list": "topic_list.topics", "urlTemplate": "https://discourse.openrobotics.org/t/{slug}/{id}", "skipIf": "pinned",
                                    "fields": {"title": "title", "company": "", "url": "slug", "location": "", "description": "excerpt", "date": "created_at"}}}
rows = jsonapi.collect(None, ["https://discourse.openrobotics.org/c/jobs/15.json"], log, {"request": Req([("discourse", DISC)]), "channel": ch})
check("json: nested list, URL template, pinned topic skipped", len(rows) == 1 and rows[0]["url"] == "https://discourse.openrobotics.org/t/robotics-sw-turin/4242", str(rows))


# ---------------------------------------------------------------- HTTP 429 back-off (Himalayas, 30 Nov)
class Flaky:
    def __init__(self, body, refusals):
        self.body, self.left, self.calls = body, refusals, 0

    def get(self, url, **kw):
        self.calls += 1
        if self.left:
            self.left -= 1
            return Resp("{}", 429)
        return Resp(self.body)


waits = []
jsonapi.SLEEP = waits.append
HIM = json.dumps({"jobs": [{"title": "Research Scientist", "companyName": "X", "applicationLink": "https://himalayas.app/j/1",
                            "locationRestrictions": ["Czechia"], "description": "d"}]})
ch = {"id": "himalayas", "api": {"list": "jobs", "fields": {"title": "title", "company": "companyName", "url": "applicationLink",
                                                             "location": "locationRestrictions", "description": "description"}}}
fl = Flaky(HIM, 2)
rows = jsonapi.collect(None, ["https://himalayas.app/jobs/api/search?q=a", "https://himalayas.app/jobs/api/search?q=b"], log,
                       {"request": fl, "channel": ch})
check("json: HTTP 429 is waited out and retried; later requests are spaced", len(rows) == 1 and fl.calls == 4 and len(waits) >= 3,
      "calls=%d waits=%s" % (fl.calls, waits))

# ---------------------------------------------------------------- Jobs.cz, new layout (26 Nov debug page, trimmed)
items = [
    {"searchInfo": {"isPromoted": False}, "metadata": {"advertId": "3ab17a60-26a9-4e13-8599-6622912f38cc", "publishedAt": "2026-11-02T09:00:00+01:00",
                                                       "updated": "2026-11-24T08:00:00+00:00"},
     "advert": {"title": "Group Data Scientist", "language": "cs", "workLocation": {"places": [{"label": "Praha-Nové Město", "city": "Praha-Nové Město"}],
                "type": "PARTIALLY_REMOTE"}, "salary": {"min": 60000, "max": 94000, "currency": "CZK", "period": "MONTH"},
                "professionTitles": ["Data scientist"]},
     "company": {"publicName": "Dr.Max"}, "extended": {}, "deprecated": {"recruitmentId": 2001510600}},
    {"searchInfo": {"isPromoted": False}, "metadata": {"advertId": "1cda4c6c-a7e9-4c4e-bc2f-fd8f248d8f9c", "publishedAt": "2026-11-13T09:00:00+01:00"},
     "advert": {"title": "AI Engineer", "language": "en", "workLocation": {"places": [{"label": "Brno-Štýřice"}], "type": "FULL_REMOTE"},
                "professionTitles": ["Machine Learning Engineer"]},
     "company": {"publicName": "NN"}, "extended": {"careerPage": {"url": "https://nnpojistovna.jobs.cz/pd/2001519205"}},
     "deprecated": {"recruitmentId": 2001519205}},
]
flight = '2f:["$L76",null,{"totalItems":2,"currentPageItems":' + json.dumps(items, ensure_ascii=False) + '}]'
page = ('<html><body><article id="advert-3ab17a60-26a9-4e13-8599-6622912f38cc"><h2><a href="/firma/3f1dzp-dr-max/nabidka/'
        '3ab17a60-26a9-4e13-8599-6622912f38cc/?rps=2233">Group Data Scientist</a></h2></article>'
        '<script>self.__next_f.push([1,' + json.dumps(flight, ensure_ascii=False) + '])</script></body></html>')
rows, total = jobscz.search_payload(page, "https://beta.jobs.cz")
r0 = rows[0] if rows else {}
check("jobs.cz new layout: results read from the page data", len(rows) == 2 and total == 2, str(rows)[:200])
check("jobs.cz new layout: /nabidka/ link, employer, hybrid Prague, date, language, professions",
      r0.get("url", "").startswith("https://beta.jobs.cz/firma/3f1dzp-dr-max/nabidka/") and r0.get("company") == "Dr.Max"
      and r0.get("location") == "Hybrid | Praha-Nové Město" and r0.get("datePosted") == "2026-11-02" and r0.get("advertLanguage") == "cs"
      and r0.get("professions") == ["Data scientist"] and r0.get("salary") == "60 000–94 000 CZK/month", str(r0))
check("jobs.cz new layout: one key per posting whichever address it is served under",
      r0.get("keyUrl") == "https://www.jobs.cz/rpd/2001510600/" and rows[1]["keyUrl"] == "https://www.jobs.cz/rpd/2001519205/")
check("jobs.cz new layout: fully remote is remote within Czechia", rows[1]["location"] == "Remote | Brno-Štýřice | Czechia", rows[1]["location"])
check("jobs.cz: new-layout links are accepted", all(jobscz.POSTING.search(u) for u in [
    "https://beta.jobs.cz/nabidka/944ebc6d-1e11-4912-a49e-5a857aa0177a/", "/firma/aprpmt-adastra-cz-s-r-o/nabidka/4370edb8-2c53-442c-ac9e-f282822c2355/",
    "https://o2.jobs.cz/pd/2001551124?originJobAdUuid=x", "https://www.jobs.cz/rpd/2001537260/?searchId=y"]))
check("jobs.cz: old layout page has no page data", jobscz.search_payload("<html><h2><a href='/rpd/1/'>x</a></h2></html>") == ([], None))

# ---------------------------------------------------------------- Jobs.cz posting page
dialog = ["Odpovědět", "Odpovědět", "Uložit nabídku", "Další možnosti", "Poslat nabídku na email", "Za účelem zaslání pracovní nabídky budou "
          "společnosti ze skupiny Alma Career zpracovávat Vámi zadaný e-mail.", "Alma Career",
          "Alma Career Czechia s.r.o., Menclova 2538/2, 180 00 Praha 8, Česko", "Poslat na e-mail"]
std = "\n".join(["Nabídky práce", "Quantitative Risk Analyst", "Společnost", "MND a.s.", "Evropská 866/71, Praha – Vokovice",
                 "Do 2 týdnů dostanete odpověď", "Aktualizováno 24. listopadu"] + dialog +
                ["Úvodní představení", "Jsme MND a.s.", "Pracovní nabídka", "Hledáme kvantitativního analytika rizik. " * 6,
                 "Informace o pozici", "Požadované jazyky", "Čeština (Pokročilá), Angličtina (Pokročilá)", "Zařazeno"] + dialog)
d = jobscz.parse_detail("<html></html>", std)
check("jobs.cz page: employer, place, date; share dialog and its Prague address cut out",
      d.get("company") == "MND a.s." and "Vokovice" in d.get("location", "") and d.get("datePosted", "")[5:] == "11-24"
      and "Alma Career" not in d.get("description", "") and "Požadované jazyky" in d.get("description", ""), str(d)[:300])
branded = "\n".join(["Zpět na výpis pozic", "DATA SCIENTIST", "Lokalita:", "Hvězdova 1716/2b, 14000 Praha - Nusle",
                     "Hledáme datového vědce do týmu. " * 8, "Odpovědět", "© 2026 Raiffeisenbank a.s. Powered by Alma Career", "Ochrana osobních údajů"])
d = jobscz.parse_detail('<html><a href="https://rb.jobs.cz/pd/1">x</a></html>', branded)
check("jobs.cz branded template: employer, place, advert without the footer",
      d.get("company") == "Raiffeisenbank a.s." and "Praha" in d.get("location", "") and "Powered by" not in d.get("description", "")
      and "datového vědce" in d.get("description", ""), str(d)[:300])
check("jobs.cz dates: today, a Czech month, a numeric date",
      jobscz.parse_cz_date("dnes") != "" and jobscz.parse_cz_date("24. listopadu")[5:] == "11-24" and jobscz.parse_cz_date("3. 12. 2025") == "2025-12-03")

print("\n%d failed" % FAILED)
sys.exit(1 if FAILED else 0)
