"""
The filtering rules, in one place so they can be read, tested and changed
without touching the scraping code.

Every rule works on FOLDED text: lower-cased, with Czech diacritics stripped,
so "Výzkumný pracovník", "vyzkumny pracovnik" (a StartupJobs URL slug) and
"VÝZKUMNÝ PRACOVNÍK" all match the same pattern.

Each check returns (ok, reason). A row is dropped at the first check that
fails, and the reason is recorded, so the candidate file always says WHY
something was filtered out. That matters more than the filter being perfect:
the 18 Nov sweep showed real data-science roles being dropped for a category
badge in their title, and the only way that was visible was the drop reason.

Bump FILTER_VERSION whenever a rule changes. The seen-ledger is keyed on it,
so postings that were filtered under old rules get a fresh look.
"""

import re
import unicodedata

FILTER_VERSION = 7
# 7 (1 Dec 2026): plain "Senior" titles kept in their own lower-ranked group;
# Czech-written adverts kept only with English or international signals; the
# structured language fields of Jobs.cz and Jobstack read as requirements;
# research track only for institutions and researcher-type titles; a named
# place abroad is "elsewhere", not "not stated".


_INVISIBLE = re.compile("[\u200b\u200c\u200d\u2060\ufeff\u00ad]")
# Czech adverts write both genders into the title: "Datový/á analytik/čka",
# "Specialista/ka", "analytik (m/ž)", "vývojář*ka". Folded, those suffixes sat
# between the words a pattern needed to be adjacent ("datovy/a analytik"), so
# the commonest Czech data title of all was dropped as "not a target role".
_GENDER = re.compile(
    r"\((m|z|f|d|w|x|h)(\s*[/|,]\s*(m|z|f|d|w|x|h))+\)"       # (m/z) (m/f/d)
    r"|\b(m|z|f)\s*/\s*(m|z|f|d)(\s*/\s*(d|x))?\b"            # m/f/d
    r"|[/*(]\s*-?(ka|a|ce|cka|ice|yne|kyne|ova|e|y)\b\)?"        # /ka  /a  (ka)  *ka  /cka
)


def clean(s):
    """Remove invisible characters. Built In writes 'HTT\u200bPie'."""
    return _INVISIBLE.sub("", s or "")


def fold(s):
    """Lower-case, strip diacritics and invisible characters: 'Výzkum' -> 'vyzkum'."""
    s = unicodedata.normalize("NFKD", clean(s))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join(s.lower().split())


def fold_title(s):
    """fold() plus removal of gender suffixes, for matching job titles."""
    t = _GENDER.sub(" ", fold(s))
    return " ".join(t.split())


def rx(*parts):
    return re.compile("|".join(parts), re.I)


# --------------------------------------------------------------------- roles
#
# Two tiers. A STRONG match is a target role on its own, and survives words
# like "marketing" in the title -- "Data Scientist, Marketing" is still a data
# science role. A WEAK match ("AI", "research", "algorithm") only
# counts if nothing in the title says it is really a sales, backend or
# support job.

STRONG = rx(
    r"data scien", r"datov\w* (analy|vedec|scien|specialist|expert)", r"data analy", r"analyti\w* dat",
    r"dat\w* analyz", r"data (\w+ )?analyst", r"data (specialist|expert|insight)", r"insights? analyst",
    r"business intelligence", r"\bbi (analyst|analytik|developer|specialist)", r"\bbi ?/ ?data",
    r"(pricing|revenue|growth|marketing|customer|product|fraud|risk|credit)\b.{0,25}\b(analyst|analytik|analytics|scien)",
    r"zakaznick\w* analyti", r"customer (insights|analytics)", r"cenov\w* analyti", r"webov\w*/datov",
    r"model\w* (developer|vyvoj|validat|analyst)", r"vyvoj\w* model", r"(credit|kreditni\w*) ?(risk|rizik)\w* model",
    r"pojistn\w* matemati", r"actuar", r"aktuar",
    r"\bml\b", r"\bllm\b",
    r"machine learning", r"deep learning", r"reinforcement learning", r"strojov\w* uceni",
    r"\bml (engineer|scientist|researcher|developer|specialist)", r"\bmle\b",
    r"applied (ai |ml )?scien", r"research (scientist|engineer|fellow|associate)",
    r"\bresearcher\b", r"postdoc", r"post-doc", r"postdokt", r"\bph\.? ?d\b", r"doctoral", r"doktorand",
    r"member of (the )?technical staff", r"research software engineer", r"scientific (software|programmer|developer|computing)",
    r"vyzkumn\w* (pracovnik|scientist|inzenyr)", r"vedeck\w* pracovnik",
    r"statistician", r"\bstatistik", r"econometric", r"biostatistic",
    r"bioinformatic", r"cheminformatic",
    r"quantitative (research|analyst|developer|modell?er)", r"\bquant (research|analyst|dev)",
    r"\bnlp\b", r"natural language", r"computer vision",
    r"recommend(er|ation) (system|engine)", r"personali[sz]ation",
    r"decision scien", r"analytics engineer", r"operations research",
    r"\bai (engineer|scientist|researcher|developer|specialist)",
    r"\bml\s*/\s*ai\b", r"\bai\s*/\s*ml\b",
    # Scientific/PhD-shaped roles that happen to carry "developer" or
    # "engineer" in the title. Without these, "Algorithm Developer" was
    # dropped as a software job.
    r"algorithm\w* (developer|engineer|scientist|researcher|specialist)",
    r"(vyvoj|vyvojar\w*) algoritm", r"optimi[sz]ation (engineer|scientist|specialist|researcher|developer)",
    r"simulation (engineer|scientist|specialist)", r"computational (scientist|engineer|researcher)",
)

# "R&D" and "výzkum a vývoj" are departments, not roles: on 30 Nov they let 20
# electrical and hardware postings ("R&D PCB Designer", "R&D Financial
# Controller") into the queue. They are removed from a title before the WEAK
# patterns are tried, so "R&D" alone no longer makes a target role, while
# "R&D Scientist" still matches on "scientist".
DEPARTMENT = re.compile(r"\br ?& ?d\b|\brnd\b|\bvyzkum\w* a vyvoj\w*|\bvav\b")

WEAK = rx(
    r"\bai\b", r"artificial intelligence", r"umel\w* inteligenc", r"genai", r"generative",
    r"scientist", r"\bresearch\b", r"vyzkum",
    r"vyvoj algoritm", r"algorithm", r"algoritm", r"optimi[sz]ation", r"optimalizac",
    r"simulation", r"simulac", r"modell?ing", r"modelovan", r"forecast", r"predikc",
    r"computational", r"mathemati", r"matematik", r"\bquant\b", r"statistic", r"data mining",
)

# Always out, whatever else the title says.
HARD_EXCLUDE = rx(
    r"devops", r"site reliability", r"\bsre\b", r"platform engineer", r"\bsales\b", r"pre-?sales",
    r"account (executive|manager)", r"business development", r"recruit\w*",
    r"talent (acquisition|partner|sourcer)", r"customer success",
    r"product (manager|owner|marketing)", r"program manager", r"project manager", r"scrum master",
    r"projektov\w* manazer", r"produktov\w* manazer", r"financ\w* controller", r"recepcni",
    r"\bux\b", r"user research", r"market research", r"design research",
    r"security engineer", r"front-?end", r"mobile developer", r"\bqa\b", r"test (engineer|automation)",
    r"data architect", r"solutions? architect", r"enterprise architect",
    # "obchodník", "obchodní zástupce", bare "obchod" are sales jobs; "optimalizace
    # obchodu" (sales optimisation) in a data-analytics title is not (SOFT_EXCLUDE below)
    r"\brater\b", r"annotator", r"data label", r"\bobchodn\w*", r"\bobchod\b", r"\bnakup", r"\bucetni",
    r"mlops", r"llmops", r"clinical research", r"prompt", r"\bsap\b", r"master data", r"privacy",
    r"accountant", r"\bdwh\b",
    r"\bseo\b", r"web optimi[sz]ation", r"digital marketing", r"observability", r"automation specialist", r"\barchitekt\w*", r"\barchitect\b", r"\barchitects\b",
)

DATA_ENG = rx(r"data (\w+ )?engineer", r"datov\w* inzenyr", r"\bbi ?/ ?data engineer")

# Only out when the role match was WEAK.
SOFT_EXCLUDE = rx(
    r"\b(it|business|test|financial|finance|system|security|process|bom|cost|sap|aml|audit|web|gis)\w* (analyst|analytik)",
    r"(analyst|analytik)\w* (kyberneti|bezpecnost|testov|it\b|podnik)", r"financn", r"ucetn", r"chemik", r"laborant",
    r"\bteacher\b", r"ucitel", r"lektor", r"doucov",
    r"marketing", r"back-?end", r"full-?stack", r"software engineer", r"\bdeveloper\b",
    r"programator", r"vyvojar", r"\bsupport\b", r"consultant", r"konzultant",
    r"\boperations\b", r"technician", r"\btechnik\b", r"\bobchod(u|em|y|ech)\b",
)

# ------------------------------------------------------------ personal settings
#
# The parts of the rules that depend on the person searching. Defaults suit an
# English speaker with basic Czech looking for mid-level work; configure() reads
# the "languages", "focus" and "seniority" sections of data/profile.json.

LANGUAGES = ("english", "french", "german", "spanish", "italian", "portuguese", "dutch", "polish", "hungarian",
             "romanian", "swedish", "danish", "norwegian", "finnish", "japanese", "korean", "chinese", "mandarin",
             "arabic", "turkish", "hebrew", "russian", "ukrainian", "greek", "serbian", "czech", "slovak")
