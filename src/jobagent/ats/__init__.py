"""
The ATS adapters' shared parts: URL recognition, the HTTP client, HTML to text,
board fetch and careers-page fingerprints. Implements docs/architecture.md §2.3,
with the URL shapes of §2.2 (stage 2) and §5.

Each adapter returns the canonical shape {title, location, url, jd, remote, jd_html}, jd_html stored only (build 7.5),
and Greenhouse, Lever and Ashby `published` besides, the board's own published date, read by published() and
published_ms() (issue 1376); every other adapter leaves the key out, which db.add_postings reads as None;
ATS-specific JSON never leaves this package. The ycombinator board (§2.3, issue 180) is a board too, read from a YC
company's own jobs page, but never probed by name: it is in BOARDS, not in ADAPTERS, stage 1's probe order (§2.2). So is
the eightfold board (§2.3, Search boards, issue 373): a company's searches on its Eightfold career site, read by
ats/eightfold.py, never fetched through fetch_board. Every search platform is (issue 390): PLATFORMS names each, a
module with the same parts (ats/sites.py), `eightfold`, `amazon`, `google` (issue 391), `apple` (issue 392), `meta`
(issue 393), `workday` (issue 394), `ibm` (issue 417), `shopify` (issue 420), `salesforce` and `snap` (issue 416),
`successfactors` (issue 418), `talentbrew` (issue 421), `phenom` (issue 395) and `oraclecloud` (issue 415).
"""

import contextvars
import datetime
import html
import json
import re
import time
from html.parser import HTMLParser
from urllib.parse import parse_qs, unquote, urlsplit

import httpx

TIMEOUT = 10                                         # seconds (§2.3)
USER_AGENT = "jobagent/0.1"                          # (§2.3)
DEADLINE = 60                                        # seconds for one whole fetch, redirects and body included (§2.3)
PAGE_LIMIT = 5_000_000                               # bytes: a careers page over it is a miss (§2.2)
BOARD_LIMIT = 50_000_000                             # bytes: a board over it is an error (§2.3)
clock = time.monotonic                               # tests replace it


class BoardError(Exception):
    """A board fetch that failed: a 404, any other status, a body that isn't the
    expected JSON, or no response (a YC page that isn't the expected page, too). `status` is the HTTP status, None when the body
    failed or nothing answered; `answered` is False when no HTTP response came
    back at all (§2.2, §2.3), or none after a 429, whose `status` is then 429 (sites.request)."""

    def __init__(self, message: str, *, answered: bool, status: int | None = None):
        super().__init__(message)
        self.answered = answered
        self.status = status


def client(transport: httpx.BaseTransport | None = None) -> httpx.Client:
    """The one place an HTTP client is made: one per job (§2.3). Tests pass an
    httpx.MockTransport, so the timeout and User-Agent are still these."""
    return httpx.Client(timeout=TIMEOUT, follow_redirects=True, headers={"User-Agent": USER_AGENT},
                        transport=transport, event_hooks={"request": [_in_time, _yc_pace]})


def _yc_pace(request: httpx.Request) -> None:
    """Every request to ycombinator.com waits for its pace, from the whole process (§2.3, The ycombinator board)."""
    ycombinator.pace(request)


class Overrun(Exception):
    """A fetch past its deadline or over its size limit (§2.3). Something answered."""


_deadline = contextvars.ContextVar("deadline", default=None)


def _in_time(request: httpx.Request) -> None:
    """Before each request, each redirect included: past the fetch's deadline, stop."""
    deadline = _deadline.get()
    if deadline is not None and clock() > deadline:
        raise Overrun(f"past the {DEADLINE}s deadline")


def get(client: httpx.Client, url: str, *, limit: int, seconds: float | None = None, post: dict | None = None,
        headers: dict | None = None, form: dict | None = None) -> tuple[httpx.Response, bytes]:
    """One GET within DEADLINE seconds in all, redirects included, and a body of at
    most `limit` bytes; else Overrun (§2.3). The timeout bounds each wait, and this,
    the whole fetch. A body is read only for a 200. `seconds`, a caller's own shorter
    budget (the form search's, §2.7), trims both the deadline and each wait to fit.
    `post`, a JSON body, makes it a POST, as Apple's search is (§2.3, The Apple reader); `form`, a form-encoded body,
    makes it a POST too, as Meta's GraphQL call is (§2.3, The Meta reader); `headers` are sent besides."""
    deadline = clock() + (DEADLINE if seconds is None else min(DEADLINE, seconds))
    token = _deadline.set(deadline)
    wait = {} if seconds is None else {"timeout": max(0.001, min(TIMEOUT, seconds))}
    sent = {"headers": headers} if headers else {}
    if post is not None:
        sent["json"] = post
    if form is not None:
        sent["data"] = form
    try:
        body = bytearray()
        with client.stream("GET" if post is None and form is None else "POST", url, **wait, **sent) as response:
            if response.status_code == 200:
                for chunk in response.iter_bytes():
                    body += chunk
                    if len(body) > limit:
                        raise Overrun(f"body over {limit} bytes")
                    if clock() > deadline:
                        raise Overrun(f"past the {DEADLINE}s deadline")
        return response, bytes(body)
    finally:
        _deadline.reset(token)


