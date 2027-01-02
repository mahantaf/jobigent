"""
What every career-site search platform shares: the pace, one request at a time to a site and a second apart, from the
whole process; a 429's wait and the stop after it; the nightly description cap; the page guard. Implements
docs/architecture.md §2.3 (Search boards: the platforms and their pace), issue 390.

A platform is a module in `ats/` (`ats.PLATFORMS`): `eightfold`, `amazon`, `google`, `apple`, `meta`. Each has the same parts: `NAME`;
`recognized(url)`, a search link known from its URL; `job_ref(url)`, (host, id) for one of its job links; `host_of(link)`,
the site's host, its `ats_slug`; `search_key(link)`, what makes two links one search; `posting_url(host, id)`, a job's
canonical URL; `home(host)`, a link to the site when no search names it; `site(client, link)`, the site as one read
finds it; `search(client, link, where)`, every page of one search; `describe(client, where, id)`, a job's description
when the results don't carry it; and `job(client, where, id)`, one job read alone, for a link added (§5). A site that
holds something to tear down (Meta's browser, issue 393) has `close()`, which the poll calls once its company's read is
done. Each keeps its pace knobs (GAP, RETRY_AFTER, MAX_WAIT, DESCRIPTIONS, clock, sleep), set from these, so a test can set one platform's.

The pace is per site: requests to one host go one at a time, each at least GAP seconds after the last one to that host
left, whichever thread sends it; requests to different hosts don't wait on each other (§2.3, The night's read).
"""

import email.utils
import json
import threading
import time
from urllib.parse import urlsplit

import httpx

from jobagent import ats

GAP = 1.0                                            # seconds between two requests to one site, at least (§2.3)
RETRY_AFTER = 600                                    # seconds a 429 waits when it says nothing, as YC's (§2.3)
MAX_WAIT = 600                                       # a 429 asking a longer wait stops the read (§2.3)
MAX_PAGES = 500                                      # pages of one search read at most, a guard (§2.3)
DESCRIPTIONS = 500                                   # descriptions fetched per company per night, at most (§2.3)
clock = time.monotonic                               # each platform keeps its own, which tests replace
sleep = time.sleep

_guard = threading.Lock()
_hosts: dict[str, list] = {}                         # host -> [its lock, when its last request left]


class Stopped(ats.BoardError):
    """A second 429 in a row, or one asking a wait over MAX_WAIT: the read of that site stops, and counts nothing
    (§2.3)."""

    def __init__(self, why: str):
        super().__init__(why, answered=True, status=429)
        self.why = why


class NotASite(ats.BoardError):
    """A career page that answered and names no site of the platform (§2.2, §5)."""

    def __init__(self, platform: str = "Eightfold"):
        super().__init__(f"career page: no {platform} site named on it", answered=True)


def reset() -> None:
    """Forget every site's pace (tests)."""
    with _guard:
        _hosts.clear()


def pace(host: str, platform) -> None:
    """One request at a time to `host`, the platform's GAP seconds apart at least, from the whole process (§2.3)."""
    with _guard:
        entry = _hosts.setdefault(host, [threading.Lock(), None])
    with entry[0]:
        if entry[1] is not None and (wait := entry[1] + platform.GAP - platform.clock()) > 0:
            platform.sleep(wait)
        entry[1] = platform.clock()


def retry_after(response: httpx.Response, platform) -> float:
    """Retry-After in seconds or as an HTTP date; the platform's RETRY_AFTER when absent or unreadable (§2.3)."""
    said = (response.headers.get("retry-after") or "").strip()
    if said.isdigit():
        return float(said)
    try:
        return max(0.0, email.utils.parsedate_to_datetime(said).timestamp() - time.time())
    except (TypeError, ValueError, IndexError):
        return float(platform.RETRY_AFTER)


def fetch(client: httpx.Client, url: str, params: list | None = None, *, platform,
          limit: int = ats.BOARD_LIMIT, post: dict | None = None, headers: dict | None = None,
          form: dict | None = None) -> tuple[int, bytes]:
    """One request, paced for its host; (status, body), the body read only for a 200. A 429 waits and is sent once
    more; a second, or a wait over MAX_WAIT, raises Stopped. No answer, a redirect loop, a body too slow or too large
    raise BoardError as a board's would (§2.3). `post`, a JSON body, sends a POST (Apple's search, issue 392), and so
    does `form`, a form-encoded body (Meta's GraphQL call, issue 393)."""
    response, body = request(client, url, params, platform=platform, limit=limit, post=post, headers=headers, form=form)
    return response.status_code, body


def address(url: str, params: list | None = None) -> str:
    """The URL a request sends: `url` with its own query kept, whole and in its order, and `params` added after it,
    encoded as httpx encodes them; never a query replaced (§2.3, issue 445). A link sent as given keeps the user's filters; a
    reader that passes its whole query as `params`, on a URL with none, sends what it always did."""
    own = httpx.URL(url)
    if not params:
        return str(own)
    added = httpx.URL(url, params=params)
    if not own.query:
        return str(added)
    return str(added.copy_with(query=own.query + b"&" + added.query))


def request(client: httpx.Client, url: str, params: list | None = None, *, platform,
            limit: int = ats.BOARD_LIMIT, post: dict | None = None,
            headers: dict | None = None, form: dict | None = None) -> tuple[httpx.Response, bytes]:
    """fetch(), with the whole response, for a reply whose headers carry what's read (Apple's token, issue 392)."""
    full = address(url, params)
    host = (urlsplit(full).hostname or "").lower()
    limited = False
    while True:
        pace(host, platform)
        try:
            response, body = ats.get(client, full, limit=limit, post=post, headers=headers, form=form)
        except ats.Overrun as e:
            raise ats.BoardError(str(e), answered=True) from e
        except httpx.TooManyRedirects as e:
            raise ats.BoardError(f"{type(e).__name__}: {e}", answered=True) from e
        except (httpx.HTTPError, httpx.InvalidURL) as e:
            raise ats.BoardError(f"{type(e).__name__}: {e}", answered=False, status=429 if limited else None) from e
        if response.status_code != 429:
            return response, body
        if limited:
            raise Stopped(f"{host} answered 429 (too many requests) twice in a row")
        wait = retry_after(response, platform)
        if wait > platform.MAX_WAIT:
            raise Stopped(f"{host} answered 429 asking a wait of {wait:g}s, over {platform.MAX_WAIT}s")
        limited = True
        platform.sleep(wait)


def as_json(status: int, body: bytes, what: str):
    """A 200's body as JSON; any other status, or a body that isn't JSON, raises BoardError (§2.3)."""
    if status != 200:
        raise ats.BoardError(f"{what}: HTTP {status}", answered=True, status=status)
    try:
        return json.loads(body)
    except ValueError as e:
        raise ats.BoardError(f"{what}: unexpected response: {e}", answered=True) from e
