#!/usr/bin/env python3
"""
Regression tests for filters.py. Run after changing any rule:

    python3 tests/test_filters.py

Every case is a real title, location string or ad excerpt that a sweep has
met, or a trap one of them set -- e.g. "Data Scientist, Marketing" must be
KEPT (marketing data science is a target), "intern" must not match
"international team", "Pracovním jazykem je angličtina" must count as an
English working language. Add a case whenever you find the filter getting
something wrong, before you fix it.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

# ---- role and seniority
from filters import role_check, seniority_check, location_check, language_check, is_research, fold

def gate(title, badge=()):
    ok, why = role_check(title)
    if not ok: return "DROP role: " + why
    ok, why = seniority_check(title, badge)
    if not ok: return "DROP seniority: " + why
    return "KEEP" + (" (%s)" % why if why else "")

cases = [
 # from real sweeps -- the WN mis-parse cases, now with clean titles as the API gives them
 ("Data Scientist, Global Growth", "KEEP"),
 ("Data Scientist, Marketing", "KEEP"),
 ("Staff Data Scientist, Marketing", "DROP seniority"),
 ("Senior Data Scientist - Growth", "KEEP (senior title"),       # 1 Dec: plain Senior kept, own group
 ("Senior Product Marketing Manager, AI Compute", "DROP role"),
 ("Director, Presales Data Science", "DROP role"),
 ("AWS Platform Engineer – Data Science & MLOps", "DROP role"),
 ("Senior Backend (AI / Machine Learning) Engineer", "KEEP (senior title"),
 ("AI Security Engineer", "DROP role"),
 ("Industry AI Sales Specialist", "DROP role"),
 ("Data Science Team Lead", "DROP seniority"),
 ("Lead DevOps Platform Engineer (ML Ops)", "DROP role"),
 ("Fullstack Data Scientist (Remote)", "KEEP"),
 ("Applied AI/ML Research Engineer (Generative Models)", "KEEP"),
 ("sEMG / Biosignal ML Scientist", "KEEP"),
 ("Researcher - French Speaker", "DROP role"),
 ("Analytics Engineer, Finance", "KEEP"),
 ("Senior Data Analyst", "KEEP (senior title"),
 ("Machine Learning Engineer III, Routing Cost", "DROP seniority"),
 ("Machine Learning Engineer II", "KEEP"),
 ("Quality Assurance Rater - Spanish speakers in Spain", "DROP role"),
 ("Python Inference Engineer", "DROP role"),
 # StartupJobs, real titles from the sitemap/search results
 ("Data Scientist / ML Engineer (Senior/Medior)", "KEEP"),
 ("data scientist ml engineer senior medior", "KEEP"),      # same thing, from the slug
 ("Junior Data Scientist", "DROP seniority"),
 ("Applied Data Scientist - Ex Machina", "KEEP"),
 ("Data Scientist in Cybersecurity", "KEEP"),
 ("Konzultant(ka) / datový analytik/analytička/data scientist", "KEEP"),
 ("konzultant ka datovy analytik analyticka data scientist", "KEEP"),
 ("Head of Performance Marketing", "DROP role"),
 ("Java Developer", "DROP role"),
 ("AI Engineer", "KEEP"),
 ("service manager with czech or slovak", "DROP role"),
 # the breadth of the default search: PhD / scientific / research
 ("Research Scientist, Biophysics", "KEEP"),
 ("Výzkumný pracovník – strojové učení", "KEEP"),
 ("vyzkumny pracovnik strojove uceni", "KEEP"),
 ("Junior Researcher (postdoc) – multi-agent systems", "KEEP"),
 ("Postdoctoral Researcher in Graph Neural Networks", "KEEP"),
 ("Computational Scientist", "KEEP"),
 ("Algorithm Developer – Optimisation", "KEEP"),
 ("Optimization Engineer", "KEEP"),
 ("Simulation Engineer", "KEEP"),
 ("Operations Research Scientist", "KEEP"),
 ("Bioinformatician", "KEEP"),
 ("Statistik / matematik", "KEEP"),
 ("PhD Graduate – R&D Scientist", "KEEP"),
 ("Quantitative Researcher", "KEEP"),
 ("UX Researcher", "DROP role"),
 ("Market Research Analyst", "DROP role"),
 ("Greek-speaking Data Analyst", "DROP role"),   # Greek is not among the default spoken languages
 ("Senior Researcher", "KEEP (senior title"),
 ("Principal Scientist", "DROP seniority"),
 ("Mid/Senior Machine Learning Engineer", "KEEP"),
 ("Absolvent – datový analytik", "DROP seniority"),
 ("Data Engineer", "DROP role"),
 ("Senior Data Engineer", "DROP role"),
 # 19 Nov run: real titles that were wrongly dropped, and noise that must stay out
 ("Datový/á analytik/čka", "KEEP"),
 ("Datový/á analytik/čka (zaměření na AML)", "KEEP"),
 ("Expert/ka datových analýz", "KEEP"),
 ("Data insight analyst", "KEEP"),
 ("Business Intelligence Analyst - PART TIME", "KEEP"),
 ("Pricing & Monetization Analyst", "KEEP"),
 ("specialista specialistka zakaznicke analytiky a kampani", "KEEP"),
 ("Programátor Seznam Asistenta - Python, ML, LLM", "KEEP"),
 ("Data Analyst / Data Engineer", "KEEP"),
 ("Pojistný/á matematik/čka životní pojištění", "KEEP"),
 ("AI/ML Data Engineer", "DROP role"),
 ("Cost Accountant Analyst(m/ž)", "DROP role"),
 ("SAP & Master Data Specialist (f/m/d)", "DROP role"),
 ("IT/DWH Analytik*čka", "DROP role"),
 ("Cybersecurity & Data Privacy Analyst", "DROP role"),
 ("Učitel/ka matematiky a fyziky", "DROP role"),
 ("AI Prompt & LLMOps Specialist (Customer Care & Online)", "DROP role"),
 ("Clinical Research Associate / CRA – home-based", "DROP role"),
 ("Associate Data Analyst", "DROP seniority"),
 ("Začínající Datový Analytik", "DROP seniority"),
 ("Research Associate, Machine Learning", "KEEP"),
]
fails = 0
for title, want in cases:
    got = gate(title)
    ok = got.startswith(want)
    if not ok: fails += 1
    print("%s  %-55s -> %s" % ("ok  " if ok else "FAIL", title[:55], got))
print("\nbadge test:", gate("Machine Learning Engineer", ["Senior level"]), "|", gate("Machine Learning Engineer", ["Mid level"]))
role_fails = fails
print("\nrole/seniority: %d/%d failed" % (fails, len(cases)))

# ---- location, language, research, scoring
from filters import location_check, language_check
fails=0
def t(name, got_ok, want_ok, detail):
    global fails
    ok = got_ok == want_ok
    if not ok: fails += 1
    print("%s  %-62s -> %s %s" % ("ok  " if ok else "FAIL", name[:62], "PASS" if got_ok else "DROP", detail))

print("=== location ===")
L = [
 # (location text, research, assume, require_remote, want_ok)  -- real strings from sweeps
 ("In-Office / Prague, CZE / Mid level", False, None, False, True),
 ("2 Days Ago / In-Office / Praha, Hlavní město Praha", False, None, False, True),
 ("Remote / Czech Republic", False, None, False, True),
 ("Remote / 27 Locations / Senior level", False, None, False, True),
 ("USA, Canada, Ireland and UK ONLY", False, "remote", False, False),
 ("EMEA", False, "remote", False, True),
 ("Poland", False, "remote", False, False),
 ("Latin America, North Macedonia, Portugal, Serbia", False, "remote", False, False),
 ("Anywhere in the world", False, "remote", False, True),
 ("Europe, CET +/- 3 hours", False, "remote", False, True),
 ("", False, "remote", False, True),
 ("Warszawa | Hybrid", False, None, True, False),
 ("Warszawa | Fully remote", False, None, True, True),
 ("Brno", False, None, False, False),
 ("Brno", True, None, False, True),
 ("Austin, TX", False, None, False, False),
 ("", False, "cz", False, True),
]
for txt, res, assume, rr, want in L:
    ok, why, note = location_check(txt, res, assume, rr)
    t("%r research=%s assume=%s" % (txt, res, assume), ok, want, why or note)

print("\n=== language ===")
EN = "We are a fast-growing startup in Prague. You will build forecasting models in Python and work with the product team. The working language is English. "*3
EN_NOSTATE = "You will build recommender systems with PyTorch and run A/B tests with our product team in Prague. We offer flexible hours. "*3
EN_CZREQ = "You will build forecasting models in Python. Requirements: 3+ years in data science, fluent Czech and English. "*3
EN_CZPLUS = "You will build forecasting models in Python. Requirements: 3+ years of data science. Czech is a plus but not required. "*3
EN_CZREP = "You must have a valid work permit for the Czech Republic required by law. You will build models in Python. "*3
CZ = "Hledáme datového analytika do našeho týmu v Praze. Budete připravovat reporty a modely. Požadujeme znalost SQL a Pythonu. Nabízíme stravenky a home office. "*3
CZ_EN = "Hledáme kolegu do mezinárodního týmu. Pracovním jazykem je angličtina, čeština není nutná. Budete vyvíjet modely strojového učení v Pythonu. "*3
CZ_REQ_CZ = "Požadujeme aktivní znalost češtiny a angličtiny. Budete vyvíjet modely strojového učení. "*3
G = [
 ("English, English stated", "Data Scientist", EN, False, True),
 ("English, nothing stated", "Data Scientist", EN_NOSTATE, False, True),
 ("English, fluent Czech required", "Data Scientist", EN_CZREQ, False, False),
 ("English, Czech is a plus", "Data Scientist", EN_CZPLUS, False, True),
 ("English, 'Czech Republic ... required' (false-positive trap)", "Data Scientist", EN_CZREP, False, True),
 ("Czech advert, industry", "Datový analytik", CZ, False, False),
 ("Czech advert, research track", "Výzkumný pracovník", CZ, True, True),
 ("Czech advert stating English working language", "ML Engineer", CZ_EN, False, True),
 ("Czech advert requiring Czech, research track", "Výzkumný pracovník", CZ_REQ_CZ, True, False),
 ("no description, English title", "Data Scientist", "", False, True),
 ("no description, Czech title", "Datový analytik", "", False, False),
 ("no description, Czech title, research", "Vědecký pracovník", "", True, True),
]
for name, title, desc, res, want in G:
    ok, why, note = language_check(title, desc, res)
    t(name, ok, want, why or note)

print("\n=== language: English advert inside Czech page furniture (the 19 Nov false drops) ===")
from filters import written_in_czech, clean, fold_title
chrome = "Nabídky práce Brigády Inspirace Zaměstnavatelé Vytvořit si životopis Přihlásit Pro firmy Odpovědět Uložit nabídku Pošleme Vám obdobné nabídky Práce a brigády Hledání dle firem Zkrácené úvazky Práce v zahraničí Rozvoj kariéry Porovnání platů Uložené nabídky Upozornění na nabídky Používáme cookies, viz Zásady ochrany soukromí "
english_ad = "We are looking for a data scientist to join our team. You will build models with Python and work with the product team on forecasting. " * 8
for name, text, want in [("English ad wrapped in Czech menus and footer", chrome + english_ad + chrome * 2, False),
                         ("Czech ad", CZ, True), ("English ad", EN_NOSTATE, False)]:
    got = written_in_czech(text)
    if got != want:
        fails += 1
    print("%s  %-50s written_in_czech=%s" % ("ok  " if got == want else "FAIL", name, got))
for a, b in [(clean("Ac\u200bme"), "Acme"), (fold_title("Datový/á analytik/čka (m/ž)"), "datovy analytik")]:
    if a != b:
        fails += 1
    print("%s  %r == %r" % ("ok  " if a == b else "FAIL", a, b))

print("\n=== field of a research post, and what an advert is about ===")
from filters import field_check, focus, rank
ML_AD = "We apply machine learning, deep learning and Bayesian statistical models with PyTorch to our data. " * 3
for title, company, desc, want in [
        ("Postdoctoral Position in Structural Biology", "Přírodovědecká fakulta UK", "Protein crystallography of membrane complexes. " * 9, False),
        ("Postdoctoral Position in Experimental Fluid Mechanics", "UJEP", "Wind tunnel experiments. " * 9, False),
        ("Postdoctoral Researcher / Research Scientist", "Ústav jaderné fyziky AV ČR", "Radiation dosimetry. " * 9, False),
        ("Postdoc: Machine Learning for Protein Design", "IOCB", "Protein design. " * 9, True),
        ("Postdoctoral Researcher in Computational Biology", "CEITEC", ML_AD, True),
        ("Research Fellow / Postdoc – Complex Networks", "Ústav informatiky AV ČR", "", True),
        ("Quant Researcher", "Qminers", "Hledáme kolegu do týmu. " * 9, True),
        ("STEM Expert (MSc./PhD), Remote", "Xperteez", "Review answers. " * 9, True),
        ("Data Scientist", "Biology Co", "x " * 90, True)]:
    ok, why, note = field_check(title, desc, True if title != "Data Scientist" else False, company)
    if ok != want:
        fails += 1
    print("%s  %-52s -> %s %s" % ("ok  " if ok == want else "FAIL", title[:52], "KEEP" if ok else "DROP", why or note))
for title, desc, key, want in [
        ("AI Research Engineer (Agentic Reinforcement Learning)", "", "rlTitle", 1),
        ("Machine Learning Engineer — Inference Optimization", "Serve LLMs. Fine-tuning, distillation, tokens, prompt caching, RAG pipelines.", "llm", "heavy"),
        ("LLM Engineer", "We welcome researchers with a strong ML background and willingness to learn.", "openDoor", True),
        ("Data Scientist", "Forecasting, causal inference and A/B tests for pricing.", "llm", "none")]:
    got = focus({"title": title, "description": desc})[key]
    ok = (got >= want) if key == "rlTitle" else (got == want)
    if not ok:
        fails += 1
    print("%s  focus(%-44s)[%s] = %s" % ("ok  " if ok else "FAIL", title[:44], key, got))
a = rank({"title": "Research Engineer, Multi-Agent Reinforcement Learning", "description": "PhD welcome.", "locationNote": "Prague", "languageNote": "posting in English"}, {})["total"]
b = rank({"title": "LLM Engineer", "description": "Prompt engineering, RAG, fine-tuning LLMs, agentic workflows.", "locationNote": "Prague", "languageNote": "posting in English"}, {})["total"]
c = rank({"title": "Data Scientist", "description": "", "locationNote": "Prague", "languageNote": "posting in English"}, {})["total"]
ok = a > c > b
if not ok:
    fails += 1
print("%s  rank: RL research (%d) > plain data scientist (%d) > LLM engineer (%d)" % ("ok  " if ok else "FAIL", a, c, b))

print("\n=== research classification and scoring ===")
from filters import is_research, score
for t, c, want in [("Data Scientist", "", False), ("Research Scientist - NLP", "Gen Digital", True),
                   ("Machine Learning Engineer", "Ustav teorie informace a automatizace AV CR", True),
                   ("Vyzkumny pracovnik", "", True), ("Applied Scientist", "Amazon", False)]:
    got = is_research(t, c)
    if got != want:
        fails += 1
    print("%s  research=%-5s %s @ %s" % ("ok  " if got == want else "FAIL", got, t, c))
s, _ = score({"title": "Data Scientist", "description": "Our international team works in English."},
             {"data scientist": 9}, {"intern": -40})
if s != 18:
    fails += 1
print("%s  'intern' does not match 'international' (score %d, want 18)" % ("ok  " if s == 18 else "FAIL", s))

print("\n=== 26 Nov: the wider net, soft Senior badges, relocation, taste ===")
from filters import role_tier, seniority_check as _sen, location_check as _loc, suggest
import taste
for title, want in [
        ("Data Scientist", "core"), ("Member of Technical Staff, Robotics & Embodied AI Research", "core"),
        ("Machine Learning Engineer — AI Architecture Research", "core"),      # "architecture" is not "architect"
        ("Doctoral Researcher in Multi-Agent Systems", "core"),
        ("AI Data Engineer", "wide"), ("Python Developer | AI", "wide"), ("Quantitative Markets Engineer", "wide"),
        ("Softwarový vývojář – Matlab / Simulink", "wide"), ("AI Platform Engineer", "wide"), ("Trading Performance Analyst", "wide"),
        ("Assistant Professor of Theoretical Computer Science", "wide"), ("Robotics Software Engineer", "wide"),
        ("Data Engineer", None), ("Assistant Professor in Andragogy", None), ("Account Executive, AI", None), ("IT Analytik", None),
        ("Senior IT Business Analyst", None), ("DevOps Engineer / Architect - Cloud, automatizace", None), ("Solution Architect", None),
        ("Mathematics Specialist (Fluent in German) – AI Trainer", None), ("Java Developer - AI, digitalizace", None)]:
    got = role_tier(title)[0]
    if got != want:
        fails += 1
    print("%s  tier=%-5s %s" % ("ok  " if got == want else "FAIL", got, title))
for title, badges, want_ok, frag in [
        ("Data Scientist", ["Senior"], True, "board labels it Senior"),           # was dropped: 31 Himalayas postings on 26 Nov
        ("Research Scientist - Generative Audio", ["Senior level"], True, "board labels"),
        ("Data Scientist", ["Executive"], False, "Executive"), ("Data Analyst", ["Junior"], False, "Junior"),
        ("Senior Data Scientist", [], True, "senior title"), ("Member of Technical Staff, Research Engineering", [], True, ""),
        ("Staff Machine Learning Engineer", [], False, "staff")]:
    ok_, why = _sen(title, badges)
    good = ok_ == want_ok and frag.lower() in why.lower()
    if not good:
        fails += 1
    print("%s  seniority(%s, %s) -> %s %r" % ("ok  " if good else "FAIL", title, badges, ok_, why))
for where, assume, want_ok, frag in [("Alicante", "abroad", True, "relocating"), ("London, UK", "abroad", True, "relocating"),
                                     ("Prague", "abroad", True, "Prague"), ("Remote, Europe", "abroad", True, "in scope"),
                                     ("London, UK", None, False, "outside Czechia")]:
    ok_, why, note = _loc(where, False, assume, False)
    good = ok_ == want_ok and frag in (why + note)
    if not good:
        fails += 1
    print("%s  location(%r, assume=%s) -> %s %s" % ("ok  " if good else "FAIL", where, assume, ok_, why or note))
rev = {}
for i in range(10):
    rev["p%d" % i] = {"state": "promoted", "title": "Research Scientist, Reinforcement Learning", "company": "Lab %d" % i, "channel": "companies"}
    rev["d%d" % i] = {"state": "dismissed", "reason": "low-interest", "title": "AI Trainer (Mathematics)", "company": "micro1", "channel": "himalayas"}
    rev["s%d" % i] = {"state": "dismissed", "reason": "stale", "title": "Research Scientist, Planning", "company": "Old %d" % i, "channel": "himalayas"}
m = taste.learn(rev)
up, _w = taste.points(m, {"title": "Research Scientist, Multi-Agent RL", "company": "New", "channel": "companies"})
down, w2 = taste.points(m, {"title": "AI Trainer (Physics)", "company": "micro1", "channel": "himalayas"})
good = m and up >= 3 and down <= -3 and "micro1" in w2["down"] and m["dismissed"] == 10
if not good:
    fails += 1
print("%s  taste: likes what was promoted (%+d), not what was dismissed (%+d); stale dismissals are not taste" % ("ok  " if good else "FAIL", up, down))
good = taste.learn({k: v for k, v in list(rev.items())[:9]}) is None
if not good:
    fails += 1
print("%s  taste: says nothing until there are 8 of each" % ("ok  " if good else "FAIL"))
gigrow = {"title": "AI Trainer (Life Sciences)", "company": "micro1", "channel": "himalayas", "description": "", "locationNote": "remote; eligible countries not stated -- confirm Czechia"}
rk = rank(gigrow, {}, None, m)
good = (gigrow.get("suggest") or {}).get("reason") == "ai-interview"
rlrow = {"title": "Research Engineer, Reinforcement Learning", "description": "", "locationNote": "elsewhere (london) -- would mean relocating"}
rk2 = rank(rlrow, {})
good = good and rlrow.get("suggest") is None and rk2["parts"]["location"] == 0
widerow = {"title": "Python Developer", "tier": "wide", "tierNote": "adjacent role (python)", "description": "", "locationNote": "Prague"}
rk3 = rank(widerow, {})
good = good and rk3["parts"]["role"] == 7
if not good:
    fails += 1
print("%s  suggestions: gig posting -> suggested dismiss; RL role never; wide role ranks low (%d)" % ("ok  " if good else "FAIL", rk3["total"]))


print("\n=== 1 Dec 2026: Senior group, Czech adverts with signals, R&D noise, places abroad ===")
from filters import (role_tier as _tier, is_research as _res, language_check as _lang, structured_languages,
                     czech_requirement, other_language, written_in_czech as _wic, location_check as _loc2, rank as _rank)
for title, want in [
        ("R&D PCB Designer (m/ž/n)", None), ("R&D Financial Controller", None), ("Projektový manažer R&D (m/ž/n)", None),
        ("Specialista/ka výzkumu a vývoje - Tester", None), ("Vedoucí obchodu", None), ("Obchodník / obchodnice B2B", None),
        ("Digital Marketing & Web Optimization Specialist", None),
        ("Senior specialista/ka datové analytiky a optimalizace obchodu", "core"), ("PhD Graduate – R&D Scientist", "core"),
        ("Junior Quant Researcher (ENG)", "core"), ("Datový analytik", "core")]:
    got = _tier(title)[0]
    if got != want:
        fails += 1
    print("%s  tier=%-5s %s" % ("ok  " if got == want else "FAIL", got, title))
for title, want in [("Junior Quant Researcher (ENG)", True), ("Senior Manager, Data Science", False), ("Lead Data Scientist", False),
                    ("Senior/Medior Data Scientist", True), ("(Senior) Data Scientist", True), ("Seniorní datový analytik", True),
                    ("Machine Learning Engineering Manager II", False), ("Looking for a Technical Co-Founder / CTO", False)]:
    ok_, why = seniority_check(title)
    if ok_ != want:
        fails += 1
    print("%s  seniority(%s) -> %s %r" % ("ok  " if ok_ == want else "FAIL", title, ok_, why))
got = _tier("Analytik", ["Datový analytik", "Statistik"])
good = got[0] == "wide" and "Datový analytik" in got[1]
if not good:
    fails += 1
print("%s  a title that says nothing, filed by Jobs.cz under 'Datový analytik' -> %s" % ("ok  " if good else "FAIL", got))
for title, company, want in [("R&D Engineer", "ABB s.r.o.", False), ("Koordinátor/ka výzkumu", "Národní ústav duševního zdraví", True),
                             ("Koordinátor/ka výzkumu", "EKOSPOL a.s.", False), ("Výzkumný pracovník", "", True),
                             ("Odborný asistent v Informatickém ústavu", "Matematicko-fyzikální fakulta UK", True),
                             ("Data Scientist", "Laboratory Robotics s.r.o.", False), ("Asistent pro výzkum dlouhověkosti / Recepční", "EKOSPOL a.s.", False)]:
    got = _res(title, company)
    if got != want:
        fails += 1
    print("%s  research=%-5s %s @ %s" % ("ok  " if got == want else "FAIL", got, title, company))

CZ_AD = ("Hledáme datového analytika do našeho týmu v Praze. Budete připravovat reporty a prediktivní modely v Pythonu. "
         "Nabízíme stravenky, home office a příspěvek na sport. ") * 3
JOBSCZ_FIELD = "\nInformace o pozici\nPožadované jazyky\n%s\nZařazeno\nIS/IT\n"
for name, desc, research, want_ok, frag in [
        ("Jobs.cz field: Czech (excellent)", CZ_AD + JOBSCZ_FIELD % "Čeština (Výborná), Angličtina (Pokročilá)", False, False, "excellent Czech"),
        ("Jobs.cz field: Czech required even on the research track", CZ_AD + JOBSCZ_FIELD % "Čeština (Pokročilá)", True, False, "advanced Czech"),
        ("Czech advert, board lists only English (advanced)", CZ_AD + JOBSCZ_FIELD % "Angličtina (Pokročilá)", False, True, "Czech advert; board lists English (advanced)"),
        ("Czech advert stating daily communication in English", CZ_AD + "Spolupráce s mezinárodním týmem, denní komunikace v angličtině.", False, True, "English stated"),
        ("Czech advert, international team + presenting in English", CZ_AD + "Spolupráce s mezinárodním týmem, prezentace výsledků v angličtině/němčině.", False, True, "Czech advert"),
        ("Czech advert, only 'part of an international group'", CZ_AD + "Jsme součástí mezinárodní skupiny Goldbeck.", False, False, "no English or international"),
        ("Czech advert, only 'znalost AJ' (some English)", CZ_AD + "Požadujeme znalost AJ.", False, False, "no English or international"),
        ("'plynulá čeština. Výhodou je...' is a requirement", CZ_AD + "Plynulá čeština a angličtina. Výhodou je zkušenost se sázkami.", False, False, "Czech required"),
        ("'češtinu (podmínka)'", CZ_AD + "Co čekáme: češtinu (podmínka) a angličtinu pro práci s dokumentací.", False, False, "Czech required"),
        ("Jobstack: Česky – domluvit se", "Jazyky\nČesky –\ndomluvit se\nAnglicky –\ndomluvit se\nPráce u nás\n" + CZ_AD, False, False, "intermediate Czech"),
        ("English advert, basic Czech listed", ("We build forecasting models in Python with an international team. " * 6) + JOBSCZ_FIELD % "Čeština (Mírně pokročilá), Angličtina (Výborná)", False, True, "basic Czech listed"),
        ("English-language lessons with a native speaker are not a Czech requirement", CZ_AD + "Mezinárodní tým, lekce angličtiny s rodilým mluvčím.", False, True, "Czech advert"),
        ("German-language advert", ("Wir suchen für unser Team in Berlin eine Data Scientist. Sie arbeiten mit der Fachabteilung und sind für die Modelle verantwortlich, und wir bieten Ihnen eine Stelle. " * 3), False, False, "German"),
]:
    ok_, why, note = _lang("Data Analyst", desc, research)
    good = ok_ == want_ok and frag.lower() in (why + note).lower()
    if not good:
        fails += 1
    print("%s  %-62s -> %s %s" % ("ok  " if good else "FAIL", name[:62], "PASS" if ok_ else "DROP", (why or note)[:90]))
ok_, why, note = _lang("Data Scientist", CZ_AD, False, declared="en")
good = ok_ and "board marks" in note
if not good:
    fails += 1
print("%s  Jobs.cz says the advert is English -> %s %s" % ("ok  " if good else "FAIL", ok_, note))
pt = ("Estamos procurando um cientista de dados para a nossa equipe no Rio de Janeiro. Você vai trabalhar com os dados e se "
      "dedicar na construção de modelos, do início ao fim, para a empresa. ") * 4
good = not _wic(pt)
if not good:
    fails += 1
print("%s  a Portuguese advert is not Czech" % ("ok  " if good else "FAIL"))
for where, assume, want_ok, frag in [("Vilnius, Lithuania, Europe, 54.68, 25.27, hybrid", None, False, "vilnius"),
                                     ("Púchov, Slovakia, Europe, 49.12, 18.32, onsite", None, False, "outside Czechia"),
                                     ("Madrid, Spain, Europe, 40.41, -3.70, remote", None, True, "tied to spain"),
                                     ("Remote, Lithuania", None, False, "restricted"),
                                     ("Home based - EMEA", None, True, "in scope"),
                                     ("Warszawa | Fully remote", None, True, "confirm"),
                                     ("Zurich, Switzerland | Remote | Hybrid", None, True, "office in zurich"),
                                     ("Velkomoravská 3869/97, Hodonín", "cz", False, "outside Prague"),
                                     ("Hvězdova 1716/2b, 14000 Nusle", "cz", True, "Prague"),
                                     ("60 000 – 80 000 Kč", "cz", True, "board is Czech")]:
    ok_, why, note = _loc2(where, False, assume, False)
    good = ok_ == want_ok and frag in (why + note)
    if not good:
        fails += 1
    print("%s  location(%r) -> %s %s" % ("ok  " if good else "FAIL", where, ok_, why or note))
base = {"title": "Data Scientist", "description": "Forecasting and causal inference in Python.", "locationNote": "Prague",
        "languageNote": "posting in English; working language not stated"}
plain = _rank(dict(base), {})["total"]
senior = _rank(dict(base, title="Senior Data Scientist", seniorityNote="senior title -- kept in the Senior group"), {})["total"]
czech = _rank(dict(base, languageNote="Czech advert; international team -- check the working language"), {})["total"]
direct = _rank(dict(base, locationNote="remote; Europe/EU/Czechia in scope"), {})["total"]
agg = _rank(dict(base, locationNote="remote; Europe/EU/Czechia in scope", sourceKind="aggregator"), {})["total"]
good = plain - senior >= 8 and plain - czech >= 8 and direct > agg
if not good:
    fails += 1
print("%s  rank: plain %d, senior %d, Czech advert %d; remote in scope direct %d > aggregator %d" % ("ok  " if good else "FAIL", plain, senior, czech, direct, agg))
from filters import focus as _focus
cz_pred = _focus({"title": "Datový analytik", "description": "Budete stavět prediktivní modely, prognózy poptávky a analýzy časových řad."})
good = cz_pred["predictive"] >= 3
if not good:
    fails += 1
print("%s  a Czech advert about forecasting counts as predictive modelling (%d signals)" % ("ok  " if good else "FAIL", cz_pred["predictive"]))


print("\n=== personal settings (filters.configure) ===")
import filters as _F
_F.configure({"languages": {"english": 6, "german": 5, "czech": 1}})
for title, want in [("German-speaking Data Analyst", True), ("Greek-speaking Data Analyst", False), ("Czech-speaking Data Analyst", False)]:
    got = _F.role_check(title)[0]
    if got != want:
        fails += 1
    print("%s  speaks German: role_check(%r) -> %s" % ("ok  " if got == want else "FAIL", title, got))
_F.configure({"languages": {"english": 6, "czech": 5}})
desc = CZ_AD + JOBSCZ_FIELD % "Čeština (Výborná)"
ok_, why, note = _F.language_check("Datový analytik", desc, False)
good = ok_ and "Czech" in note
if not good:
    fails += 1
print("%s  works in Czech: a Czech advert asking for excellent Czech is kept -> %s %s" % ("ok  " if good else "FAIL", ok_, why or note))
_F.configure({"seniority": {"keepSenior": False}, "focus": {"primary": [r"supply chain"], "llmPenalty": False}})
ok_, why = _F.seniority_check("Senior Data Scientist")
fc = _F.focus({"title": "Supply Chain Data Scientist", "description": ""})
good = (not ok_) and fc["rlTitle"] == 1
if not good:
    fails += 1
print("%s  keepSenior false drops Senior; a custom primary focus is used (%s, %d)" % ("ok  " if good else "FAIL", ok_, fc["rlTitle"]))
# back to the defaults for anything that runs after this
_F.SETTINGS.update({"spoken": {"english"}, "czechLevel": 1, "keepSenior": True, "llmPenalty": True})
import importlib
importlib.reload(_F)

print("\nlocation/language/other: %d failed" % fails)
sys.exit(1 if (fails or role_fails) else 0)
