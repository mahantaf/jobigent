"""
Salesforce's career site, www.salesforce.com/company/careers/jobs: the user's search read from the job list its page reads,
a Workday report Salesforce publishes as a static file, `GET https://a.sfdcstatic.com/digital/xsf/careers/prod/
jobs_2.json`, with the user's filters applied by the reader as the page applies them. Implements docs/architecture.md §2.3
(Search boards, The Salesforce reader), with the search links of §2.2 and the link shapes of §5 (issue 416).

A search link is the jobs page the user filtered, `https://www.salesforce.com/company/careers/jobs/?{filters}`, kept as the user
gave it (company.searches, §1). Recorded on Nov 23 from the user's link, the page's script (`careers.js`) asks no search of
any server: it reads `jobs_1.json`, every job without its description, then `jobs_2.json`, every job with it, and falls
back to `jobs_1_backup.json` and `jobs_2_backup.json` when they fail; it filters and pages them in the browser. The
reader reads `jobs_2.json`, which holds every job of `jobs_1.json` and its description too, else its backup, once a
read, and applies the link's `country`, `region`, `location`, `team`, `contractTypes`, `employeeTypes` and `search` as
the page's script does (`salesforce.matches`, `salesforce.searched`). The jobs are Salesforce's Workday requisitions,
but the page never asks Workday's search, so no filter is mapped onto it. A job's page is
`https://www.salesforce.com/company/careers/jobs/{id}/{slug}/`, which the page finds by the id alone. The JSON never
leaves this module; the pace is ats/sites.py's.
"""

import datetime
import math
import re
import sys
import time
from urllib.parse import parse_qsl, urlsplit

import httpx

from jobagent import ats
from jobagent.ats import sites

NAME = "salesforce"
HOST = "www.salesforce.com"                          # the site's host, its ats_slug (§2.3)
HOSTS = {"www.salesforce.com", "salesforce.com"}     # the hosts its links come on (§2.2, §5)
FILES = "https://a.sfdcstatic.com/digital/xsf/careers/prod"
LISTS = (f"{FILES}/jobs_2.json", f"{FILES}/jobs_2_backup.json")   # every job with its description, then its backup
JOBS = f"https://{HOST}/company/careers/jobs/"       # the prefix of every job's page (§2.3, §5)
SLUG = "job-details"                                 # the page's own slug for a title it can't make one of (§2.3)
GAP = sites.GAP
RETRY_AFTER = sites.RETRY_AFTER
MAX_WAIT = sites.MAX_WAIT
MAX_PAGES = sites.MAX_PAGES
DESCRIPTIONS = sites.DESCRIPTIONS
LOCALE = r"(?:/[a-z]{2}(?:-[a-z]{2})?)?"             # a locale before the path, `/uk` (§2.2)
SEARCH_PATH = re.compile(LOCALE + r"/company/careers/jobs/?", re.I)
JOB_PATH = re.compile(LOCALE + r"/company/careers/jobs/(JR\d+)(?:/[^/]*)?/?", re.I)
JOB_ID = re.compile(r"JR\d+", re.I)
FILTERS = {"country": "country", "region": "region", "location": "location", "team": "team",
           "contractTypes": "contractTypes", "type": "contractTypes", "employeeTypes": "employeeTypes",
           "jobtype": "employeeTypes"}               # each filter the page applies, under the name it reads it as
TEXT = "search"                                      # the link's search words (§2.3)
US_NAMES = {"us", "usa", "united states", "united states of america"}
US_STATES = {"alabama", "alaska", "arizona", "arkansas", "california", "colorado", "connecticut", "delaware",
             "district of columbia", "florida", "georgia", "hawaii", "idaho", "illinois", "indiana", "iowa", "kansas",
             "kentucky", "louisiana", "maine", "maryland", "massachusetts", "michigan", "minnesota", "mississippi",
             "missouri", "montana", "nebraska", "nevada", "new hampshire", "new jersey", "new mexico", "new york",
             "north carolina", "north dakota", "ohio", "oklahoma", "oregon", "pennsylvania", "rhode island",
             "south carolina", "south dakota", "tennessee", "texas", "utah", "vermont", "virginia", "washington",
             "west virginia", "wisconsin", "wyoming"}  # a location named "{state} - {city}" is in the US (the page's)