SETTINGS = {
    "spoken": {"english"},      # languages at working level (4 or more on the 1-6 scale below)
    "czechLevel": 1,            # 0 none, 1 basic, 2 elementary, 3 intermediate, 4 advanced, 5 excellent, 6 native
    "keepSenior": True,         # keep plain "Senior" titles in a lower-ranked group (False: drop them)
    "llmPenalty": True,         # rank LLM-centred adverts down
}


def _other_language_rx(spoken):
    other = [l for l in LANGUAGES if l not in spoken]
    alt = "|".join(other)
    look = "|".join(sorted(spoken)) or "english"
    return rx(
        r"\b(%s)[- ](speaker|speaking|native|language)" % alt,
        r"\bwith (%s)\b" % "|".join(l for l in other if l not in ("czech", "slovak", "english")),
        r"fluent in (?!%s)\w+" % look, r"bilingual", r"\b\w+ language specialist",
    )


# Roles that need a language the user does not speak (see SETTINGS["spoken"]).
OTHER_LANGUAGE = _other_language_rx(SETTINGS["spoken"])


def role_check(title):
    t = fold_title(title)
    if not t:
        return False, "no title parsed"
    m = HARD_EXCLUDE.search(t)
    if m:
        return False, "not a data/ML role (%s)" % m.group(0)
    # A pure data-engineering title is out, but "Data Analyst / Data Engineer"
    # and "Data Scientist & Engineer" are mixed roles worth a look.
    m = DATA_ENG.search(t)
    if m and not re.search(r"scien|analy|machine learning", DATA_ENG.sub(" ", t)):
        return False, "data engineering, not a data/ML role (%s)" % m.group(0)
    m = OTHER_LANGUAGE.search(t)
    if m:
        return False, "needs another language (%s)" % m.group(0)
    if STRONG.search(t):
        return True, ""
    w = DEPARTMENT.sub(" ", t)
    if WEAK.search(w):
        m = SOFT_EXCLUDE.search(w)
        if m:
            return False, "adjacent function, not a data/ML role (%s)" % m.group(0)
        return True, ""
    return False, "title is not a target role"


# ------------------------------------------------------------ the wider net
#
# 26 Nov 2026: "make sure I am not losing positions ... even if it means more
# noise; the queue can do the filtering". So a title the rules above reject is
# no longer always dropped. If it is an ADJACENT technical role that touches
# ML, data, quantitative or scientific work it is kept in a second tier,
# "wide", ranked below the core roles and shown with its own chip. What is
# still dropped outright is what no amount of ranking makes relevant: sales,
# recruiting, product management, QA, front-end, accounting, SAP.

ML_TOKEN = rx(r"\bai\b", r"\bml\b", r"machine learning", r"deep learning", r"\bllm", r"genai", r"generative", r"data scien",
              r"umel\w* inteligenc", r"strojov\w* uceni", r"computer vision", r"\bnlp\b", r"reinforcement", r"neural",
              r"research", r"scientific", r"algorithm", r"algoritm", r"simulation", r"simulac", r"robot", r"autonom", r"quant")
WIDE_FUNCTION = rx(r"\bdeveloper\b", r"software engineer", r"\bengineer\b", r"programator", r"vyvojar", r"consultant",
                   r"konzultant", r"specialist", r"mlops", r"platform", r"infrastructure", r"inzenyr")
WIDE_ALONE = rx(
    r"\bpython\b", r"\bquant\w*", r"trading (analyst|research|performance)", r"investment analyst", r"risk (analyst|model|quant)",
    r"matlab", r"simulink", r"numerical", r"scientific", r"robotics? (engineer|software|developer)", r"\bautonom", r"control (engineer|systems)",
    r"perception", r"\bslam\b", r"motion planning", r"path planning", r"cloud scientist",
    r"mathemati", r"matemati", r"physicist", r"fyzik\b", r"signal processing", r"data fusion", r"datov\w* fuz",
    r"embedded ai", r"bioinformati", r"geospatial",
)
ACADEMIC_POST = rx(r"assistant professor", r"associate professor", r"lecturer", r"odborn\w* asistent", r"\bdocent")
WIDE_NEVER = rx(
    r"\bsales\b", r"pre-?sales", r"account (executive|manager)", r"business development", r"recruit", r"talent (acquisition|partner|sourcer)",
    r"customer success", r"product (manager|owner|marketing)", r"project manager", r"program manager", r"scrum master", r"\bux\b",
    r"front-?end", r"\bqa\b", r"test (engineer|automation|analy)", r"\brater\b", r"annotator", r"data label", r"\bobchod", r"\bnakup",
    r"\bucetni", r"accountant", r"\bsap\b", r"\bseo\b", r"marketing", r"\bsupport\b", r"technician", r"\btechnik\b", r"lektor",
    r"teacher", r"ucitel", r"data entry", r"master data", r"privacy", r"security", r"bezpecnost", r"\b(it|business|test|system|process)\w* (analyst|analytik)",
    r"(analyst|analytik)\w* (it\b|testov)", r"\bit analytik", r"salesforce", r"servis", r"sklad", r"cisnik", r"reditel", r"director",
    r"full-?stack", r"ruby", r"\.net\b", r"\bjava\b", r"\bphp\b", r"react", r"oracle", r"database (admin|developer)", r"databazov",
    r"\bdba\b", r"governance", r"market research", r"user research", r"clinical research", r"devops", r"master class",
    r"power platform", r"microsoft 365", r"\bdwh\b", r"operator", r"blockchain",
)


# Jobs.cz files every advert under one or more professions ("Data scientist",
# "Machine Learning Engineer", "Datový analytik"). When a title says nothing
# useful ("Analytik", "Specialista pro modely") but the employer filed it under
# one of these, it is kept in the wider net rather than dropped.
PROFESSION_HINT = rx(r"data scien", r"machine learning", r"datov\w* analyt", r"statisti", r"matemati", r"aktuar",
                     r"pojistn\w* matemat", r"business intelligence", r"vyzkumn\w* pracovnik", r"vedeck\w* pracovnik",
                     r"research scientist", r"operations research")


def role_tier(title, professions=None):
    """
    ("core", "") -- a target role;  ("wide", why) -- adjacent, kept in the
    wider net;  (None, why) -- dropped.
    """
    ok, why = role_check(title)
    if ok:
        return "core", ""
    t = fold_title(title)
    if not t or OTHER_LANGUAGE.search(t) or WIDE_NEVER.search(t):
        return None, why
    if why == "title is not a target role" and professions:
        m = PROFESSION_HINT.search(fold(" | ".join(professions)))
        if m:
            return "wide", "the board files it under %s" % ", ".join(professions[:3])
    if ML_TOKEN.search(t) and WIDE_FUNCTION.search(t):
        return "wide", "adjacent role that touches ML or research"
    m = WIDE_ALONE.search(t)
    if m:
        return "wide", "adjacent role (%s)" % m.group(0).strip()
    if ACADEMIC_POST.search(t) and ML_FIELD_TITLE.search(t):
        return "wide", "academic post in a related field"
    return None, why


# Research track = an explicitly research post, OR any post at a research
# institution. Bare "scientist" is NOT enough: "Data Scientist" is an industry
# job, and treating it as research gave it the research-track exemptions
# (Czech-language advert allowed, anywhere in Czechia allowed).
#
# 1 Dec 2026: "R&D", "výzkum a vývoj", "koordinátor výzkumu" and the like no
# longer count. On 30 Nov they put 20 industry postings (electrical R&D
# engineers, an R&D financial controller, a receptionist "pro výzkum") on the
# research track, where the Czech-advert exemption let them through while
# Czech-written data-science adverts were dropped.
RESEARCH = rx(
    r"\bresearcher\b", r"research (scientist|engineer|fellow|associate)", r"postdoc", r"post-doc",
    r"postdokt", r"\bph\.? ?d\.? (student|candidate|position|researcher)", r"doctoral (researcher|candidate|student|position)",
    r"vyzkumn\w* (pracovnik|pracovnice)", r"\bvyzkumni(k|ce)\b", r"vedeck\w* (pracovnik|pracovnice)", r"\bvedec\b", r"\bvedkyne\b",
    r"junior research", r"research assistant", r"research software engineer",
)
INSTITUTION = rx(
    r"\bustav\b", r"institut", r"universit", r"univerzit", r"akademie", r"academy of sciences", r"\bfakult",
    r"\bav cr\b", r"\bcvut\b", r"\bctu\b", r"ciirc", r"\bvut\b", r"\bmuni\b", r"\bmff\b",
    r"laborator", r"research cent", r"vyzkumn\w* centr", r"\bcentre for\b", r"\bcenter for\b",
)


def _institution(company):
    """A research institution, not a company that merely has 'institute' or 'laboratory' in a product name."""
    c = fold(company)
    if not INSTITUTION.search(c):
        return False
    return not re.search(r"\b(s\.? ?r\.? ?o|a\.? ?s|spol|gmbh|ltd|inc|llc)\b\.?", c)


def is_research(title, company=""):
    return bool(RESEARCH.search(fold_title(title)) or _institution(company))


# ----------------------------------------------------------------- seniority
#
# The default search is for mid-level roles: lead, principal, staff, head and
# manager titles are dropped, and so are junior and intern titles. Exceptions:
#   * a title that is ALSO open to mid-level ("Senior/Medior", "Mid/Senior")
#     stays in;
#   * "Junior Researcher" stays in -- at the Czech Academy of Sciences that
#     is the formal title of a postdoc position, not an entry-level job.