# ------------------------------------------------------------- text

BLOCKS = {"p", "div", "br", "hr", "li", "ul", "ol", "dl", "dt", "dd", "h1", "h2", "h3", "h4", "h5", "h6",
          "table", "tr", "td", "th", "thead", "tbody", "tfoot", "caption", "section", "article", "header",
          "footer", "main", "nav", "aside", "blockquote", "pre", "figure", "figcaption"}       # §2.3


INLINE = {"b", "strong", "i", "em", "span", "a", "u", "small", "sub", "sup", "mark", "code", "font",
          "wbr"}                                     # add nothing, as a browser shows them (§2.3)
HIDDEN = {"script", "style"}                         # their text is never shown (§2.3)


INVISIBLE = re.compile("[\u200b\u200c\u200d\u2060\ufeff\u00ad]")   # removed from stored text (§2.3)


def visible(text: str) -> str:
    """The text without zero-width spaces, joiners, word joiners, BOMs and soft hyphens (§2.3, §2.4)."""
    return INVISIBLE.sub("", text)                   # a regex scan: str.translate is slow on long JDs


def _boundary(tag: str) -> str:
    return "\n" if tag in BLOCKS else "" if tag in INLINE else " "


class _Text(HTMLParser):
    """A block element inserts a newline, an inline element nothing, any other
    tag a space. Text inside script and style is dropped (§2.3)."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.hidden = [], None

    def handle_starttag(self, tag, attrs):
        self.parts.append(_boundary(tag))
        if tag in HIDDEN:
            self.hidden = tag

    def handle_endtag(self, tag):
        self.parts.append(_boundary(tag))
        if tag == self.hidden:
            self.hidden = None

    def handle_data(self, data):
        if self.hidden is None:
            self.parts.append(data)


def clean(text: str) -> str:
    """A non-breaking space becomes a space; invisible characters, trailing spaces
    and runs of blank lines go."""
    lines = [line.rstrip() for line in visible(text).replace("\xa0", " ").splitlines()]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()


TAG = re.compile(r"<[^>]*>")
OPENER = re.compile(r"<(?:!--|!\[CDATA\[|!\[?|\?|/?[A-Za-z][^\s<>]*)")   # markup that never closed


def _stripped(markup: str) -> str:
    """The text of markup the parser couldn't finish: its tags, and any it opened
    and never closed, stripped."""
    return html.unescape(OPENER.sub(" ", TAG.sub(" ", markup)))


def html_or_none(value) -> str | None:
    """A posting's HTML as its ATS gave it, stored only (build 7.5, §2.3): a non-blank string, else None. Nothing reads it yet."""
    return value if isinstance(value, str) and value.strip() else None


def html_to_text(markup: str, notes: list | None = None, field: str = "html") -> str:
    """Plain text from HTML with the stdlib parser, as a browser shows it: a newline
    at each block element, nothing at an inline one, a space at any other tag,
    then each run of spaces collapsed to one (§2.3).

    No text is dropped but script and style: what the parser leaves unparsed at
    the end (an unclosed comment, an unbalanced quote, an unclosed script) is
    appended with its tags stripped and noted, so a hard stop always reaches
    gate 1 (§2.3)."""
    parser = _Text()
    parser.feed(markup)
    tail, start = parser.rawdata, len(parser.parts)
    parser.close()
    kept = " ".join(_stripped(tail).split())
    if kept and kept not in " ".join("".join(parser.parts[start:]).split()):     # close() lost words
        parser.parts[start:] = ["\n", kept]
        if notes is not None:
            notes.append(f"{field}: unparsed markup at the end; its text kept with the tags stripped")
    text = visible("".join(parser.parts)).replace("\xa0", " ")
    return clean("\n".join(re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()))


