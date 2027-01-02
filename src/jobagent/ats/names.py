"""
A company's name for a search platform's site, never its URL. Implements docs/architecture.md §2.3 (A company named
from a link) and §5 (How ingest_url ingests), issue 1002.

A search platform's slug is a host, or a host and a path (`thomsonreuters.wd5.myworkdayjobs.com/external_career_site`),
so a company made from one of its links was once named by that slug. Its name now comes, in order, from the site's own
company where the site is one company's (`OWN`: amazon.jobs is Amazon's), else from the site's own page (`page_name`:
its `og:site_name`, else a title such as "Careers at Thomson Reuters"), else from the one stored company a Workday
site's first label spells (`label_key`, issue 1707), else from the user's answer. A name read here is never a host or a URL
(`is_url_name`). Workday's job details carry `hiringOrganization`, a legal entity with its code
("8413 LSI Corporation" on Broadcom's site), so no ATS company field is read.
"""

import html
import re
from urllib.parse import urlsplit

from jobagent import ats
from jobagent.ats import sites, workday

# The sites that are one company's, by their slug (§2.3): a link on one names that company, with nothing fetched.
OWN = {"amazon.jobs": "Amazon", "www.google.com": "Google", "jobs.apple.com": "Apple", "www.metacareers.com": "Meta",
       "www.ibm.com": "IBM", "www.shopify.com": "Shopify", "www.salesforce.com": "Salesforce",
       "careers.snap.com": "Snap", "careers.sap.com": "SAP"}

# A host a career site is on, whatever its company: its first label, or the platform's own domain (§2.3).
SITE_LABELS = ("www", "careers", "career", "jobs", "job", "boards", "apply")
PLATFORM_DOMAINS = (".myworkdayjobs.com", ".eightfold.ai", ".oraclecloud.com", ".successfactors.com", ".phenompeople.com")
HOST = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)+\.?", re.I)

# What a page's title says around the company's name; the first that matches is read (§2.3).
TITLED = (re.compile(r"(?:careers|jobs|working|life|work) at (.+)", re.I),
          re.compile(r"join (?:us at |the team at )?(.+)", re.I),
          re.compile(r"(.+?)(?:'s)? (?:careers|jobs|job search|career site|careers site)(?: in .+)?", re.I))
SEPARATORS = re.compile(r"\s+[|\-–·:]\s+")
GENERIC = {"search", "find", "explore", "browse", "our", "open", "current", "external", "internal", "all", "job",
           "jobs", "career", "careers", "home", "welcome", "workday", "eightfold", "phenom", "oracle recruiting",
           "candidate experience", "us", "the team", "our team", "our company", "us today", "page", "site", "search results", "job search", "opportunities",
           "talent community", "talent network", "our talent community", "our talent network", "engineering", "student",
           "university", "remote"}   # issue 1127
MAX_WORDS = 6
META = re.compile(r"<meta\b[^>]*>", re.I)
ATTR = re.compile(r"""([\w:-]+)\s*=\s*("[^"]*"|'[^']*')""")
TITLE = re.compile(r"<title\b[^>]*>(.*?)</title>", re.I | re.S)


def is_url_name(name: str | None, kind: str | None = None, slug: str | None = None) -> bool:
    """A company name that is a URL or a host, never a company's (§2.3): one with a scheme or a `/`, one equal to its
    own search platform's slug, or a host on a career site's label or a platform's domain. A company whose name only
    looks like a host, `within.ai` or `Apollo.io`, is its own name and is not one."""
    text = (name or "").strip()
    if not text:
        return False
    if re.match(r"[a-z][a-z0-9+.-]*://", text, re.I) or "/" in text:
        return True
    if kind in ats.PLATFORMS and slug and text.lower() == slug.strip().lower():
        return True
    if not HOST.fullmatch(text):
        return False
    host = text.lower().rstrip(".")
    return host.split(".")[0] in SITE_LABELS or host.endswith(PLATFORM_DOMAINS)