# A plain "Senior" title is kept in its own group, ranked below mid-level
# roles: many "Senior Data Scientist" adverts ask for a few years' experience
# that an experienced candidate meets. Set "seniority": {"keepSenior": false}
# in the profile to drop them instead. Lead, principal, staff, head, manager
# and the like are always dropped, and so is "Senior Manager" or "Senior Lead".
SENIOR_PLAIN = rx(r"\bsenior\w*", r"\bsr\b\.?")
SENIOR = rx(
    r"\blead\b", r"\bleader\b", r"\bprincipal\b", r"\bstaff\b",
    r"\bhead\b", r"\bchief\b", r"\bdirector\b", r"\bvp\b", r"vice president", r"\bmanager\b",
    r"\bvedouci\b", r"\b(iii|iv)\b", r"\bcto\b", r"\bceo\b", r"co-?founder",
)
SENIOR_NOTE = "senior title -- kept in the Senior group"
JUNIOR = rx(
    r"\bjunior\b", r"\bjr\b\.?", r"\bintern\b", r"internship", r"\btrainee\b", r"zacinajici", r"\bstudent",
    r"asis+tant", r"^associate\b", r"\bassociate (data|analyst|scientist|engineer)", r"dobrovolnik",
    r"graduate (program|scheme)", r"\bstaz\b", r"\bstazist", r"praktikant", r"absolvent",
    r"working student", r"\bbrigad",
)
MID = rx(r"\bmedior\b", r"\bmid\b", r"mid-?level", r"\bmiddle\b", r"\bregular\b", r"intermediate", r"\bii\b")
# "Junior Quant Researcher" at a trading firm is the usual first title after a PhD (Cocuma, 30 Nov).
JUNIOR_RESEARCH_OK = rx(r"junior (quant\w* )?research", r"junior (research )?scientist", r"postdoc", r"postdokt", r"\bph\.? ?d\b")
BADGE_SENIOR = rx(r"^\s*(senior level|senior)\s*$")
BADGE_HARD = rx(r"^\s*(expert/leader|lead|executive|junior|internship|intern)\s*$")


def seniority_check(title, card_lines=()):
    t = fold_title(title)
    # "Member of Technical Staff" is the ordinary engineer/researcher title at AI labs, not a staff-level one.
    # Lead/manager words are checked before the mid-level exception: "Machine Learning Engineering
    # Manager II" was kept as "open to mid-level" because of its "II".
    m = SENIOR.search(re.sub(r"member of (the )?technical staff", " ", t))
    if m:
        return False, "senior/lead title (%s)" % m.group(0).strip()
    if MID.search(t):
        return True, "open to mid-level"
    m = JUNIOR.search(t)
    if m and not JUNIOR_RESEARCH_OK.search(t):
        return False, "junior/intern title (%s)" % m.group(0).strip()
    if SENIOR_PLAIN.search(t):
        if not SETTINGS["keepSenior"]:
            return False, "senior title"
        return True, SENIOR_NOTE
    for line in card_lines or ():
        f = fold(line)
        if BADGE_HARD.search(f):
            return False, "board labels it %s" % line.strip()
        if BADGE_SENIOR.search(f):
            # 26 Nov: a bare "Senior" badge is no longer a reason to drop. On Himalayas it
            # removed 31 postings with ordinary titles ("Data Scientist", "AI Researcher",
            # "Research Scientist - Generative Audio"). Kept, flagged, ranked lower.
            return True, "board labels it Senior -- check the advert"
    return True, ""


def is_senior_group(row):
    return str(row.get("seniorityNote") or "").startswith("senior title")


# ------------------------------------------------------------------ location
#
# Track A (industry): Prague, hybrid Prague, or remote with Czechia or the EU
# eligible. Track B (research): anywhere in Czechia, or remote. A remote role
# restricted to a list of countries that does not include Czechia is out --
# "Remote, Poland" means you must live in Poland.

PRAGUE = rx(r"\bprague\b", r"\bpraha\b", r"\bpraze\b", r"hlavni mesto")
CZ = rx(
    r"\bprague\b", r"\bpraha\b", r"\bpraze\b", r"czech", r"\bcze\b", r"\bcesko", r"ceska republika",
    r"\bbrno\b", r"ostrava", r"plzen", r"olomouc", r"liberec", r"hradec", r"pardubic", r"budejovic",
    r"\bzlin\b", r"usti nad", r"jihlava", r"kladno",
    # 1 Dec 2026: smaller towns, so that an address read from the advert ("Velkomoravská 3869/97, Hodonín")
    # is recognised as outside Prague rather than "location not parsed"
    r"hodonin", r"prerov", r"prostejov", r"\bopava", r"frydek", r"karvin", r"havirov", r"trinec", r"\bmost\b", r"chomutov",
    r"teplice", r"decin", r"karlovy vary", r"\bcheb\b", r"sokolov", r"\btabor\b", r"\bpisek\b", r"jindrichuv", r"trebic",
    r"znojmo", r"breclav", r"vyskov", r"blansko", r"kromeriz", r"uhersk", r"vsetin", r"valassk", r"novy jicin", r"mlada boleslav",
    r"\bkolin\b", r"kutna hora", r"pribram", r"\bberoun", r"melnik", r"nymburk", r"benesov", r"rakovnik", r"jablonec",
    r"trutnov", r"nachod", r"chrudim", r"svitavy", r"sumperk", r"jesenik", r"litomerice", r"\blouny", r"klatovy", r"domazlice",
    r"\btachov", r"rokycany", r"strakonic", r"prachatic", r"cesky krumlov", r"pelhrimov", r"havlickuv brod", r"zdar nad",
    r"cesky tesin", r"bohumin", r"koprivnic", r"\bsenov\b", r"ricany", r"\bslany\b", r"roudnice", r"litomysl", r"klasterec",
    r"vimperk", r"\bhorovice", r"\bkadan\b", r"zatec", r"neratovic", r"brandys nad", r"celakovic", r"lysa nad",
)
# a Czech postcode: 1xx xx is Prague, anything from 2 to 7 is elsewhere in Czechia
CZ_POSTCODE = re.compile(r"(?<![\d.,])([1-7])\d{2} ?\d{2}(?![\d.,])")
REMOTE = rx(
    r"\bremote\b", r"anywhere", r"worldwide", r"work from home", r"home ?office", r"na dalku",
    r"z domova", r"vzdalen", r"telecommute", r"distributed", r"home[- ]based", r"full_remote",
)
# 1 Dec 2026: the on-site check used to know only the cities below, so on-site
# roles in Vilnius, Sofia, Puchov, Geneva and Geel (4 Day Week) passed as
# "location not stated". Any named country or city abroad now counts.
ABROAD_COUNTRY = rx(
    r"\balbania\b", r"\bandorra\b", r"\barmenia\b", r"\baustria\b", r"\bazerbaijan\b", r"\bbelarus\b", r"\bbelgium\b",
    r"\bbosnia\b", r"\bbulgaria\b", r"\bcroatia\b", r"\bcyprus\b", r"\bdenmark\b", r"\bestonia\b", r"\bfinland\b",
    r"\bfrance\b", r"\bgeorgia\b", r"\bgermany\b", r"\bgreece\b", r"\bhungary\b", r"\biceland\b", r"\bireland\b",
    r"\bitaly\b", r"\bkosovo\b", r"\blatvia\b", r"\bliechtenstein\b", r"\blithuania\b", r"\bluxembourg\b", r"\bmalta\b",
    r"\bmoldova\b", r"\bmonaco\b", r"\bmontenegro\b", r"\bnetherlands\b", r"\bnorway\b", r"\bpoland\b", r"\bportugal\b",
    r"\bromania\b", r"\bserbia\b", r"\bslovakia\b", r"\bslovenia\b", r"\bspain\b", r"\bsweden\b", r"\bswitzerland\b",
    r"\bturkey\b", r"\bturkiye\b", r"\bukraine\b", r"\bunited kingdom\b", r"\bengland\b", r"\bscotland\b", r"\bwales\b",
    r"\bchina\b", r"\bhong kong\b", r"\btaiwan\b", r"\bkorea\b", r"\bvietnam\b", r"\bthailand\b", r"\bmalaysia\b",
    r"\bindonesia\b", r"\bpakistan\b", r"\bbangladesh\b", r"\bunited arab emirates\b", r"\buae\b", r"\bdubai\b",
    r"\bsaudi\b", r"\bqatar\b", r"\begypt\b", r"\bnigeria\b", r"\bkenya\b", r"\bsouth africa\b", r"\bmorocco\b",
    r"\bchile\b", r"\bcolombia\b", r"\bperu\b", r"\buruguay\b", r"\bcosta rica\b",
)
ABROAD_CITY = rx(
    r"vilnius", r"\briga\b", r"tallinn", r"\bsofia\b", r"bucharest", r"belgrade", r"zagreb", r"ljubljana", r"athens",
    r"\bathina\b", r"thessaloniki", r"\brome\b", r"\bmilan\b", r"\bturin\b", r"\btorino\b", r"\bgeneva\b", r"\bgeneve\b",
    r"lausanne", r"\bbasel\b", r"\bbern\b", r"stockholm", r"copenhagen", r"\boslo\b", r"helsinki", r"brussels",
    r"antwerp", r"\bghent\b", r"\bgeel\b", r"rotterdam", r"eindhoven", r"\butrecht\b", r"\bdelft\b", r"\bhamburg\b",
    r"frankfurt", r"stuttgart", r"cologne", r"\bkoln\b", r"dusseldorf", r"dresden", r"leipzig", r"tubingen",
    r"darmstadt", r"karlsruhe", r"heidelberg", r"\bgraz\b", r"\blinz\b", r"salzburg", r"innsbruck", r"\bkosice\b",
    r"\bzilina\b", r"\bpuchov\b", r"\bporto\b", r"valencia", r"\bmalaga\b", r"\bseville\b", r"\blyon\b", r"grenoble",
    r"toulouse", r"\bnice\b", r"cambridge", r"oxford", r"edinburgh", r"manchester", r"bristol", r"\bcork\b",
    r"istanbul", r"\bkyiv\b", r"\blviv\b", r"\btokyo\b", r"\bseoul\b", r"\bbeijing\b", r"shanghai", r"shenzhen",
    r"\bsydney\b", r"melbourne", r"\bmontreal\b", r"vancouver", r"chicago", r"los angeles", r"\bdenver\b",
    r"pittsburgh", r"\batlanta\b", r"palo alto", r"mountain view", r"sunnyvale", r"\bwashington\b", r"hyderabad",
    r"\bpune\b", r"chennai", r"\bdelhi\b", r"gurgaon", r"noida", r"\bmumbai\b",
)
ABROAD = re.compile(ABROAD_COUNTRY.pattern + "|" + ABROAD_CITY.pattern, re.I)
EU_SCOPE = rx(r"europe", r"\beu\b", r"emea", r"\bcet\b", r"\bcest\b", r"czech", r"worldwide", r"anywhere", r"global")
NON_EU = rx(
    r"\busa?\b", r"united states", r"\bu\.s\.", r"canada", r"latam", r"latin america", r"brazil",
    r"argentina", r"mexico", r"\bindia\b", r"apac", r"australia", r"new zealand", r"\buk\b",
    r"united kingdom", r"ireland", r"israel", r"philippines", r"singapore", r"japan", r"africa",
    r"poland", r"germany", r"netherlands", r"portugal", r"spain", r"france", r"finland", r"serbia",
    r"romania", r"north macedonia", r"\bus only",
)
FOREIGN_ONSITE = rx(
    r"warszaw", r"warsaw", r"krakow", r"wroclaw", r"gdansk", r"poznan", r"lodz", r"katowice",
    r"gliwice", r"lublin", r"szczecin", r"berlin", r"munich", r"munchen", r"vienna", r"wien",
    r"bratislava", r"budapest", r"london", r"amsterdam", r"paris", r"dublin", r"zurich", r"lisbon",
    r"madrid", r"barcelona", r"new york", r"san francisco", r"austin", r"seattle", r"boston",
    r"toronto", r"bangalore", r"bengaluru", r"tel aviv",
)