# ------------------------------------------------------------- URLs

def posting_url(ats: str, slug: str, job_id) -> str:
    """The canonical posting URL (§2.3)."""
    return BOARDS[ats].posting_url(slug, job_id)


def ashby_board(name: str) -> str:
    """An Ashby board's name as the pipeline writes it (§2.2, issue 2349): a space, `+` and `%20` are one board, written
    `%20`; every other character and escape as given."""
    return re.sub(r"[ +]", "%20", name)


def _embedded(path: list[str], query: dict) -> tuple[str, str, str | None] | None:
    """What a Greenhouse `/embed/...` address names, `path` what follows `embed`, lowercased (§5, issue 2349): the job of
    `job_app` with `for` and a numeric `token`, the board of `job_board` with `for`, else None."""
    slug, token = (query.get(key, [""])[0].strip() for key in ("for", "token"))
    if not re.fullmatch(SLUG, slug):
        return None
    if path == ["job_app"] and token.isascii() and token.isdigit():
        return "greenhouse", slug, token
    return ("greenhouse", slug, None) if path == ["job_board"] else None


def recognize(url: str) -> tuple[str, str, str | None] | None:
    """(ats, slug, job_id) for one of the three ATS posting shapes, a YC job page or a search platform's job page, job_id
    None for a board URL (a YC company's page or its jobs page, a platform's search link), or None for anything else.
    An Eightfold job page is `/careers/job/{id}` or `/careers?pid={id}` on the site's host, its slug (§5, issue 373);
    an Amazon one `/{lang}/jobs/{id}` on amazon.jobs, slug `amazon.jobs` (issue 390); a Google one
    `/about/careers/applications/jobs/results/{id}` on www.google.com, slug `www.google.com` (issue 391); an Apple one
    `/{locale}/details/{id}` on jobs.apple.com, slug `jobs.apple.com` (issue 392); a Meta one `/jobs/{id}` or
    `/profile/job_details/{id}` on www.metacareers.com, slug `www.metacareers.com` (issue 393); a Workday one
    `/{site}/details/{id}` or `/{site}/job/{location}/{id}` on `*.myworkdayjobs.com`, slug `{host}/{site}` lowercased
    (issue 394); a Phenom one `/{country}/{language}/job/{id}` on the site's own host, slug `{host}/{country}/{language}`
    (issue 395); an Oracle Recruiting Cloud one `/{lang}/sites/{site}/job/{id}` (or `/jobs/preview/{id}`), under
    `/hcmUI/CandidateExperience` on `*.oraclecloud.com`, slug `{host}/{site}` (issue 415); an IBM one
    `/[{locale}/]careers/JobDetail?jobId={id}` on careers.ibm.com, slug `www.ibm.com` (issue 417); a Shopify one
    `/[{locale}/]careers/{slug}_{id}` or `/careers?ashby_jid={id}` on www.shopify.com, slug `www.shopify.com`
    (issue 420); a Salesforce one `/company/careers/jobs/{id}/{slug}/` on www.salesforce.com, slug `www.salesforce.com`,
    and a Snap one `/job?id={id}` on careers.snap.com, slug `careers.snap.com` (issue 416); a SuccessFactors one `/job/{slug}/{id}/` on careers.sap.com or jobs.sap.com, slug `careers.sap.com`
    (issue 418); a TalentBrew one `[/{lang}]/job/{place}/{title}/{org}/{id}` on any host, slug its host, id `{org}/{id}`
    (issue 421). A Greenhouse form opened by itself, `/embed/job_app?for={slug}&token={id}`, is that job, and
    `/embed/job_board?for={slug}` its board; any other `embed` address is None (issue 2349). An Ashby slug comes back
    with each space of its name as `%20` (ashby_board). Drops the query, the
    fragment, a trailing /, Lever's /apply and Ashby's /application; accepts
    boards.greenhouse.io and gh_jid= (§5).
    A path with anything but printable ASCII in it is none of the three shapes.
    The slug comes back as written: slugs match case-insensitively (§5), so the
    caller looks it up rather than building a URL from it."""
    parts = urlsplit(url.strip())
    host = (parts.hostname or "").lower()
    segs = [s for s in parts.path.split("/") if s]
    if not segs or not all(s.isascii() and s.isprintable() for s in segs):
        return None
    if host in ("job-boards.greenhouse.io", "boards.greenhouse.io"):
        if segs[0].lower() == "embed":
            return _embedded([s.lower() for s in segs[1:]], parse_qs(parts.query))
        if len(segs) == 3 and segs[1].lower() == "jobs" and segs[2].isdigit():
            return "greenhouse", segs[0], segs[2]
        jid = parse_qs(parts.query).get("gh_jid", [""])[0]
        if jid.isascii() and jid.isdigit():
            return "greenhouse", segs[0], jid
        return ("greenhouse", segs[0], None) if len(segs) == 1 else None
    if host == "jobs.lever.co":
        if len(segs) == 3 and segs[2].lower() == "apply":
            segs = segs[:2]
        if len(segs) <= 2:
            return "lever", segs[0], segs[1] if len(segs) == 2 else None
        return None
    if host == "jobs.ashbyhq.com":
        if len(segs) == 3 and segs[2].lower() == "application":   # the link after clicking Apply (§5)
            segs = segs[:2]
        if len(segs) <= 2:
            return "ashby", ashby_board(segs[0]), segs[1] if len(segs) == 2 else None
        return None
    if host in ycombinator.HOSTS and len(segs) >= 2 and segs[0].lower() == "companies":   # §5, issue 180
        if len(segs) == 2 or (len(segs) == 3 and segs[2].lower() == "jobs"):
            return "ycombinator", segs[1], None
        if len(segs) == 4 and segs[2].lower() == "jobs":
            return "ycombinator", segs[1], segs[3]
    for platform in PLATFORMS.values():               # §5, issues 373 and 390: the site's own host is its slug
        if (job := platform.job_ref(url)) is not None:
            return platform.NAME, job[0], job[1]
        if platform.recognized(url):
            return platform.NAME, platform.host_of(url), None
    return None