def _tidy(text: str) -> str:
    return " ".join(html.unescape(text).split())


def _usable(name: str) -> str | None:
    """A name as read, or None for one that names no company: empty, generic, too long or a host."""
    name = name.strip(" \t\"'.,;:!")
    if not name or name.lower() in GENERIC or len(name.split()) > MAX_WORDS or len(name) > 80:
        return None
    if not re.search(r"[^\W\d_]", name) or is_url_name(name):
        return None
    return name


def titled(text: str) -> str | None:
    """The company a page's title names, "Careers at X", "Join X", "X Careers", in its first part before a `|` or a
    dash, or None (§2.3)."""
    first = SEPARATORS.split(_tidy(text), maxsplit=1)[0]
    for pattern in TITLED:
        if (found := pattern.fullmatch(first)) and (name := _usable(found[1])):
            return name
    return None


def _metas(page: str) -> dict[str, str]:
    """Each `<meta>`'s content by its `property` or `name`, lowercased, the first of each kept."""
    out: dict[str, str] = {}
    for tag in META.findall(page):
        attrs = {k.lower(): v[1:-1] for k, v in ATTR.findall(tag)}
        content = _tidy(attrs.get("content", ""))
        for key in (attrs.get("property"), attrs.get("name")):
            if key and content:
                out.setdefault(key.lower(), content)
    return out


def page_name(page: str) -> str | None:
    """The company a career site's page names (§2.3): its `og:site_name`, read as a title first ("Adobe Careers" names
    Adobe, `titled`) and else as written (issue 1127), else the name its `og:title`, then its `<title>`, reads as
    (`titled`); None when none does."""
    metas = _metas(page)
    if (site := metas.get("og:site_name")) and (name := titled(site) or _usable(site)):
        return name
    titles = [metas.get("og:title"), metas.get("title"), *(m for m in TITLE.findall(page))]
    for text in titles:
        if text and (name := titled(text)):
            return name
    return None


def _fetch(client, kind: str, url: str) -> tuple[int, bytes]:
    """The site's page at the platform's pace, over its own transport where it keeps one (Workday's, §2.3)."""
    platform = ats.PLATFORMS[kind]
    if hasattr(platform, "transport"):
        with ats.client(platform.transport()) as own:
            return sites.fetch(own, url, platform=platform, limit=ats.PAGE_LIMIT)
    return sites.fetch(client, url, platform=platform, limit=ats.PAGE_LIMIT)


def site_name(client, kind: str, slug: str) -> tuple[str, str] | None:
    """(name, where it came from) for a search platform's site (§2.3): `own` for a site that is one company's, `page`
    for its own page's name; None when neither names one, or the site answered with an error. A fetch that got no
    answer (a network failure, a timeout) raises its BoardError, so the link's job retries instead of parking
    (issue 1127)."""
    if (own := OWN.get((slug or "").lower())) is not None:
        return own, "own"
    if kind not in ats.PLATFORMS:
        return None
    url = ats.PLATFORMS[kind].home(slug)
    if not (urlsplit(url).hostname or ""):
        return None
    try:
        status, body = _fetch(client, kind, url)
    except ats.BoardError as e:
        if not e.answered:                           # nothing answered: the link retries (issue 1127)
            raise
        return None
    if status != 200 or not body:
        return None
    name = page_name(body.decode("utf-8", errors="replace"))
    return (name, "page") if name else None


def spelled(name: str) -> str:
    """A name's letters as `label_key` compares them: any case, its spaces, hyphens and dots aside (§2.3)."""
    return re.sub(r"[\s.-]+", "", name).casefold()


def label_key(kind: str, slug: str) -> str | None:
    """A Workday site's own first label, `salesforce` in `salesforce.wd12.myworkdayjobs.com/..`, as `spelled` writes it,
    or None on any other platform (§2.3, issue 1707). It only finds a company already stored; it never names one."""
    if kind != workday.NAME:
        return None
    return spelled(slug.split("/")[0].split(".")[0]) or None