def location_check(location_text, research=False, assume=None, require_remote=False):
    """
    Returns (ok, reason, note). `note` is set when the row passes but the
    location could not be fully established -- it goes into the fit notes.
    """
    t = fold(location_text)
    remote = bool(REMOTE.search(t)) or assume == "remote"
    pc = CZ_POSTCODE.search(t)
    if PRAGUE.search(t) or (pc and pc.group(1) == "1" and not CZ.search(t)):
        return True, "", "Prague" + (" (remote possible)" if remote else "")
    if remote:
        scope = set(m.group(0) for m in EU_SCOPE.finditer(t))
        if scope and scope != {"europe"}:
            return True, "", "remote; Europe/EU/Czechia in scope"
        place = ABROAD.search(t) or FOREIGN_ONSITE.search(t)
        country = ABROAD_COUNTRY.search(t)
        if scope and place:
            # "Madrid, Spain, Europe, ..., remote": 4 Day Week names the continent of every
            # role, so "Europe" here is not a statement that all of Europe may apply.
            return True, "", "remote, but tied to %s -- confirm Czechia" % place.group(0)
        if scope:
            return True, "", "remote; Europe/EU/Czechia in scope"
        m = NON_EU.search(t)
        if m:
            return False, "remote but restricted to a list without Czechia (%s)" % m.group(0), ""
        city = ABROAD_CITY.search(t) or FOREIGN_ONSITE.search(t)
        if city:                     # an office city with a remote option: "Warszawa | Fully remote", "Zurich, Switzerland | Remote"
            return True, "", "remote, office in %s -- confirm Czechia" % city.group(0)
        if country:                  # only countries: "Remote, Lithuania" means living in Lithuania
            return False, "remote but restricted to a list without Czechia (%s)" % country.group(0), ""
        return True, "", "remote; eligible countries not stated -- confirm Czechia"
    m = CZ.search(t) or (pc if pc and assume == "cz" else None)
    if m:
        if research:
            return True, "", "elsewhere in Czechia (%s) -- research track allows it" % m.group(0)
        return False, "on-site in Czechia outside Prague (%s)" % m.group(0), ""
    m = FOREIGN_ONSITE.search(t) or NON_EU.search(t) or ABROAD.search(t)
    if m and assume == "abroad":
        return True, "", "elsewhere (%s) -- would mean relocating" % m.group(0)
    if m:
        return False, "on-site outside Czechia (%s)" % m.group(0), ""
    if require_remote:
        return False, "not marked remote, on a board whose on-site roles are outside Czechia", ""
    if assume == "abroad":
        return True, "", "elsewhere (%s) -- would mean relocating" % " ".join(str(location_text or "abroad").split())[:50]
    if assume == "cz":
        return True, "", "location not parsed; board is Czech"
    return True, "", "location not stated -- check"


# ------------------------------------------------------------------ language
#
# Track A: skip a Czech requirement, and skip a posting written in Czech
# unless it says English is the working language. Track B: a Czech-language
# ADVERT is fine (institutes often advertise in Czech while the lab works in
# English); only a Czech REQUIREMENT rules it out.

_PROPER_NOUNS = [
    (re.compile(r"czech republic", re.I), "czechrepublic"),
    (re.compile(r"czech technical", re.I), "czechtechnical"),
    (re.compile(r"czech academy", re.I), "czechacademy"),
    (re.compile(r"czech (institute|university)", re.I), r"czech\1"),
]
CZ_REQUIRED = rx(
    r"(czech|cestin\w*|cesk\w* jazyk|slovak)(\s+(or|and|/)\s+(slovak|czech|english))?\s*(language\s*)?"
    r"(is\s+|are\s+)?(required|mandatory|a must|essential|necessary|needed)",
    r"(fluent|native|excellent|good|strong|professional|advanced|business)[- ](level\s+)?"
    r"(command\s+of\s+|knowledge\s+of\s+|in\s+)?(czech|cestin)",
    # "plynulou znalost českého nebo slovenského jazyka", "aktivní znalost češtiny", "plynulá čeština"
    r"(znalost\w*|plynul\w*|aktivn\w*|vyborn\w*|perfektn\w*|dobr\w*|komunikativn\w*)\s+(\w+\s+){0,2}"
    r"(cestin|cesk\w* (nebo |a |ci |/ ?)?(slovensk\w* )?jazyk|cesk\w* nebo slovensk|\bcj\b)",
    r"plynul\w*\s+(\w+\s+){0,3}(cesky|slovensky)\b",                      # "plynule anglicky a česky"
    r"(cestin\w*|cesk\w* jazyk\w*)\s+(je\s+)?(\(\s*)?(nutn|podmink|nezbytn|nutnost|na komunikativn|na urovni)",
    r"(cestin\w*|cesk\w* jazyk\w*|slovensk\w* jazyk\w*|cesky|slovensky)[^.;]{0,40}rodil\w* mluvc",
    r"czech.{0,15}\b(b1|b2|c1|c2)\b", r"(cestin|cesk\w* jazyk)\w*.{0,15}\b(b1|b2|c1|c2)\b",
)
PLUS_WORDS = rx(r"\bplus\b", r"advantage", r"vyhod", r"nice to have", r"bonus", r"welcome", r"preferred", r"beneficial")
ENGLISH_WORKING = rx(
    r"working language (is )?english", r"english[- ](speaking|language) (team|environment|company|workplace)",
    r"(communication|work) (is |will be )?(conducted |done )?in english", r"company language (is )?english",
    # Czech inflects: "pracovni jazyk", "pracovnim jazykem", "pracovniho jazyka".
    r"pracovni\w* jazyk\w* (je )?anglic", r"komunikac\w* (probiha )?v anglictin",
    r"anglictin\w* (je )?(pracovni|hlavni|firemni)\w* jazyk", r"english only",
    r"cestin\w* (neni|nebude) (nutn|potreb|vyzadov|podminkou)",
    r"no czech (required|needed)", r"czech (is )?not required", r"nevyzadujeme cestin",
    r"don'?t (need to )?speak czech", r"no need (to speak|for) czech",
)
CZECH_CHARS = re.compile(r"[ěščřžůťďňĚŠČŘŽŮŤĎŇ]")
CZECH_TITLE_WORDS = rx(
    r"analytik", r"vyvojar", r"programator", r"specialista", r"pracovnik", r"inzenyr", r"konzultant",
    r"vedouci", r"referent", r"technik", r"spravce", r"manazer", r"vyzkumn", r"vedeck", r"datov",
    r"statistik", r"matematik", r"stazist", r"absolvent", r"lektor", r"uceni\b", r"inteligenc",
)


_CZ_STOP = set("""se na je pro ze do nebo jsme budete nas nase nasi vas vam ktery ktera ktere kteri pri jako
si tak ve po od mate nabizime pozadujeme hledame prace praci jste bude budou take nebo ale aby jeho jejich
tym tymu spolecnost zkusenosti zkusenost znalost vzdelani nastup uvazek mzda pozice nabidka muzete byt mit
co ocekavame nabidneme proc napln nasim nasich vasi vase u nas k v z""".split())
_EN_STOP = set("""the and with you our for will of to in is are we your as on that or be have an this
by from at it their they who what can team experience work role skills about more join looking
strong ability must should including within across using build""".split())
_WORD = re.compile(r"[a-z]+")


def language_counts(text):
    """(czech function words, english function words) in the text."""
    toks = _WORD.findall(fold(text))
    return sum(t in _CZ_STOP for t in toks), sum(t in _EN_STOP for t in toks)