def platform_of(link: str, default: str | None = None):
    """The search platform a search link belongs to (§2.2, issue 390), else the one named `default`, else None."""
    found = next((p for p in PLATFORMS.values() if p.recognized(link)), None)
    return found or PLATFORMS.get(default or "")


SLUG = r"([A-Za-z0-9][A-Za-z0-9_.-]*)"
# An escape inside an Ashby board's name: any but those that end a name in an encoded link (/ ? # quotes < > \\ controls)
ESCAPE = r"%(?!2F|3F|23|22|3C|3E|5C|[01])[0-9A-F]{2}"
ASHBY_SLUG = rf"((?:[A-Za-z0-9]|{ESCAPE})(?:[A-Za-z0-9_.+-]|{ESCAPE})*)"
# A name written with bare spaces is read whole only where its link's end is known: a link that opens a quoted value, or
# the whole text. In running text ("jobs.ashbyhq.com/acme for our roles") a space ends the name.
ASHBY_SPACED = (r"(?:(?<=[\"'])|\A)(?:https?:)?//jobs\.ashbyhq\.com/"
                rf"((?:[A-Za-z0-9]|{ESCAPE})(?:[A-Za-z0-9_.+ -]|{ESCAPE})*)(?=[/?#\"'\\]|\Z)")
FINGERPRINTS = [                                     # §2.2 stage 2; fingerprints() returns matches in page order
    ("greenhouse", re.compile(r"boards\.greenhouse\.io/(?!embed\b)" + SLUG, re.I)),
    ("greenhouse", re.compile(r"job-boards\.greenhouse\.io/(?!embed\b)" + SLUG, re.I)),
    ("greenhouse", re.compile(r"boards-api\.greenhouse\.io/v1/boards/" + SLUG, re.I)),
    ("greenhouse", re.compile(r"greenhouse\.io/embed/job_board\?for=" + SLUG, re.I)),
    ("lever", re.compile(r"jobs\.lever\.co/" + SLUG, re.I)),
    ("ashby", re.compile(rf"{ASHBY_SPACED}|jobs\.ashbyhq\.com/{ASHBY_SLUG}", re.I)),   # its escapes kept (issue 2349)
    ("ycombinator", re.compile(r"(?<![\w.-])(?:www\.)?ycombinator\.com/companies/" + SLUG, re.I)),   # issue 180
]


ASHBY_PLAIN = re.compile(r"jobs\.ashbyhq\.com/" + ASHBY_SLUG, re.I)
# The run stops where the name does, at its %2F, so a long run of encoded links is read in linear time (issue 2434)
ASHBY_ENCODED = re.compile(rf"(jobs\.ashbyhq\.com%2F(?:[A-Za-z0-9_.-]|{ESCAPE})*)\+", re.I)


