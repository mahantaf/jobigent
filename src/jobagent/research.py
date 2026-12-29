"""Company research (issue 710, the answer writer's sixth build): what a company does, read from its own website. The
`research_company` job reads up to six pages of the site with no model call, in the fetch lane, and keeps each page;
one notes call, `company_notes.md`, then turns their text into short notes, each with an exact quote Python finds in
the fetched text and a `says` line Jev reads as supported by it (`jev_supported.md`). Implements docs/architecture.md
§2.6 (The form questions: company research), §2.1 (the `research_company` kind, in the fetch lane) and §3
(`company_notes.md`; Decisions: `jev_supported.md`, a prompt of choices).

The design is Fable's (Nov 27, section 4; Nov 28, section 10, YC's own company block), approved by Robin, Nov 27, 11:10
PM, and his answers of Nov 28: the order a site is found in, robots.txt first, the home page and at most five pages its
links name by a fixed list of path words, 500 KB a page, the text the parser keeps, the five states, the quote check,
the 12 notes, `policy.research_days` and `policy.supported_threshold`.

The fetch lane makes no model call (§2.1, Lanes), so the job only fetches and stores: the notes are made where a model
may be called, `cli company-notes` today, the estimate first, and the writer (issue 711) when it drafts. Research never
blocks a draft: no site, a failed fetch or thin text leaves a state to show, and the draft is written from the posting.
"""

import datetime as dt
import hashlib
import re
import sys
import time
from html.parser import HTMLParser
from urllib import robotparser
from urllib.parse import urljoin, urlsplit

import httpx
from pydantic import BaseModel

from jobagent import ats, db, jobs, llm
from jobagent.ats import sites
from jobagent.verify import ledger

NOTES_PROMPT = "company_notes"
SUPPORTED_PROMPT = "jev_supported"
STATES = ("none", "blocked", "failed", "thin", "ok")  # company.research's state (§2.6, the table of failures)
PAGE_BYTES = 500_000                                 # a page's body read at most; the rest is never read (§2.6)
MORE_PAGES = 5                                       # pages past the home page, at most
LINK_WORDS = ("about", "company", "product", "products", "platform", "solutions", "customers", "careers", "jobs",
              "team", "culture", "values")         # a link to the same site qualifies by its path's first word (§2.6)
THIN_WORDS = 150                                     # under this across every page the site is thin, drawn by scripts
NOTES_WORDS = 6000                                   # the pages' words the notes call reads, in all
NOTES_MOST = 12                                      # notes kept at most
QUOTE_WORDS = (6, 40)                                # a quote's words, from and to
KINDS = ("product", "customer", "company", "working_there")   # a note's kinds; the writer reads working_there apart
GAP = 1.0                                            # seconds between two requests to one host, at least (sites.pace)
clock = time.monotonic                               # tests replace both
sleep = time.sleep
# A host that is a job board's, never the company's own site, by its registered name (§2.6, where the site comes from).
BOARD_HOSTS = ("greenhouse.io", "lever.co", "ashbyhq.com", "ycombinator.com", "workatastartup.com", "myworkdayjobs.com",
               "myworkdaysite.com", "oraclecloud.com", "eightfold.ai", "successfactors.com", "taleo.net", "icims.com",
               "jobvite.com", "smartrecruiters.com", "workable.com", "bamboohr.com", "breezy.hr", "recruitee.com",
               "teamtailor.com", "rippling.com", "rippling-ats.com", "gem.com", "dover.com", "dover.io", "pinpointhq.com",
               "jazzhr.com", "applytojob.com", "paylocity.com", "ultipro.com", "adp.com", "linkedin.com", "indeed.com",
               "glassdoor.com", "wellfound.com", "angel.co", "builtin.com", "ziprecruiter.com", "notion.site",
               "notion.so")
CAREERS_LABELS = ("careers", "career", "jobs", "job", "apply", "boards", "work", "talent")   # a host's first label dropped
CHALLENGE = re.compile(r"cf-chl|/cdn-cgi/challenge-platform|<title>\s*Just a moment|Attention Required! \| Cloudflare"
                       r"|_Incapsula_Resource|px-captcha|captcha-delivery\.com", re.I)
URL_IN_TEXT = re.compile(r"https?://[^\s<>\"')\]]+", re.I)
SUPPORTED = "supported"


# ------------------------------------------------------------------------- where the site comes from (§2.6, no guess)