def written_in_czech(text):
    """
    True when the text is predominantly Czech, judged by which language's
    function words dominate.

    The first version counted Czech-only letters and called anything over 1%
    Czech. On 19 Nov that dropped English adverts from Jobs.cz -- "Group Data
    Scientist" at Dr.Max, "Full-Stack Data Scientist" -- because the page text
    around the advert (menus, footer, "Odpovědět", "Uložit nabídku") is Czech
    and pushed a fully English ad to 1.5-1.8%. Function words do not have that
    problem: a 600-word English ad outvotes 60 words of Czech page furniture.

    The function words alone also call Portuguese and Slovenian Czech ("se",
    "na", "do"), so some letters only Czech uses must be present as well.
    """
    if not text or len(text) < 200:
        return False
    cz, en = language_counts(text)
    return cz >= 12 and cz > en and len(CZECH_CHARS.findall(text)) >= 5


def title_is_czech(title):
    return bool(CZECH_CHARS.search(title or "")) or bool(CZECH_TITLE_WORDS.search(fold(title)))


_CLAUSE_END = re.compile(r"[.;!?\n\u2022\u2714\u2713|]")


def czech_requirement(text):
    """
    Return the matching snippet if the text requires Czech, else ''.

    A "plus" word only cancels a match in the same clause. With a 60-character
    window, "Plynulá čeština a angličtina. Výhodou je zkušenost se sázkami"
    (Ematiq, 30 Nov) read as "Czech is an advantage".
    """
    t = "\n".join(fold(l) for l in str(text or "").split("\n"))
    for pat, rep in _PROPER_NOUNS:
        t = pat.sub(rep, t)
    for m in CZ_REQUIRED.finditer(t):
        a = max([0] + [x.end() for x in _CLAUSE_END.finditer(t, max(0, m.start() - 160), m.start())])
        e = _CLAUSE_END.search(t, m.end())
        clause = t[a: e.start() if e else min(len(t), m.end() + 160)]
        if PLUS_WORDS.search(clause):
            continue
        return " ".join(t[max(0, m.start() - 30): m.end() + 30].split())
    return ""


# ------------------------------------------------- structured language fields
#
# Two Czech boards state the required languages in a fixed field, which is
# more reliable than anything read from the advert's prose:
#
#   Jobs.cz    "Požadované jazyky" / "Čeština (Výborná), Angličtina (Pokročilá)"
#   Jobstack   "Jazyky" / "Česky –" / "plynule" / "Anglicky –" / "domluvit se"
#
# A requirement above the user's own Czech level (SETTINGS["czechLevel"], from
# "languages" in the profile; basic by default) drops the posting when it is
# intermediate or higher. Beginner or elementary Czech, or Jobstack's "reading
# documentation", is not treated as a requirement.

_LEVEL_CS = {  # Jobs.cz levels, folded
    "zakladni": 1, "zacatecnik": 1, "mirne pokrocila": 2, "mirne pokrocily": 2,
    "stredne pokrocila": 3, "stredne pokrocily": 3, "pokrocila": 4, "pokrocily": 4,
    "vyborna": 5, "vyborny": 5, "rodily mluvci": 6, "aktivni": 4, "plynula": 5,
}
_LEVEL_JOBSTACK = {"cteni dokumentace": 1, "domluvit se": 3, "plynule": 5, "rodily mluvci": 6}
_LANG = {"cestina": "cs", "cesky": "cs", "slovenstina": "sk", "slovensky": "sk", "anglictina": "en", "anglicky": "en",
         "nemcina": "de", "nemecky": "de"}
LEVEL_NAMES = {1: "basic", 2: "elementary", 3: "intermediate", 4: "advanced", 5: "excellent", 6: "native"}


def structured_languages(text):
    """
    {"cs": level, "en": level, ...} from a board's language field, levels 1-6
    (see LEVEL_NAMES), or {} when the advert has no such field. Alternatives
    ("Němčina (Pokročilá) nebo Angličtina (Pokročilá)") are all listed.
    """
    out = {}
    if not text:
        return out
    t = "\n".join(fold(l) for l in str(text).split("\n"))        # fold() would join the lines
    m = re.search(r"pozadovane jazyky\s*\n?([^\n]{2,200})", t)
    if m:
        field = re.split(r"zarazeno|pozadovane vzdelani|typ pracovniho", m.group(1))[0]
        for lang, lvl in re.findall(r"([a-z]+)\s*\(([a-z ]+)\)", field):
            code = _LANG.get(lang)
            if code:
                out[code] = max(out.get(code, 0), _LEVEL_CS.get(lvl.strip(), 3))
        if out:
            return out
    m = re.search(r"\njazyky\s*\n((?:[^\n]{1,40}\n){1,8})", "\n" + t)
    if m:
        for lang, lvl in re.findall(r"(cesky|slovensky|anglicky|nemecky)\s*[-\u2013]?\s*\n?\s*([a-z ]{4,25})", m.group(1)):
            lvl = lvl.strip()
            out[_LANG[lang]] = max(out.get(_LANG[lang], 0), next((v for k, v in _LEVEL_JOBSTACK.items() if lvl.startswith(k)), 3))
    return out


# ---------------------------------------- signals that a Czech advert may be English-friendly
#
# An advert written in Czech, with no Czech requirement stated, is kept only
# when it shows that English is used at work or that the team is
# international (for users whose Czech is below working level). A bare "znalost AJ" (some English) is
# not enough: most Czech-language adverts ask for it and work in Czech.

ENGLISH_STRONG = rx(
    r"(plynul|aktivn|pokrocil|vyborn|perfektn|vyborne|vysok)\w* (uroven\w* |znalost\w* )?(anglic|aj\b)",
    r"anglic\w* (jazyk\w* )?(na )?(urovni |uroven )?(b2|c1|c2)\b", r"\baj (na urovni )?(b2|c1|c2)\b",
    r"(komunikac|prezentac|spolupra|jednan|meeting|porad)\w* [^.]{0,40}v anglictin", r"v anglictine",
    r"anglictin\w* (je )?(denne|kazdodenne|bezne)", r"denn\w* (pouzivan|komunikac)\w* [^.]{0,20}anglic",
    r"fluent (in )?english", r"english (at )?(b2|c1|c2)\b", r"(excellent|strong|very good|professional) english",
    r"english version below", r"english speaking",
)
ENGLISH_ANY = rx(r"anglic", r"\baj\b", r"english")
INTERNATIONAL = rx(
    # the team or the daily work, not ownership: "součástí mezinárodní skupiny X" says nothing about the working language
    r"mezinarodn\w* (tym|prostred|koleg|projekt)", r"spolupra\w* s mezinarodn", r"(s|v|do) mezinarodn\w* (tym|prostred)",
    r"zahranicn\w* (koleg|tym)", r"(koleg\w*|tym\w*) (z|ze) (celeho sveta|zahranici|ruznych zemi|evropy)", r"globaln\w* tym",
    r"international (team|environment|colleagues|projects)", r"multinational team", r"cross-?border team", r"global team",
)


def english_signals(text, langs=None):
    """What in a Czech-written advert suggests English is used at work: a list of short labels."""
    t = fold(text or "")
    out = []
    langs = langs if langs is not None else structured_languages(text)
    if langs.get("en", 0) >= 4 and not langs.get("cs") and not langs.get("sk"):
        out.append("board lists English (%s), not Czech" % LEVEL_NAMES[langs["en"]])
    elif langs.get("en", 0) >= 3 and not langs.get("cs") and not langs.get("sk"):
        out.append("board lists English, not Czech")
    if ENGLISH_STRONG.search(t):
        out.append("English used at work")
    if INTERNATIONAL.search(t):
        out.append("international team")
    _cz, en = language_counts(text or "")
    if en >= 40:
        out.append("part of the advert is in English")
    return out


# Adverts written in a language the user does not read are as much a requirement as
# a Czech one: a German-language advert on Arbeitnow wants German. Only words
# that do not also occur in Czech or English are counted.
_OTHER_STOP = {
    "German": set("und der die das mit fur wir sie ist nicht auf eine einen ihre unsere bei oder werden sind ihr ihnen uber zum zur".split()),
    "French": set("et les des pour avec nous vous une est dans sur votre notre sont aux qui vos chez".split()),
    "Spanish or Portuguese": set("y los las para con nosotros una por del sus nuestro como esta somos em os voce nossa sao nao uma".split()),
    "Polish": set("oraz jest dla przez ktore sie jestes bedziesz wymagania oferujemy zespole".split()),
}


def other_language(text):
    """The language a non-English, non-Czech advert is written in, or ''."""
    if not text or len(text) < 300:
        return ""
    toks = _WORD.findall(fold(text))
    _cz, en = language_counts(text)
    best, n = "", 0
    for name, words in _OTHER_STOP.items():
        if any(l in SETTINGS["spoken"] for l in name.lower().split(" or ")):
            continue
        k = sum(t in words for t in toks)
        if k > n:
            best, n = name, k
    return best if n >= 15 and n > 1.5 * en else ""


def language_check(title, description, research=False, declared=None):
    """
    Returns (ok, reason, working_language_note).

    declared: the advert language a board states ("en"/"cs", Jobs.cz). It is a
    strong hint, not proof: Dr.Max's English "Group Data Scientist" advert is
    labelled "cs" there.
    """
    own = SETTINGS["czechLevel"]
    if description:
        langs = structured_languages(description)
        cz_level = max(langs.get("cs", 0), langs.get("sk", 0))
        if cz_level >= 3 and cz_level > own:
            return False, "Czech required: the board's language field asks for %s Czech" % LEVEL_NAMES[cz_level], ""
        snippet = czech_requirement(description) if own < 4 else ""
        if snippet:
            return False, "Czech required: \"...%s...\"" % snippet, ""
        if own >= 4 and written_in_czech(description):
            return True, "", "advert in Czech (you work in Czech)"
        english = bool(ENGLISH_WORKING.search(fold(description)))
        basic = " (basic Czech listed)" if cz_level else ""
        other = "" if english else other_language(description)
        if other and not written_in_czech(description):
            return False, "advert written in %s" % other, ""
        if written_in_czech(description) and not english:
            if declared == "en":
                return True, "", "board marks the advert as English" + basic
            if research:
                return True, "", "advert written in Czech; check the lab's working language" + basic
            sig = english_signals(description, langs)
            if sig:
                return True, "", "Czech advert; " + ", ".join(sig) + basic + " -- check the working language"
            return False, "posting written in Czech, no English or international signals", ""
        if english:
            return True, "", "English stated as working language" + basic
        if langs.get("en") and not cz_level:
            return True, "", "posting in English; the board lists English only"
        return True, "", "posting in English; working language not stated" + basic
    if declared == "en":
        return True, "", "board marks the advert as English (description not checked)"
    if title_is_czech(title) and own < 4:
        if research:
            return True, "", "Czech title; description not checked"
        return False, "Czech-language title and no description fetched to check", ""
    return True, "", "not checked (no description fetched)"