CLOSING = re.compile(r"(?:[. +]|02%)*")               # an Ashby name's closing full stops and spaces, a + one of them, read backward


def _named(ats: str, slug: str) -> str:
    """A slug a page's text gives, without what follows it: a closing full stop, and an Ashby name's closing spaces, in
    linear time (issue 2441). Empty when nothing else is left."""
    if ats != "ashby":
        return slug.rstrip(".")
    return ashby_board(slug[:len(slug) - CLOSING.match(slug[::-1]).end()])


def _names(ats: str, slug: str) -> list[str]:
    """The names a match may give, the likelier first: an Ashby name read with bare spaces whole, then up to its first
    one, since a quoted text may open with a link and go on in words (issue 2434)."""
    return [_named(ats, slug), *([_named(ats, slug.split(" ")[0])] if ats == "ashby" and " " in slug else [])]


def fingerprints(page: str) -> list[tuple[str, str]]:
    """Every (ats, slug) a careers page names, in order of first appearance, without
    repeats, a YC company page after every ATS board (§2.2, issue 180). Hosts match in any case, and a URL written
    JSON-escaped (\\/) or percent-encoded counts as written plainly. An Ashby board keeps its whole name, escapes
    included, as recognize gives it (ashby_board, issue 2349); one with bare spaces is followed by its first word
    (_names). A name that comes out empty names no board and is left out (issue 2441)."""
    page = html.unescape(page).replace("\\/", "/")
    page = ASHBY_ENCODED.sub(r"\1 ", page)             # a + in an encoded link is a space of the text around it
    page = unquote(ASHBY_PLAIN.sub(lambda m: m[0].replace("%", "%25"), page))   # a plain link's escapes are its name's
    found = sorted((ats == "ycombinator", m.start(), ats, rank, name)
                   for ats, rx in FINGERPRINTS for m in rx.finditer(page)
                   for rank, name in enumerate(_names(ats, m[m.lastindex])))
    out = []
    for *_, ats, _, slug in found:
        if slug and (ats, slug) not in out:
            out.append((ats, slug))
    return out


# ------------------------------------------------------------- fetch

PARSE_ERRORS = (ValueError, KeyError, TypeError, AttributeError)    # a body that isn't the expected JSON


def job_id(job: dict) -> str | int:
    """A raw posting's id, which builds its canonical URL; a missing or empty one won't parse."""
    found = job["id"]
    if isinstance(found, bool) or not isinstance(found, (str, int)) or found == "":
        raise ValueError(f"posting id {found!r}")
    return found


def _is(value, kind: type) -> bool:
    return isinstance(value, kind) and not (isinstance(value, bool) and kind is not bool)


def required(value, kind: type, field: str):
    """A required field (id, title, jd): of the wrong type, the posting won't parse (§2.3)."""
    if not _is(value, kind):
        raise TypeError(f"{field}: expected {kind.__name__}, got {type(value).__name__}")
    return value


def optional(value, kind: type, field: str, notes: list):
    """An optional field (location, remote): None stays None, and a value of the
    wrong type becomes None and is noted, to be listed in errors (§2.3)."""
    if value is None or _is(value, kind):
        return value
    notes.append(f"{field}: expected {kind.__name__}, got {type(value).__name__}; set to None")
    return None


def published(value, field: str, notes: list) -> str | None:
    """A board's own published date (§2.3, issue 1376): an ISO date or timestamp string, given as the ISO date it
    names, as written, its offset never converted ("2026-11-01T10:00:00-04:00" is 2026-11-01). None stays None, and a
    value of the wrong type or one that is no ISO date becomes None and is noted, as optional() does."""
    value = optional(value, str, field, notes)
    if value is None:
        return None
    try:
        return datetime.date.fromisoformat(value[:10]).isoformat()
    except ValueError:
        notes.append(f"{field}: {value[:40]!r} is no ISO date; set to None")
        return None


def published_ms(value, field: str, notes: list) -> str | None:
    """A published date given as milliseconds since the epoch, Lever's createdAt (§2.3, issue 1376): its UTC date in
    ISO form. None stays None; anything but a whole number becomes None and is noted."""
    value = optional(value, int, field, notes)
    if value is None:
        return None
    try:
        return datetime.datetime.fromtimestamp(value / 1000, datetime.timezone.utc).date().isoformat()
    except (OverflowError, OSError, ValueError):
        notes.append(f"{field}: {value} is out of range; set to None")
        return None