def _registered(host: str) -> str:
    return host.lower().removeprefix("www.")


def board_host(host: str) -> bool:
    """A job board's host: one of BOARD_HOSTS or a host under one."""
    host = _registered(host)
    return any(host == b or host.endswith("." + b) for b in BOARD_HOSTS)


def home_of(url: str) -> str | None:
    """The home page of a link's site, `https://<host>/`, a first label naming careers or jobs dropped
    (`careers.acme.com` is `acme.com`); None for a link with no host."""
    try:
        parts = urlsplit(url.strip())
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    if parts.scheme not in ("http", "https") or "." not in host:
        return None
    labels = host.split(".")
    if len(labels) > 2 and labels[0] in CAREERS_LABELS:
        host = ".".join(labels[1:])
    return f"https://{host}/"


def _name_key(name: str | None) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def site_for(conn, company: dict, postings: list[dict]) -> tuple[str, str] | None:
    """(the home page to read, where it came from), in the design's order and never guessed from the company's name:
    `company.domain` (`domain`); a posting's own link whose host is no job board's (`posting_link`); a link in a
    posting's text whose host holds the company's name (`posting_text`); else None, no site known."""
    if (company.get("domain") or "").strip():
        domain = company["domain"].strip()
        home = home_of(domain if "://" in domain else f"https://{domain}")
        if home:
            return home, "domain"
    for p in postings:
        host = (urlsplit(p.get("url") or "").hostname or "")
        if host and not board_host(host) and (home := home_of(p["url"])):
            return home, "posting_link"
    key = _name_key(company.get("name"))
    if len(key) >= 3:
        for p in postings:
            for m in URL_IN_TEXT.finditer(p.get("jd_text") or ""):
                host = (urlsplit(m[0].rstrip(".,;:")).hostname or "").lower()
                if host and not board_host(host) and key in _name_key(host.removeprefix("www.").rsplit(".", 1)[0]):
                    if home := home_of(m[0]):
                        return home, "posting_text"
    return None


def postings_of(conn, company_id: int, posting_id: int | None = None) -> list[dict]:
    """The postings a site is looked for in: the one named first, then the company's others, newest first."""
    rows = conn.execute("SELECT id, url, jd_text FROM posting WHERE company_id = ? ORDER BY (id = ?) DESC, id DESC LIMIT 50",
                        (company_id, posting_id or 0)).fetchall()
    return [dict(r) for r in rows]


# ------------------------------------------------------------------------- the text a page keeps (§2.6, no browser)