def is_czech_advert(row):
    return str(row.get("languageNote") or "").startswith("Czech advert")


# ------------------------------------------------------------------- scoring

_KW = {}


def _kw(k):
    """Whole-word pattern for a keyword. Plain substring matching made
    'intern' hit 'international team' and cost a good posting 40 points."""
    if k not in _KW:
        _KW[k] = re.compile(r"(?<![a-z0-9])" + re.escape(fold(k)) + r"(?![a-z0-9])")
    return _KW[k]


# Czech terms and the English words the ranking patterns and profile keywords
# use. A Czech advert about predictive modelling scored about 1 of 22 on focus
# on 30 Nov because every pattern was English; the gloss is appended to the
# text that is matched, so nothing else needs a Czech twin.
CZ_GLOSS = [
    (r"strojov\w* uceni", "machine learning"), (r"hlubok\w* uceni", "deep learning"),
    (r"neuronov\w* sit", "neural network"), (r"posilovan\w* uceni", "reinforcement learning"),
    (r"umel\w* inteligenc", "artificial intelligence"), (r"predikc\w*|prediktivn\w*", "predictive model"),
    (r"prognoz\w*|predpoved\w*", "forecasting"), (r"casov\w* rad", "time series"), (r"kauzaln\w*", "causal inference"),
    (r"statistick\w* (model|metod|analyz)\w*", "statistical model"), (r"bayes\w*", "bayesian"),
    (r"doporucov\w*", "recommender recommendation"), (r"optimaliz\w*", "optimization"), (r"simulac\w*", "simulation"),
    (r"detekc\w* anomali\w*", "anomaly detection"), (r"(detekc|odhalovan)\w* podvod\w*", "fraud detection"),
    (r"cenotvorb\w*|cenov\w* model\w*", "pricing model"), (r"(predikc|planovan)\w* poptavk\w*", "demand planning"),
    (r"odliv\w* zakazniku", "churn"), (r"segmentac\w*", "segmentation"), (r"zpracovan\w* prirozen\w* jazyk\w*", "natural language nlp"),
    (r"pocitacov\w* videni", "computer vision"), (r"robotik\w*|robotick\w*|\brobot(y|u|em|i)?\b", "robotics"),
    (r"autonomn\w* (system|vozid|rizen|robot|agent|mobilit)\w*", "autonomous system"),   # not "pracovat autonomně"
    (r"(vice|multi)-?agentn\w*", "multi-agent"), (r"teori\w* her", "game theory"), (r"rozhodovan\w* (za|pod) nejistot", "decision making under uncertainty"),
    (r"matematick\w* model\w*", "mathematical model"), (r"(vedeck|odborn)\w* (publikac|clank)\w*", "publications"),
    (r"doktorsk\w*|\bph\.? ?d", "phd"), (r"velk\w* jazykov\w* model\w*", "large language model llm"),
    (r"generativn\w* (ai|umel)", "generative ai"), (r"agentn\w* (system|ai|workflow|resen)\w*", "agentic"),
    (r"experiment\w* (design|navrh)|navrh\w* experiment\w*|a/b test\w*", "experimental design a/b test"),
]
_CZ_GLOSS = [(re.compile(p), g) for p, g in CZ_GLOSS]


def gloss(text):
    """English words for the Czech terms in already-folded text ('' when there are none)."""
    return " ".join(g for p, g in _CZ_GLOSS if p.search(text))


def score(row, positive, negative):
    """Keyword triage score. A title match counts twice. Returns (score, hits)."""
    title = fold(row.get("title"))
    blob = fold(" ".join(str(row.get(k) or "") for k in ("title", "company", "location", "raw", "salary")))
    blob += " " + fold((row.get("description") or "")[:4000])
    blob += " " + gloss(blob)
    title = title + " " + gloss(title)
    s, hits = 0, []
    for kw, w in (positive or {}).items():
        pat = _kw(kw)
        if pat.search(blob):
            s += w
            hits.append("+" + kw)
        if pat.search(title):
            s += w
            hits.append("+%s(title)" % kw)
    for kw, w in (negative or {}).items():
        if _kw(kw).search(blob):
            s += w
            hits.append(kw)
    return s, ", ".join(hits[:14])


# ------------------------------------------------------------- focus and field
#
# The default focus, which a profile can replace ("focus": {"primary": [...],
# "applied": [...]}): research engineer or scientist roles in reinforcement
# learning, multi-agent systems, robust ML and autonomous systems (primary),
# and applied predictive modelling (applied). LLM-centred roles are ranked
# down unless the advert welcomes general ML researchers ("llmPenalty": false
# switches this off); nothing is dropped for being LLM.

RL_FOCUS = rx(
    r"reinforcement learning", r"\brl\b", r"multi-?agent", r"\bmarl\b",
    r"autonomous (system|vehicle|driving|agent|robot|mobility)", r"\bautonomy\b", r"self-driving", r"robotic", r"\brobot",
    r"sequential decision", r"decision[- ]making under", r"planning under uncertainty", r"optimal control", r"control theory",
    r"model predictive control", r"game theor", r"\bbandit", r"sim-?to-?real", r"\bswarm",
    r"robust(ness)? (ml|machine learning|learning|rl|ai|optimi)", r"distribution shift",
    r"safe (rl|reinforcement|ai|learning)", r"posilovan\w* uceni", r"multiagent", r"autonomni",
)
PREDICTIVE = rx(
    r"forecast", r"time[- ]series", r"predictive model", r"prediction model", r"causal", r"uplift", r"experiment(ation| design|al design)",
    r"a/b test", r"\bchurn", r"propensity", r"recommend", r"bayesian", r"anomaly detection", r"fraud detection",
    r"statistical model", r"graph (neural|ml|machine learning|learning)", r"\bgnn", r"survival analysis", r"demand (planning|model)",
    r"pricing model", r"simulation", r"predikc", r"prognoz",
)
PHD_SIGNAL = rx(
    r"\bph\.? ?d\b", r"doctora", r"doktor", r"publication", r"publish", r"peer[- ]review", r"research (background|experience|track record)",
    r"scientific (rigou?r|method|approach|background)", r"academic", r"conference (paper|publication)", r"neurips|icml|iclr|aamas|aaai|ijcai",
)
LLM = rx(
    r"\bllms?\b", r"large language model", r"generative ai", r"\bgen ?ai\b", r"\bprompt", r"\brag\b", r"retrieval[- ]augmented",
    r"fine-?tun", r"langchain", r"llamaindex", r"\bopenai\b", r"chatbot", r"conversational ai", r"agentic", r"\bai agents?\b",
    r"copilot", r"foundation model", r"\bdiffusion\b", r"text-to-", r"generative (audio|video|image|model)", r"transformer-based",
    r"\bgpt\b", r"inference optimi", r"distillation", r"token", r"hugging ?face", r"vector (database|store|search)",
)
OPEN_DOOR = rx(
    r"strong (general )?(ml|machine learning|research|mathematical|quantitative) (fundamentals|background|foundation|skills)",
    r"willing(ness)? to learn", r"we('ll| will) teach", r"learn(ing)? on the job", r"room to (learn|grow)",
    r"no (prior |previous )?(llm|nlp|genai|generative) experience (is )?(required|needed|necessary)",
    r"(llm|nlp|genai) experience is (a plus|nice|not required|optional)", r"from (other|adjacent|any) (ml |machine learning )?(fields?|areas?|backgrounds?)",
    r"researchers? from", r"phd in (computer science|machine learning|statistics|mathematics|physics|a quantitative|related)",
    r"background in .{0,50}(reinforcement|statistic|optimi[sz]ation|control|probab)",
)