def each(jobs: list, slug: str, one, posting_url) -> tuple[list[dict], list[dict]]:
    """Each raw posting through the adapter's `one(job, slug, notes)`. A posting
    that won't parse, an empty or blank title or JD included, is skipped and
    listed as {url, error}, url None when its id can't be read; an optional field
    set to None is listed the same way, with its posting kept. The rest of the
    board still lands (§2.3)."""
    if not isinstance(jobs, list):
        raise TypeError(f"expected a list of postings, got {type(jobs).__name__}")
    postings, errors = [], []
    for job in jobs:
        notes = []
        try:
            posting = one(job, slug, notes)
            for field in ("title", "jd"):             # a posting with no JD can't be checked for hard stops
                if not posting[field].strip():
                    raise ValueError(f"{field}: empty")
            postings.append(posting)
            errors += [{"url": postings[-1]["url"], "error": note} for note in notes]
        except PARSE_ERRORS as e:
            try:
                url = posting_url(slug, job_id(job))
            except PARSE_ERRORS:
                url = None
            errors.append({"url": url, "error": f"{type(e).__name__}: {e}"})
    return postings, errors


def fetch_board(ats: str, slug: str, *, client: httpx.Client, seconds: float | None = None) -> tuple[list[dict], list[dict]]:
    """Every posting on a board, in the canonical shape, and the postings that
    wouldn't parse, as {url, error} (§2.3). A failure of the whole board, a 404
    (the wrong-slug case) included, raises BoardError, whose message is the
    `error` the poll records: "HTTP 404" for a 404 (§2.3). `seconds` as in get().
    A ycombinator board's jobs come with jd None where its page carries none, and a 429 or 403 raises
    ycombinator.Limited or ycombinator.Blocked (§2.3, The ycombinator board)."""
    if ats == "ycombinator":
        return ycombinator.listings(slug, client=client)
    if ats in PLATFORMS:                             # read from its searches, never as one board (issues 373, 390)
        raise BoardError(f"a {ats} site is read from its company's searches", answered=True)
    adapter = ADAPTERS[ats]
    try:
        response, body = get(client, adapter.BOARD.format(slug=slug), limit=BOARD_LIMIT, seconds=seconds)
    except Overrun as e:                             # it answered, too slowly or too much (§2.3)
        raise BoardError(str(e), answered=True) from e
    except httpx.TooManyRedirects as e:              # a redirect is an answer (§2.3)
        raise BoardError(f"{type(e).__name__}: {e}", answered=True) from e
    except (httpx.HTTPError, httpx.InvalidURL) as e:     # InvalidURL is not an HTTPError
        raise BoardError(f"{type(e).__name__}: {e}", answered=False) from e
    if response.status_code != 200:
        raise BoardError(f"HTTP {response.status_code}", answered=True, status=response.status_code)
    try:
        return adapter.parse(json.loads(body), slug)
    except PARSE_ERRORS as e:
        raise BoardError(f"unexpected response: {type(e).__name__}: {e}", answered=True) from e


from jobagent.ats import (amazon, apple, ashby, eightfold, google, greenhouse, ibm, lever, meta,  # noqa: E402
                          oraclecloud, phenom, salesforce, shopify, snap, successfactors, talentbrew, workday,
                          ycombinator)                                                        # (they use the helpers above)

ADAPTERS = {"greenhouse": greenhouse, "lever": lever, "ashby": ashby}   # probe order (§2.2)
PLATFORMS = {"amazon": amazon,                       # the search platforms, each only from a search link (§2.2, §2.3,
             "google": google,                       # issues 373, 390-395, 415-418, 420 and 421); oraclecloud's
             "apple": apple,                         # and phenom's links and eightfold's job link fit any host, so after
             "meta": meta,                           # the others, and eightfold last
             "workday": workday,                     # issue 394
             "ibm": ibm,                             # issue 417
             "shopify": shopify,                     # issue 420
             "salesforce": salesforce,               # issue 416
             "snap": snap,                           # issue 416
             "successfactors": successfactors,       # issue 418: a search link on any host only by its own parameters
             "talentbrew": talentbrew,               # issue 421: the same, by the organization its links name
             "oraclecloud": oraclecloud,             # issue 415
             "phenom": phenom,                       # issue 395
             "eightfold": eightfold}
BOARDS = {**ADAPTERS, "ycombinator": ycombinator,    # every board kind; ycombinator only from a link (§2.2, issue 180)
          **PLATFORMS}