clock = time.monotonic                               # tests replace both
sleep = time.sleep

Stopped = sites.Stopped


def reset() -> None:
    """Forget the pace (tests)."""
    sites.reset()


# ------------------------------------------------------------- links (§2.2, §5)

def _parts(url: str):
    try:
        parts = urlsplit(url.strip())
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or host not in HOSTS:
        return None
    return parts


def recognized(url: str) -> bool:
    """A search link (§2.2): `/company/careers/jobs/` on www.salesforce.com, under a locale or not, with any query."""
    parts = _parts(url)
    return parts is not None and SEARCH_PATH.fullmatch(parts.path) is not None


def job_ref(url: str) -> tuple[str, str] | None:
    """(site, job id) for a job's page (§5): `/company/careers/jobs/{id}/{slug}/`, any slug or none, the id
    uppercased (`JR317362`); None for anything else."""
    parts = _parts(url)
    if parts is None or (found := JOB_PATH.fullmatch(parts.path)) is None:
        return None
    return HOST, found[1].upper()


def host_of(link: str) -> str:
    return HOST


def home(host: str) -> str:
    return JOBS


def posting_url(host: str, job_id) -> str:
    """A job's canonical URL (§2.3, §5): `https://www.salesforce.com/company/careers/jobs/{id}/job-details/`, built
    from its id, under the slug the page gives a title it can't make one of, since the page finds a job by its id
    whatever the slug; with no id, the prefix every job's page has, which the poll reads as the site's."""
    return f"{JOBS}{job_id}/{SLUG}/" if str(job_id) else JOBS


def _words(value: str) -> str:
    """A search value as the page reads it: `%2B` a plus, every run of spaces one."""
    return " ".join(re.sub(r"%2b", "+", value, flags=re.I).split())


def filters(link: str) -> tuple[str, dict[str, list[str]]]:
    """The user's link as the page applies it (§2.3): (its search words, and each filter the page applies, under the name it
    reads it as, its values lowercased and trimmed, each once, in order). Every other parameter (`page`, `bc`) is
    none of them."""
    try:
        query = parse_qsl(urlsplit(link.strip()).query, keep_blank_values=True)
    except ValueError:
        query = []
    text, asked = "", {}
    for key, value in query:
        if key == TEXT:
            text = text or _words(value)
        elif key in FILTERS and (value := value.strip().lower()) and value not in asked.setdefault(FILTERS[key], []):
            asked[FILTERS[key]].append(value)
    return text, {k: v for k, v in asked.items() if v}


def search_key(link: str) -> tuple:
    """What makes two links one search (§2.2): the site, the search words and the filters, in any order, lowercased."""
    text, asked = filters(link)
    return HOST, text.lower(), tuple(sorted((k, tuple(sorted(v))) for k, v in asked.items()))


# ------------------------------------------------------------- the list (§2.3)

class Site:
    """The site as one read finds it (§2.3): its host, and the job list once read, so a second search of the same
    read doesn't fetch it again."""

    def __init__(self, host: str = HOST):
        self.host = host
        self.entries: list | None = None


def site(client: httpx.Client, link: str) -> Site:
    return Site()


def fetch(client: httpx.Client, url: str, params: list | None = None, **sent) -> tuple[int, bytes]:
    """One request at this platform's pace (sites.fetch, §2.3)."""
    return sites.fetch(client, url, params, platform=sys.modules[__name__], **sent)


def _list(client: httpx.Client, url: str) -> list:
    data = sites.as_json(*fetch(client, url), "search")
    try:
        return ats.required(ats.required(data, dict, "reply")["Report_Entry"], list, "Report_Entry")
    except ats.PARSE_ERRORS as e:
        raise ats.BoardError(f"search: unexpected response: {type(e).__name__}: {e}", answered=True) from e


def entries(client: httpx.Client, where: Site) -> list:
    """Every job the site lists, from `jobs_2.json`, else its backup, as the page falls back (§2.3); read once a read.
    When both fail, the first's error fails the search; Stopped on a second 429 stops it."""
    if where.entries is None:
        first = None
        for url in LISTS:
            try:
                where.entries = _list(client, url)
                break
            except sites.Stopped:
                raise
            except ats.BoardError as e:
                first = first or e
        else:
            raise first
    return where.entries