# Research posts are only relevant in the searcher's field. In early sweeps,
# postdocs in structural biology, fluid mechanics and plant biochemistry ranked
# high because "postdoc" alone earned full role points.
OFF_FIELD = rx(
    r"biolog", r"biochem", r"protein", r"genet", r"genom", r"cancer", r"\bcell", r"\bplant", r"phyto", r"chemi", r"physic", r"fyzik",
    r"plasma", r"\bnano", r"material", r"fluid", r"mechanic", r"geolog", r"astro", r"medic", r"clinic", r"pharma", r"ecolog",
    r"zoolog", r"histor", r"\blaw\b", r"legal", r"linguist", r"philolog", r"area studies", r"sociolog", r"psycholog", r"archaeolog",
    r"theolog", r"pedagog", r"andragog", r"structural", r"diamond", r"radiat", r"nuclear", r"jadern", r"laser", r"optic", r"photon",
    r"spectroscop", r"crystal", r"polymer", r"catal", r"agri", r"veterin", r"\bfood", r"\bsoil", r"microb", r"immun", r"neurosci",
    r"molecul", r"enzym", r"metabol", r"geograph", r"hydrolog", r"economics", r"political", r"philosoph", r"filozof", r"literatur",
    r"musicolog", r"prirodoved", r"lekarsk", r"farmac", r"zemedel", r"\bprav\w* fakult",
    r"electron", r"accelerat", r"\bbeam", r"extreme light", r"quantum", r"semiconduct", r"magnet", r"\bnmr\b", r"omics", r"patholog",
    r"formulation", r"packaging", r"microscop", r"x-ray", r"detector", r"wet lab",
)
ML_FIELD_TITLE = rx(
    r"machine learning", r"reinforcement", r"deep learning", r"neural network", r"\bai\b", r"artificial intelligence", r"data scien",
    r"statisti", r"optimi[sz]ation", r"robot", r"autonom", r"multi-?agent", r"graph", r"network science", r"complex networks",
    r"algorithm", r"informati", r"computer scien", r"\bml\b", r"bayes", r"control", r"decision", r"forecast", r"strojov\w* uceni",
    r"umel\w* inteligenc", r"cybernet", r"kybernet", r"signal processing", r"operations research", r"mathematical optimi",
)
ML_FIELD_TEXT = rx(
    r"machine learning", r"reinforcement learning", r"deep learning", r"neural network", r"artificial intelligence", r"data science",
    r"statistical (model|learning|method)", r"optimi[sz]ation", r"multi-?agent", r"graph neural", r"bayesian", r"time series",
    r"pytorch", r"tensorflow", r"scikit", r"probabilistic model", r"computer science", r"control theory", r"strojov\w* uceni",
)


def focus(row):
    """What the advert is about, for ranking and for the tags in the queue."""
    title = fold_title(row.get("title"))
    desc = fold((row.get("description") or "")[:8000])
    title, desc = title + " " + gloss(title), desc + " " + gloss(desc)
    rl_t = len(set(m.group(0) for m in RL_FOCUS.finditer(title)))
    rl_d = len(set(m.group(0) for m in RL_FOCUS.finditer(desc)))
    pred = len(set(m.group(0) for m in PREDICTIVE.finditer(title + " " + desc)))
    llm_t = bool(LLM.search(title))
    llm_d = len(set(m.group(0) for m in LLM.finditer(desc)))
    if (llm_t and not rl_t) or (llm_d >= 5 and not rl_t and rl_d < 2):
        llm = "heavy"
    elif llm_d >= 2 or llm_t:
        llm = "some"
    else:
        llm = "none"
    return {"rlTitle": rl_t, "rl": rl_t + rl_d, "predictive": pred, "phd": bool(PHD_SIGNAL.search(title + " " + desc)),
            "llm": llm, "openDoor": bool(OPEN_DOOR.search(desc))}


GIG_TITLE = rx(r"\bai train(er|ing)\b", r"task auditor", r"expert (network|pool|talent)", r"talent pool", r"stem expert",
               r"freelance ai", r"subject matter expert")


# Platforms that sell expert time to AI labs by the task. Not regular jobs, but possible side income,
# so they are tagged and grouped, never removed.
GIG_COMPANY = rx(r"^micro1", r"^mercor", r"xperteez", r"telus digital", r"invisible technologies", r"^outlier", r"alignerr",
                 r"dataannotation", r"^turing\b", r"lifelancer", r"^toloka", r"^appen\b", r"scale ai", r"^welocalize", r"^prolific")


def field_check(title, description, research, company=""):
    """
    For research posts only: is it research in a machine-learning-related field?
    Returns (ok, reason, note). note is set when it passes as "ML applied elsewhere".

    Only a post that NAMES another field -- in its title or in the institute's
    name ("Ústav jaderné fyziky", "Postdoc in Structural Biology") -- can be
    dropped, and only if its advert has little ML in it. A research post that
    names no field is kept: its advert may be in Czech, or simply short.
    """
    t = fold_title(title)
    sciency = research or re.search(r"scientist|researcher|\bresearch\b|vyzkum|vedeck", t)
    if not sciency or GIG_TITLE.search(t):
        return True, "", ""
    if ML_FIELD_TITLE.search(t):
        return True, "", ""
    off = OFF_FIELD.search(t) or OFF_FIELD.search(fold(company))
    if not off:
        return True, "", ""
    d = fold((description or "")[:6000])
    hits = len(set(m.group(0) for m in ML_FIELD_TEXT.finditer(d)))
    if hits >= 3:
        return True, "", "ML applied in another field (%s)" % off.group(0)
    if not research and not OFF_FIELD.search(t):
        return True, "", ""           # an industry post: only its own title can rule it out
    return False, "research in another field (%s)" % off.group(0), ""


def suggest(row, parts, total):
    """
    A dismissal the app would suggest, with the reason it would record, or
    None. Never acted on automatically: the queue offers "tick the suggested
    ones" and the user decides.
    """
    fc = row.get("focus") or {}
    if fc.get("rlTitle") or row.get("targetCompany"):
        return None
    if row.get("gig") and parts.get("taste", 0) <= -2:
        return {"reason": "ai-interview", "why": "expert-pool platform posting, like others you dismissed"}
    if fc.get("llm") == "heavy" and not fc.get("openDoor") and total < 60:
        return {"reason": "llm", "why": "LLM-centred, no sign it welcomes general ML researchers"}
    if row.get("fieldNote") and total < 45:
        return {"reason": "wrong-field", "why": row["fieldNote"]}
    if parts.get("taste", 0) <= -4 and total < 55:
        return {"reason": "low-interest", "why": "resembles postings you dismissed"}
    if row.get("tier") == "wide" and total < 38:
        return {"reason": "low-fit", "why": "wider-net role with little in the advert that matches"}
    if total < 30:
        return {"reason": "low-fit", "why": "very low match"}
    return None


# ----------------------------------------------------------- facts for a glance

_SALARY = [
    re.compile(r"((?:až|up to|from|od)?\s?\d{2,3}[  .,]?\d{3}\s?(?:[-–]\s?\d{2,3}[  .,]?\d{3}\s?)?(?:Kč|CZK|EUR|€|PLN|USD|GBP)(?:\s?/\s?(?:měsíc|mesic|month|rok|year|hod\w*|hour|h|mo))?)", re.I),
    re.compile(r"((?:[$€£]\s?\d{2,3}(?:[,. ]?\d{3})?k?\s?(?:[-–]|to)\s?[$€£]?\s?\d{2,3}(?:[,. ]?\d{3})?k?)(?:\s?(?:per|/|a)\s?(?:year|yr|month|hour|annum))?)", re.I),
    re.compile(r"((?:[$€£]\s?\d{2,3}(?:[,.]\d{3})+|[$€£]\s?\d{2,3}k)(?:\s?(?:per|/|a)\s?(?:year|yr|month|hour|annum))?)", re.I),
]
_YEARS = re.compile(r"(\d{1,2})\s?\+?\s?(?:[-–]\s?\d{1,2}\s?)?(?:years?|yrs?|let|roky|rok[uů]?)\b.{0,40}?(?:experience|praxe|zkusenost|praxi)", re.I)
_PHD_REQ = re.compile(r"ph\.? ?d\.?(?: degree)?[^.]{0,40}(required|must|essential|necessary|podminkou|nutn)|(?:requires?|must have|holding|hold) a? ?ph\.? ?d", re.I)
_PHD_PREF = re.compile(r"ph\.? ?d\.?[^.]{0,50}(preferred|plus|advantage|desirable|nice|welcome|vyhod)|(?:msc|master'?s?)[^.]{0,20}(?:or|/)\s?ph\.? ?d", re.I)
_CONTRACT = re.compile(r"\b(b2b|contractor|freelance|ičo|ico|dpp|dpč|part[- ]time|full[- ]time|plný úvazek|zkrácený úvazek|internship|fixed[- ]term|permanent|na dobu (ne)?určitou)\b", re.I)


def facts(row):
    """Small facts worth seeing without opening the advert. Missing ones are simply absent."""
    text = " ".join(str(row.get(k) or "") for k in ("raw", "salary")) + " " + (row.get("description") or "")[:9000]
    out = {}
    for pat in _SALARY:
        m = pat.search(text)
        if m:
            out["salary"] = " ".join(m.group(1).split())[:60]
            break
    m = _YEARS.search(fold(text))
    if m:
        out["years"] = m.group(1) + "+ years asked"
    if _PHD_REQ.search(text):
        out["phd"] = "PhD required"
    elif _PHD_PREF.search(text):
        out["phd"] = "PhD preferred or accepted"
    elif re.search(r"ph\.? ?d\b|doctora|doktor", text, re.I):
        out["phd"] = "PhD mentioned"
    kinds = sorted({m.group(1).lower() for m in _CONTRACT.finditer(text)})
    if kinds:
        out["contract"] = ", ".join(kinds[:3])
    m = re.search(r"(\d[\d,. ]{0,6})\+?\s?(applicants|candidates applied|uchazec)", text, re.I)
    if m:
        out["applicants"] = m.group(1).strip() + " applicants"
    return out


# ------------------------------------------------------------------- ranking
#
# rank() replaces the single keyword sum with a 0-100 triage score built from
# named parts, so the review screen can show WHY a posting sits where it does.
# It is still triage: it orders the queue, it does not judge fit.

CORE_ROLE = rx(
    r"data scien", r"machine learning", r"deep learning", r"reinforcement learning", r"strojov\w* uceni",
    r"applied (ai |ml )?scien", r"research (scientist|engineer|fellow)", r"\bresearcher\b", r"postdoc", r"postdokt",
    r"vyzkumn\w* pracovnik", r"vedeck\w* pracovnik", r"\bml (engineer|scientist|researcher)", r"\bmle\b",
    r"statistician", r"quantitative research", r"decision scien", r"\bnlp\b", r"recommend",
)
ENGINEER_ROLE = rx(r"\bai (engineer|developer|specialist)", r"\bml\b", r"\bllm\b", r"computer vision", r"algorithm", r"optimi[sz]ation",
                   r"simulation", r"computational", r"operations research", r"quant")