CAPTURE = {"title", "h1", "h2", "h3", "h4", "h5", "h6", "p", "li"}
SKIP = {"script", "style", "nav", "footer", "noscript", "template", "svg"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


class _Page(HTMLParser):
    """The title, the meta and Open Graph descriptions, headings, paragraphs and list items, each a line; scripts,
    styles, navigation and footers dropped. Every link's href is kept, navigation's too, in the page's order."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.lines, self.links, self.skip, self.open, self.buf = [], [], [], None, []

    def _flush(self):
        text = " ".join("".join(self.buf).split())
        if text:
            self.lines.append(text)
        self.open, self.buf = None, []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a" and attrs.get("href"):
            self.links.append(attrs["href"])
        if tag == "meta":
            name = (attrs.get("name") or attrs.get("property") or "").lower()
            if name in ("description", "og:description") and (attrs.get("content") or "").strip():
                self.lines.append(" ".join(attrs["content"].split()))
            return
        if tag in VOID:
            if tag == "br" and self.open:
                self.buf.append(" ")
            return
        if tag in SKIP:
            self.skip.append(tag)
            return
        if self.skip:
            return
        if tag in CAPTURE:
            if self.open is None:
                self.open = tag
            elif self.open in ("p", "li") and tag != "p":   # an unclosed paragraph or item ends at the next block
                self._flush()
                self.open = tag
            elif tag == self.open:
                self._flush()
                self.open = tag
        elif self.open:
            self.buf.append(" ")

    def handle_endtag(self, tag):
        if self.skip:
            if tag in self.skip:
                while self.skip and self.skip.pop() != tag:
                    pass
            return
        if tag == self.open:
            self._flush()
        elif self.open:
            self.buf.append(" ")

    def handle_data(self, data):
        if not self.skip and self.open:
            self.buf.append(data)


def page_text(markup: str) -> tuple[str, list[str]]:
    """(the page's text, one line per kept element, repeats dropped; its links' hrefs, in order)."""
    parser = _Page()
    parser.feed(markup)
    parser.close()
    if parser.open:
        parser._flush()
    seen, lines = set(), []
    for line in parser.lines:
        line = ats.visible(line).replace("\xa0", " ").strip()
        if line and line not in seen:
            seen.add(line)
            lines.append(line)
    return "\n".join(lines), parser.links


def words(text: str) -> int:
    return len((text or "").split())


def text_hash(text: str) -> str:
    return hashlib.sha256((text or "").encode()).hexdigest()


def _same_site(a: str, b: str) -> bool:
    return _registered(a) == _registered(b)


def page_links(home: str, hrefs: list[str]) -> list[str]:
    """At most MORE_PAGES links of the home page to its own site whose path's first word is one of LINK_WORDS, in the
    page's order, each once, the query and fragment dropped."""
    host = urlsplit(home).hostname or ""
    out, seen = [], {urlsplit(home).path.rstrip("/").lower()}
    for href in hrefs:
        try:
            parts = urlsplit(urljoin(home, href.strip()))
        except ValueError:
            continue
        if parts.scheme not in ("http", "https") or not _same_site(parts.hostname or "", host):
            continue
        segs = [s for s in parts.path.split("/") if s]
        if not segs or re.split(r"[-_.]", segs[0].lower())[0] not in LINK_WORDS:
            continue
        key = parts.path.rstrip("/").lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(f"{parts.scheme}://{parts.hostname}{parts.path}")
        if len(out) >= MORE_PAGES:
            break
    return out


# ------------------------------------------------------------------------- the fetch (no model call)

class Unreachable(Exception):
    """No answer from the site: a network error, a timeout, too many redirects."""


def fetch(client: httpx.Client, url: str) -> tuple[int, str, bytes, str]:
    """(status, the address it ended at, its body's first PAGE_BYTES bytes, its content type), paced per host and
    within ats.DEADLINE in all; Unreachable when nothing answered."""
    sites.pace((urlsplit(url).hostname or "").lower(), sys.modules[__name__])
    deadline = ats.clock() + ats.DEADLINE
    try:
        with client.stream("GET", url) as response:
            body = bytearray()
            if response.status_code in (200, 401, 403, 429, 503):   # a challenge page answers with one of these
                for chunk in response.iter_bytes():
                    body += chunk
                    if len(body) >= PAGE_BYTES or ats.clock() > deadline:
                        break
            return (response.status_code, str(response.url), bytes(body[:PAGE_BYTES]),
                    response.headers.get("content-type", ""))
    except (httpx.HTTPError, httpx.InvalidURL, ats.Overrun) as e:
        raise Unreachable(f"{type(e).__name__}: {e}") from e


def robots(client: httpx.Client, home: str) -> robotparser.RobotFileParser:
    """The site's robots.txt, read with the standard library's parser: a 401 or 403 disallows everything, any other
    answer but a 200, or none, allows everything, as the parser's own read does."""
    parser = robotparser.RobotFileParser()
    parts = urlsplit(home)
    try:
        status, _, body, _ = fetch(client, f"{parts.scheme}://{parts.hostname}/robots.txt")
    except Unreachable:
        status, body = None, b""
    if status in (401, 403) and not CHALLENGE.search(body.decode("utf-8", errors="replace")):
        parser.disallow_all = True                   # a challenge page says nothing of robots: the home page's read says it
    elif status == 200:
        parser.parse(body.decode("utf-8", errors="replace").splitlines())
    else:
        parser.allow_all = True
    return parser


def _html(body: bytes, content_type: str) -> str | None:
    if content_type and "html" not in content_type.lower() and "text/plain" not in content_type.lower():
        return None
    return body.decode("utf-8", errors="replace")


def _main_label(host: str) -> str:
    labels = _registered(host).split(".")
    return _name_key(labels[-2] if len(labels) >= 2 else labels[0])


def moved_away(home: str, final: str, company: str | None) -> bool:
    """Whether a home page ended at another site whose name holds neither the first site's nor the company's: another
    company's site, as an acquired company's redirects to its buyer's, never read for this one (§2.6). The same name
    on another host or ending (`hightouch.io` to `hightouch.com`, `www.` added or dropped) is the same site."""
    a, b = urlsplit(home).hostname or "", urlsplit(final).hostname or ""
    if _registered(a) == _registered(b):
        return False
    old, new, name = _main_label(a), _main_label(b), _name_key(company)
    return not (old and (old in new or new in old)) and not (len(name) >= 3 and name in new)


def read_site(client: httpx.Client, home: str, company: str | None = None) -> dict:
    """One read of a site: {state, reason, retry, site, pages: [{url, status, text, words}]}. `retry` is true for a
    failure the job's usual retries may get past (no answer, a 429 or a 5xx)."""
    allowed = robots(client, home)
    if not allowed.can_fetch(ats.USER_AGENT, home):
        return {"state": "blocked", "reason": "The site's robots.txt doesn't allow reading its home page.", "retry": False,
                "site": home, "pages": []}
    try:
        status, final, body, kind = fetch(client, home)
    except Unreachable as e:
        return {"state": "failed", "reason": f"The site didn't answer ({e}).", "retry": True, "site": home, "pages": []}
    markup = _html(body, kind) if status == 200 else None
    if status in (200, 401, 403, 429, 503) and CHALLENGE.search(body.decode("utf-8", errors="replace")):
        return {"state": "blocked", "reason": "The site answered with a challenge page.", "retry": False, "site": home,
                "pages": []}
    if status in (401, 403):
        return {"state": "blocked", "reason": f"The site answered {status}.", "retry": False, "site": home, "pages": []}
    if status != 200:
        return {"state": "failed", "reason": f"The site answered {status}.", "retry": status == 429 or status >= 500,
                "site": home, "pages": []}
    if moved_away(home, final, company):
        host = _registered(urlsplit(final).hostname or "")
        return {"state": "none", "reason": f"The site sends its visitors to {host}, another site, so it wasn't read.",
                "retry": False, "site": home, "redirected": final, "pages": []}
    text, hrefs = page_text(markup or "")
    pages = [{"url": final, "status": status, "text": text, "words": words(text)}]
    for link in page_links(final, hrefs):
        if not allowed.can_fetch(ats.USER_AGENT, link):
            continue
        try:
            got, at, body, kind = fetch(client, link)
        except Unreachable:
            continue
        if got != 200 or (more := _html(body, kind)) is None or CHALLENGE.search(more):
            pages.append({"url": at, "status": got, "text": "", "words": 0})
            continue
        text, _ = page_text(more)
        pages.append({"url": at, "status": got, "text": text, "words": words(text)})
    total = sum(p["words"] for p in pages)
    read = {"site": home, "pages": pages, "retry": False}
    if _registered(urlsplit(final).hostname or "") != _registered(urlsplit(home).hostname or ""):
        read["redirected"] = final
    if total < THIN_WORDS:
        return {**read, "state": "thin",
                "reason": f"The site's pages hold {total} words, under {THIN_WORDS}: it is drawn by scripts."}
    return {**read, "state": "ok", "reason": None}


# ------------------------------------------------------------------------- storing (company_page, company.research)

def fresh(company: dict, pol: dict | None = None) -> bool:
    """Whether the company's research is newer than policy.research_days (absent 30): reused, nothing fetched."""
    at = (company.get("research") or {}).get("at")
    if not at:
        return False
    try:
        stamp = dt.datetime.strptime(at, jobs.TIME_FORMAT).replace(tzinfo=dt.timezone.utc)
    except ValueError:
        return False
    return jobs.clock() - stamp < dt.timedelta(days=llm.research_days(pol))


def store(conn, company_id: int, read: dict, *, came_from: str | None, job_id: int | None, source: str = "site") -> dict:
    """The read kept: each page a company_page row, and company.research {state, reason, site, from, redirected?,
    pages (their ids), words, at, job_id, notes None}: notes are made from these pages anew."""
    with db.transaction(conn):
        ids = [db.insert(conn, "company_page", {"company_id": company_id, "url": p["url"], "source": source,
                                                "status": p.get("status"), "text": p["text"], "text_hash": text_hash(p["text"]),
                                                "words": p["words"]}) for p in read["pages"]]
        research = {"state": read["state"], "reason": read["reason"], "site": read.get("site"), "from": came_from,
                    **({"redirected": read["redirected"]} if read.get("redirected") else {}),
                    "pages": ids, "words": sum(p["words"] for p in read["pages"]), "at": db.now(conn), "job_id": job_id,
                    "notes": None}
        db.update(conn, "company", company_id, {"research": research})
    return research


def _then(conn, payload: dict, job_id: int | None) -> list[dict]:
    """The successor as the job's own row holds it now, not as the claim copied it: Draft again writes the price he was
    shown on it while the site is being read (api.form_job, issue 1613). With no job, the payload's."""
    if job_id is not None:
        payload = db.get(conn, "job", job_id)["payload"]
    return [payload["then"]] if isinstance(payload.get("then"), dict) else []


def research_company(payload: dict, *, conn, job_id: int | None) -> dict:
    """The research_company job (§2.1, the fetch lane; §2.6): `{company_id, posting_id?, again?, then?}`. A company
    whose research is fresh is left as it is unless `again`; otherwise its site is found (site_for, `posting_id` first)
    and read, and the read stored with its state. A failure the job's retries may get past raises while attempts remain,
    and is stored as `failed` on the last. `then`, the job waiting on the research, is its successor however the read
    went, read from the job's row as it returns: research never blocks a draft."""
    company = db.get(conn, "company", payload["company_id"])
    if company is None:
        return {"skipped": "no_company", "enqueue": _then(conn, payload, job_id)}
    if not payload.get("again") and fresh(company):
        return {"company_id": company["id"], "reused": True, "state": company["research"].get("state"),
                "enqueue": _then(conn, payload, job_id)}
    found = site_for(conn, company, postings_of(conn, company["id"], payload.get("posting_id")))
    if found is None:
        store(conn, company["id"], {"state": "none", "reason": "No company site known.", "pages": []},
              came_from=None, job_id=job_id)
        return {"company_id": company["id"], "state": "none", "enqueue": _then(conn, payload, job_id)}
    home, came_from = found
    with ats.client() as client:
        read = read_site(client, home, company["name"])
    if read["retry"] and job_id is not None:
        job = db.get(conn, "job", job_id)
        if job["attempts"] + 1 < job["max_attempts"]:
            raise RuntimeError(f"{home}: {read['reason']}")   # the job's usual retries (§2.1)
    research = store(conn, company["id"], read, came_from=came_from, job_id=job_id)
    return {"company_id": company["id"], "state": research["state"], "site": home, "pages": len(research["pages"]),
            "words": research["words"], **({"reason": research["reason"]} if research["reason"] else {}),
            "enqueue": _then(conn, payload, job_id)}


def ahead(conn, company_id: int | None, item: dict, posting_id: int | None = None) -> dict:
    """The enqueue item a job waiting on the company's research puts in its place (§2.6): a research_company with the
    item as its `then` when the company's research isn't fresh, else the item as it is. The writer (issue 711) puts its
    tailor_answer behind it under policy.answer_writer topics; nothing calls it before that."""
    company = db.get(conn, "company", company_id) if company_id is not None else None
    if company is None or fresh(company):
        return item
    payload = {"company_id": company_id, "then": item, **({"posting_id": posting_id} if posting_id else {})}
    return {"kind": "research_company", "payload": payload, **({"priority": item["priority"]} if "priority" in item else {})}


def paste(conn, company_id: int, text: str, url: str | None = None) -> dict:
    """The paste box (§2.6, §5): his copy of the site's text, kept as a page with source `pasted` in place of the
    research it replaces, its state by the same rule as a read (THIN_WORDS), its notes made by the same call and the
    same quote check. No call here."""
    clean = ats.clean(text or "")
    if not clean:
        raise ValueError("The pasted text is empty.")
    n = words(clean)
    read = {"state": "ok" if n >= THIN_WORDS else "thin",
            "reason": None if n >= THIN_WORDS else f"The pasted text holds {n} words, under {THIN_WORDS}.",
            "site": (url or "").strip() or None,
            "pages": [{"url": (url or "").strip() or "pasted", "status": None, "text": clean, "words": n}]}
    return store(conn, company_id, read, came_from="pasted", job_id=None, source="pasted")


def pages(conn, research: dict) -> list[dict]:
    """The research's pages, in its order."""
    ids = list(research.get("pages") or [])
    if not ids:
        return []
    rows = {r["id"]: dict(r) for r in conn.execute(
        f"SELECT * FROM company_page WHERE id IN ({', '.join('?' * len(ids))})", ids)}
    return [rows[i] for i in ids if i in rows]


def view(conn, company: dict) -> dict:
    """The research as GET /api/companies/:id/research gives it: the stored research, each page without its text, and
    `fresh`."""
    research = dict(company.get("research") or {})
    if research:
        research["pages"] = [{k: p[k] for k in ("id", "url", "source", "status", "words", "fetched_at")}
                             for p in pages(conn, research)]
    return {"company_id": company["id"], "name": company["name"], "domain": company.get("domain"),
            "research": research or None, "fresh": fresh(company)}


# ------------------------------------------------------------------------- the notes (a model call, never in the fetch lane)

class Note(BaseModel):
    kind: str
    says: str
    quote: str
    page: str


class NotesReply(BaseModel):
    """company_notes's reply (§3): at most 12 notes, each a kind, a `says` line, an exact quote and its page's key."""
    notes: list[Note]


def entry_errors(pol: dict) -> list[str]:
    """The lines the notes call needs and lacks, as written under `policy:`: models.company_notes and
    max_tokens.company_notes, required only where the notes are made (§7)."""
    out = []
    for key in ("models", "max_tokens"):
        entries = pol.get(key) if isinstance(pol.get(key), dict) else {}
        out += [f"{key}.{n}" for n in llm.RESEARCH_PROMPTS if n not in entries]
    return out


def flat(text: str) -> str:
    return " ".join((text or "").split())


def pages_field(kept: list[dict]) -> tuple[str, dict]:
    """The prompt's {pages}: each page under its key, p1, p2, ..., between its marks with its address, the texts cut to
    NOTES_WORDS words in all, in order; and {key: the page's whole stored text}, which the quotes are checked against."""
    left, parts, by_key = NOTES_WORDS, [], {}
    for i, p in enumerate(kept, 1):
        if left <= 0:
            break
        said = p["text"].split()
        if not said:
            continue
        key = f"p{i}"
        shown = p["text"] if len(said) <= left else " ".join(said[:left])
        left -= min(len(said), left)
        by_key[key] = p["text"]
        parts.append(f"=== page {key}: {p['url']} ===\n{shown}\n=== end of page {key} ===")
    return "\n\n".join(parts), by_key


COMMON = {"a", "an", "the", "it", "its", "they", "their", "this", "these", "we", "our", "you", "your", "he", "she", "his",
          "her", "one", "each", "every", "most", "many", "some", "teams", "customers", "companies", "users"}
PRONOUNS = {"I", "I'm", "I've", "I'd", "I'll", "I’m", "I’ve", "I’d", "I’ll"}   # the applicant, never a name


def unheld(says: str, quote: str, company: str) -> list[str]:
    """The names and numbers of a `says` line its quote doesn't hold, the company's own name aside: every number, and
    every token with a capital letter, a digit or a symbol in it (ledger.name_tokens), a common word opening the
    sentence excepted."""
    known = f"{quote} {company}"
    nums = ledger._numbers(ledger.digits(says)) - ledger._numbers(ledger.digits(quote))
    out = sorted(nums)
    for token in ledger.name_tokens(says):
        token = re.sub(r"['’]s$", "", token)          # left out of the public code: the working candidate's own material
        if token in PRONOUNS or (says.lstrip().startswith(token) and token.lower() in COMMON):
            continue
        if not ledger._resolves(token, known) and token.upper() not in nums and token not in out:
            out.append(token)
    return out


def company_unheld(sentence: str, cited: list[dict], sections: str, company: str) -> list[str]:
    """The names and numbers of one company sentence of a draft that neither a note it cites nor the posting's sections
    hold (§2.6, how it is kept honest, item 4): what code finds, as unheld finds it; the writer's own check (issue 711)
    reads the tokens it leaves with the name reader."""
    return unheld(sentence, " ".join([*(n.get("quote") or "" for n in cited), sections or ""]), company)


def check_note(note: dict, by_key: dict, company: str) -> str | None:
    """Python's checks of one note, before Jev's read: None when it passes, else why it is dropped."""
    if note["kind"] not in KINDS:
        return f"kind {note['kind']!r} is none of {', '.join(KINDS)}"
    if note["page"] not in by_key:
        return f"page {note['page']!r} is no page sent"
    quote = flat(note["quote"])
    n = words(quote)
    if not QUOTE_WORDS[0] <= n <= QUOTE_WORDS[1]:
        return f"the quote runs {n} words, not {QUOTE_WORDS[0]} to {QUOTE_WORDS[1]}"
    if quote not in flat(by_key[note["page"]]):
        return "the quote is not in its page's text word for word"
    if not flat(note["says"]):
        return "the says line is empty"
    if missing := unheld(note["says"], quote, company):
        return f"the says line holds {', '.join(missing)}, which its quote doesn't"
    return None


def supported(conn, job_id: int | None, claim: str, sources: dict, *, console: bool = False) -> float:
    """Jev's probability that `claim` says only what `sources` state (jev_supported.md, one question, `claim`)."""
    got = llm.decide(SUPPORTED_PROMPT, conn=conn, job_id=job_id, model=llm.JEV_MODEL,
                     state={"claim": claim, "sources": sources}, questions={"claim": {}}, console=console)
    return float(got.answers["claim"]["probabilities"].get(SUPPORTED, 0.0))


class NoNotes(Exception):
    """A research the notes can't be made from: not `ok`, no page with text, or a line the call needs is missing."""


def make_notes(conn, company_id: int, *, job_id: int | None = None) -> dict:
    """The notes of a company's research (§2.6): one company_notes call on its pages, then each note checked in Python
    (check_note) and read by Jev, kept when `supported` is at policy.supported_threshold (absent 0.80) or above, at most
    NOTES_MOST, named n1, n2, ...; every dropped note counted with why. Kept on company.research with the call's model,
    prompt hash and row. NoNotes before any call; a failed Jev call raises and keeps nothing."""
    company = db.get(conn, "company", company_id)
    research = dict(company.get("research") or {})
    if research.get("state") != "ok":
        raise NoNotes(f"the research is {research.get('state') or 'not done'}, not ok")
    pol = llm.policy()
    if missing := entry_errors(pol):
        raise NoNotes(f"the profile lacks {', '.join(missing)}")
    field, by_key = pages_field(pages(conn, research))
    if not by_key:
        raise NoNotes("no page holds text")
    reply = llm.call(NOTES_PROMPT, conn=conn, job_id=job_id, reply=NotesReply, company=company["name"], pages=field)
    threshold = llm.supported_threshold(pol)
    kept, dropped = [], []
    for raw in reply.fields["notes"]:
        if len(kept) >= NOTES_MOST:
            dropped.append({**raw, "why": f"past the {NOTES_MOST} kept"})
            continue
        if why := check_note(raw, by_key, company["name"]):
            dropped.append({**raw, "why": why})
            continue
        p = supported(conn, job_id, flat(raw["says"]), {"quote": flat(raw["quote"])})
        if p < threshold:
            dropped.append({**raw, "why": f"Jev reads it as supported at {p:.2f}, under {threshold:.2f}", "supported": p})
            continue
        kept.append({"id": f"n{len(kept) + 1}", "kind": raw["kind"], "says": flat(raw["says"]),
                     "quote": flat(raw["quote"]), "page": raw["page"], "supported": p})
    found = {"notes": kept, "dropped": dropped, "notes_at": db.now(conn), "notes_model": reply.model,
             "notes_prompt_hash": reply.prompt_hash, "notes_llm_call_id": reply.llm_call_id,
             "supported_threshold": threshold}
    with db.transaction(conn):
        now = db.get(conn, "company", company_id)["research"] or {}
        if now.get("pages") != research.get("pages"):   # read again while the call ran: these notes are of old pages
            return {**research, **found, "stale": True}
        db.update(conn, "company", company_id, {"research": {**now, **found}})
    return {**now, **found}


def notes_current(research: dict | None) -> bool:
    """Whether the research's notes are made, of its pages, with today's prompt."""
    research = research or {}
    return research.get("notes") is not None and \
        research.get("notes_prompt_hash") == llm.prompt_hash(llm.load(NOTES_PROMPT)[0])


def notes_due(company: dict | None) -> bool:
    """Whether a draft written for this company now would make its notes (§2.6): its site is read again first, or the
    read it has holds text and no current notes. A read that finds no text makes none, which nothing says before it."""
    if company is None:
        return False
    found = company.get("research") or {}
    return not fresh(company) or (found.get("state") == "ok" and not notes_current(found))


NO_NOTES = "none: the company's site could not be read. Say about the company only what the job description says."


def writer_notes(research: dict | None) -> str:
    """The writer's {company_notes} (§2.6, how the notes reach the writer): each kept note under its id with its kind,
    its `says` line and its quote; with none, NO_NOTES."""
    notes = (research or {}).get("notes") or []
    if (research or {}).get("state") != "ok" or not notes:
        return NO_NOTES
    return "\n".join(f"{n['id']} ({n['kind']}): {n['says']} Quote: \"{n['quote']}\"" for n in notes)