def _text(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _strings(value) -> list[str]:
    return [v for v in value if isinstance(v, str) and v.strip()] if isinstance(value, list) else []


def job_id(entry: dict) -> str:
    """A job's id, its `Job_Requisition_Ref_ID` (`JR317362`) (§2.3)."""
    found = _text(ats.required(ats.required(entry, dict, "job").get("Job_Requisition_Ref_ID"), str, "id"))
    if not JOB_ID.fullmatch(found):
        raise ValueError(f"id {found!r}")
    return found.upper()


def places(entry: dict) -> list[str]:
    """Every location it lists, as the page lists them: its `Job_Requisition_Primary_Location`, then each of its
    `Job_Requisition_Additional_Locations`, split at `;`, each once in any case."""
    found, seen = [], set()
    extra = _text(entry.get("Job_Requisition_Additional_Locations"))
    for place in [_text(entry.get("Job_Requisition_Primary_Location"))] + [p.strip() for p in extra.split(";")]:
        if place and place.lower() not in seen:
            seen.add(place.lower())
            found.append(place)
    return found


def _named(asked: list[str], structured: list[str]) -> bool | None:
    """The page's test against a job's own list (Countries, Regions, Locations): None when it has none."""
    return any(s.lower() in asked for s in structured) if structured else None


def matches(entry: dict, asked: dict[str, list[str]]) -> bool:
    """Whether a job passes every filter, any of each one's values, as the page's script tests it (§2.3): a country,
    region or location one of the job's own `Countries`, `Regions` or `Locations`, else a part of one of its locations
    (a country a US name and the location a US state's, `California - San Francisco`); a team a part of its
    `Job_Family_Group`; a contract type its `Time_Type`; an employee type its `Employee_Type`."""
    located = [p.lower() for p in places(entry)]
    for key, values in asked.items():
        if key == "country":
            found = _named(values, _strings(entry.get("Countries")))
            ok = found if found is not None else any(
                v in p or (v in US_NAMES and p.split(" - ")[0].strip() in US_STATES) for p in located for v in values)
        elif key in ("region", "location"):
            found = _named(values, _strings(entry.get("Regions" if key == "region" else "Locations")))
            ok = found if found is not None else any(v in p for p in located for v in values)
        elif key == "team":
            ok = any(v in _text(entry.get("Job_Family_Group")).lower() for v in values)
        elif key == "contractTypes":
            ok = _text(entry.get("Time_Type")).lower() in values
        else:
            ok = _text(entry.get("Employee_Type")).lower() in values
        if not ok:
            return False
    return True


def _fields(entry: dict) -> dict:
    return {"id": _text(entry.get("Job_Requisition_Ref_ID")).lower(),
            "title": _text(entry.get("Job_Posting_Title")).lower(), "team": _text(entry.get("Job_Family_Group")).lower(), "places": [p.lower() for p in places(entry)],
            "description": _text(entry.get("Job_Description")).lower()}


def searched(found: list[dict], text: str, teams: set[str]) -> list[dict]:
    """The jobs the user's search words keep, as the page's script keeps them (§2.3). With none, every job. Each word is looked
    for in a job's title and team (its primary fields) and in its id, description and locations too. When the words
    are a team's name, the jobs with every word in a primary field, then the best of those with every word anywhere
    (a quarter of the first, at least 3 and at most 20); else the jobs with every word anywhere, failing those the
    jobs with a word in a primary field, failing those the jobs with a word anywhere. Ordered by the page's score."""
    words = text.lower().split()
    if not words:
        return found
    phrase, team = " ".join(words), " ".join(words) in teams
    best, near, some, any_ = [], [], [], []
    for entry in found:
        f = _fields(entry)
        title_hits = sum(w in f["title"] for w in words)
        team_hits = sum(w in f["team"] for w in words)
        primary = [w in f["title"] or w in f["team"] for w in words]
        anywhere = [p or w in f["id"] or w in f["description"] or any(w in x for x in f["places"])
                    for w, p in zip(words, primary)]
        score = (120 * (phrase in f["title"]) + 100 * (phrase in f["team"]) + 200 * (team and phrase in f["team"])
                 + 25 * (phrase in f["description"]) + 12 * title_hits + 10 * team_hits)
        if all(primary) if team else all(anywhere):
            best.append((score, entry))
        else:
            if team and all(anywhere):
                near.append((score, entry))
            if any(anywhere) and any(primary):
                some.append((score, entry))
            if any(anywhere):
                any_.append((score, entry))

    def ranked(scored):
        return [e for _, e in sorted(scored, key=lambda x: -x[0])]

    if team and best:
        return ranked(best) + ranked(near)[:min(20, max(math.ceil(0.25 * len(best)), 3))]
    return ranked(best or some or any_)


def _posted(entry: dict) -> float:
    """When it was posted, its `External_Job_Posting_Start_Date` (a day); 0 unread."""
    try:
        day = datetime.date.fromisoformat(_text(entry.get("External_Job_Posting_Start_Date")))
    except ValueError:
        return 0
    return datetime.datetime(day.year, day.month, day.day, tzinfo=datetime.timezone.utc).timestamp()


def _one(entry: dict) -> dict:
    """A job in the canonical shape (§2.3): `location` every location it lists joined with `; `; its description from
    the list, which carries it; `remote` None, since no field says it (a `Remote` location is a place's name)."""
    found = job_id(entry)
    title = _text(ats.required(entry.get("Job_Posting_Title"), str, "title"))
    if not title:
        raise ValueError("title: empty")
    described = ats.html_or_none(entry.get("Job_Description"))
    return {"title": title, "location": "; ".join(places(entry)) or None, "url": posting_url(HOST, found),
            "jd": ats.html_to_text(described) if described else None, "remote": None, "jd_html": described,
            "posted": _posted(entry)}


def search(client: httpx.Client, link: str, where: Site | None = None) -> dict:
    """Every job the user's search shows, from the one list (§2.3): {postings, errors, complete, pages}; the one page is the
    last. A job that won't parse is listed in errors, still on the site, when the user's filters would keep it; a job listed
    twice is one posting. The list failing raises BoardError, Stopped on a second 429."""
    where = where or site(client, link)
    found = [e for e in entries(client, where) if isinstance(e, dict)]
    text, asked = filters(link)
    teams = {_text(e.get("Job_Family_Group")).lower() for e in found} - {""}
    kept = searched([e for e in found if places(e) and matches(e, asked)], text, teams)
    jobs, errors = {}, []
    for entry in kept:
        try:
            p = _one(entry)
        except ats.PARSE_ERRORS as e:
            try:
                url = posting_url(HOST, job_id(entry))
            except ats.PARSE_ERRORS:
                url = None
            if url not in jobs:
                errors.append({"url": url, "error": f"{type(e).__name__}: {e}"})
            continue
        jobs.setdefault(p["url"], p)
    return {"postings": list(jobs.values()), "errors": errors, "complete": True, "pages": 1}


def describe(client: httpx.Client, where: Site, job_id: str) -> tuple[str, str]:
    """A listed job's description (§2.3): the list carries every job's, so a job whose entry has none has none to read;
    BoardError, and the job waits for a list that carries it."""
    raise ats.BoardError("job details: the list carries no description for it", answered=True)


def job(client: httpx.Client, where: Site, wanted: str) -> dict:
    """One job read alone, a link added (§5): the job as the list names it, so the reader's posting and the link's are
    one. A job the list doesn't name raises BoardError with status 404; one it names that won't parse, or with no
    description, raises BoardError."""
    wanted = str(wanted).upper()
    for entry in entries(client, where):
        try:
            found = job_id(entry)
        except ats.PARSE_ERRORS:
            continue
        if found == wanted:
            try:
                posting = _one(entry)
                if posting["jd"] is None:
                    raise ValueError("description: empty")
            except ats.PARSE_ERRORS as e:
                raise ats.BoardError(f"search: unexpected response: {type(e).__name__}: {e}", answered=True) from e
            posting.pop("posted")
            return posting
    raise ats.BoardError(f"search: no job {wanted}", answered=True, status=404)