ANALYST_ROLE = rx(r"analy", r"business intelligence", r"\bbi\b", r"data specialist", r"datov\w* specialist")
STARTUP_BOARDS = {"startupjobs", "cocuma"}


def rank(row, profile, memory=None, taste=None):
    """
    Returns {"total": 0-100, "parts": {name: points}, "max": {name: max}, "why": [str]}.
    Parts with max 0 are penalties. `memory` is {folded company: {dismiss reason: count}}.
    """
    sc = (profile or {}).get("scoring", {})
    title = fold_title(row.get("title"))
    parts, why = {}, []
    fc = focus(row)
    row["focus"] = fc
    gig = bool(GIG_TITLE.search(title) or GIG_COMPANY.search(fold(row.get("company"))))
    row["gig"] = gig

    # role (26)
    if gig:
        parts["role"] = 9
        why.append("gig or expert-pool posting, not a regular position")
    elif row.get("tier") == "wide":
        parts["role"] = 7
        why.append("wider net: " + (row.get("tierNote") or "adjacent role"))
    elif CORE_ROLE.search(title):
        parts["role"] = 26 if not row.get("fieldNote") else 15
        why.append("core role title" if not row.get("fieldNote") else row["fieldNote"])
    elif ENGINEER_ROLE.search(title):
        parts["role"] = 19
        why.append("adjacent technical role")
    elif ANALYST_ROLE.search(title):
        parts["role"] = 11
        why.append("analyst-type role (lower priority)")
    else:
        parts["role"] = 8

    # focus (22): the configured primary and applied focus, and research signals
    f = 0
    if fc["rlTitle"]:
        f += 15
        why.append("primary focus in the title")
    elif fc["rl"] >= 2:
        f += 11
        why.append("primary focus named in the advert")
    elif fc["rl"] == 1:
        f += 5
    if fc["predictive"] >= 3:
        f += 6
        why.append("applied focus (forecasting, causal, experiments by default)")
    elif fc["predictive"]:
        f += 3
    if fc["phd"]:
        f += 4
        why.append("values a PhD or research record")
    parts["focus"] = min(22, f)

    # topics (12): overlap with the profile keywords
    kw, hits = score(row, sc.get("positive"), {})
    parts["topics"] = min(12, round(kw * 12 / 80))
    row["scoreHits"] = hits

    # level (8)
    senior = is_senior_group(row)
    if senior:
        parts["level"] = 0
        why.append("senior title (kept in the Senior group, ranked below mid-level roles)")
    elif str(row.get("seniorityNote") or "").startswith("board labels"):
        parts["level"] = 1
        why.append("the board labels it Senior -- check the advert")
    elif row.get("seniorityNote"):
        parts["level"] = 6
        why.append("mixed-level posting, open to mid")
    elif re.search(r"\bmedior\b|\bmid\b|mid-?level|\bii\b", title) or any(re.search(r"mid", str(b), re.I) for b in (row.get("badges") or [])):
        parts["level"] = 8
        why.append("mid-level stated")
    else:
        parts["level"] = 5

    # location (10)
    # An aggregator's own eligibility claim counts for less: Himalayas' country
    # lists were often wider than the employers' real scope, and those claims
    # outranked Jobs.cz postings in Prague.
    ln = row.get("locationNote") or ""
    agg = row.get("sourceKind") == "aggregator"
    if ln.startswith("Prague"):
        parts["location"] = 10
    elif "in scope" in ln:
        parts["location"] = 6 if agg else 9
        if agg:
            why.append("remote, Europe in scope by the board's own data -- confirm with the employer")
    elif "research track" in ln:
        parts["location"] = 7
    elif ln.startswith("elsewhere ("):
        parts["location"] = 0
        why.append("abroad -- would mean relocating")
    elif "confirm" in ln:
        parts["location"] = 4 if agg else 5
        why.append("remote, but Czechia eligibility unconfirmed")
    elif "board is Czech" in ln:
        parts["location"] = 5
        why.append("on a Czech board, town not parsed")
    else:
        parts["location"] = 3
        why.append("location not established")

    # language (8)
    lg = row.get("languageNote") or ""
    czech_ad = is_czech_advert(row)
    if lg.startswith("English stated"):
        parts["language"] = 8
        why.append("English stated as working language")
    elif lg.startswith(("posting in English", "board marks the advert as English")):
        parts["language"] = 6
    elif czech_ad:
        parts["language"] = 1
        why.append("Czech advert kept for its English or international signals -- check the working language")
    elif "Czech" in lg:
        parts["language"] = 2
        why.append("advert in Czech -- check the working language")
    else:
        parts["language"] = 3

    # employer (6)
    if row.get("targetCompany"):
        parts["employer"] = 6
        why.append("one of your target companies")
    elif row.get("channel") in STARTUP_BOARDS:
        parts["employer"] = 5
        why.append("startup board")
    elif row.get("research"):
        parts["employer"] = 4
        why.append("research post")
    else:
        parts["employer"] = 3

    # freshness (8)
    age = None
    for k in ("datePosted", "dateUpdated"):
        m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(row.get(k) or ""))
        if m:
            from datetime import date
            try:
                age = (date.today() - date(int(m.group(1)), int(m.group(2)), int(m.group(3)))).days
                break
            except ValueError:
                pass
    row["ageDays"] = age
    parts["freshness"] = 4 if age is None else (8 if age <= 7 else 6 if age <= 21 else 3 if age <= 45 else 0)
    if age is not None and age > 45:
        why.append("posted %d days ago" % age)

    # --- penalties (shown as their own bars)
    if not SETTINGS["llmPenalty"]:
        parts["llm"] = 0
    elif fc["llm"] == "heavy":
        parts["llm"] = -7 if fc["openDoor"] else -14
        why.append("LLM-focused role" + (", but open to general ML researchers" if fc["openDoor"] else " -- outside the configured focus"))
    elif fc["llm"] == "some" and not fc["rl"]:
        parts["llm"] = -4
        why.append("some LLM work involved")
    else:
        parts["llm"] = 0

    # the two lower-ranked groups: plain Senior titles, and Czech adverts kept for their signals
    parts["senior"] = -5 if senior else 0
    parts["czech"] = -5 if czech_ad else 0

    gap_kw, gap_hits = 0, []
    blob = fold(" ".join(str(row.get(k) or "") for k in ("title", "raw")) + " " + (row.get("description") or "")[:6000])
    for k, w in (sc.get("negative") or {}).items():
        if _kw(k).search(blob):
            gap_kw += w
            gap_hits.append(k)
    parts["gaps"] = max(-8, round(gap_kw / 2))
    if gap_hits:
        why.append("mentions: " + ", ".join(gap_hits[:5]))
    row["gapHits"] = gap_hits

    mem = (memory or {}).get(fold(row.get("company"))) or {}
    soft = sum(mem.get(k, 0) for k in ("low-interest", "wrong-field", "llm", "low-fit", "ai-interview", "gig"))
    parts["history"] = -min(12, 6 * soft)
    if soft:
        why.append("you dismissed %d earlier posting%s from this employer" % (soft, "" if soft == 1 else "s"))

    # what the user's own decisions say about postings like this one (taste.py)
    parts["taste"] = 0
    if taste:
        import taste as _taste
        pts, words = _taste.points(taste, row)
        if pts < 0 and (fc["rlTitle"] or fc["rl"] >= 2):
            pts = 0                                  # the stated focus outranks what past dismissals suggest
        parts["taste"] = pts
        row["tasteWords"] = words
        if pts >= 2:
            why.append("like postings you promoted (%s)" % ", ".join(words["up"][:3]))
        elif pts <= -2:
            why.append("like postings you dismissed (%s)" % ", ".join(words["down"][:3]))

    mx = {"role": 26, "focus": 22, "topics": 12, "level": 8, "location": 10, "language": 8, "employer": 6, "freshness": 8,
          "llm": 0, "gaps": 0, "history": 0, "taste": 0, "senior": 0, "czech": 0}
    total = max(0, min(100, sum(parts.values())))
    row["facts"] = facts(row)
    row["suggest"] = suggest(row, parts, total)
    return {"total": total, "parts": parts, "max": mx, "why": why}


def configure(profile):
    """
    Apply the personal settings in data/profile.json. Called once by sweep.py,
    replay.py and serve.py after the profile is read; every key is optional.

      "languages": {"english": 6, "czech": 1, "german": 4}   levels 1-6
      "focus":     {"primary": [regex, ...], "applied": [regex, ...], "llmPenalty": true}
      "seniority": {"keepSenior": true}
    """
    global OTHER_LANGUAGE, RL_FOCUS, PREDICTIVE
    profile = profile or {}
    langs = {fold(k): int(v) for k, v in (profile.get("languages") or {}).items() if str(v).isdigit()}
    if langs:
        SETTINGS["spoken"] = {k for k, v in langs.items() if v >= 4 and k in LANGUAGES} | {"english"}
        SETTINGS["czechLevel"] = langs.get("czech", langs.get("cestina", 0))
    OTHER_LANGUAGE = _other_language_rx(SETTINGS["spoken"])
    fc = profile.get("focus") or {}
    if fc.get("primary"):
        RL_FOCUS = rx(*fc["primary"])
    if fc.get("applied"):
        PREDICTIVE = rx(*fc["applied"])
    if "llmPenalty" in fc:
        SETTINGS["llmPenalty"] = bool(fc["llmPenalty"])
    sen = profile.get("seniority") or {}
    if "keepSenior" in sen:
        SETTINGS["keepSenior"] = bool(sen["keepSenior"])
    return SETTINGS
