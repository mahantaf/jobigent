"""
Shared fixtures: a scratch database, fake ATS boards served from recorded
responses through httpx.MockTransport, and llm.py in replay mode with the test
policy. No test touches the network or the API (§2.3, §3): every test runs with
name lookup and socket connects failing the test, and every browser a test
launches sends what it would fetch from outside this machine to a proxy that
refuses it and fails the test, naming the host (issue 1227).
"""

import contextlib
import functools
import hashlib
import itertools
import json
import os
import pickle
import random
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import httpx
import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from jobagent import ats, db, llm  # noqa: E402
from jobagent.agents import tailor, triage  # noqa: E402
from jobagent.verify import pdf  # noqa: E402
from tests import coverage_map  # noqa: E402
from tests.ui.load_retry import pytest_runtest_makereport  # noqa: E402,F401  a page load timed out under load (issue 695)

ATS_FIXTURES = ROOT / "tests" / "fixtures" / "ats"
LLM_FIXTURES = ROOT / "tests" / "fixtures" / "llm"
TEST_POLICY = ROOT / "tests" / "fixtures" / "profile_policy.yaml"
TEST_CANDIDATE = ROOT / "examples" / "candidate" / "candidate.md"
TEST_TAILOR = ROOT / "examples" / "candidate"
# A worker refuses to start without the key (§2.1). Every worker a test starts gets
# this placeholder, over any real key in the shell; its stubbed handlers never send it.
WORKER_ENV = {**os.environ, llm.KEY_ENV: "placeholder-never-sent"}
# The API answers only these, as the console sends them (§5): its own host, and
# Content-Type application/json on every request, bodyless POSTs included.
CLIENT_OPTIONS = {"base_url": "http://127.0.0.1", "headers": {"Content-Type": "application/json"}}


def recorded(ats_name: str, name: str):
    """A recorded board response, parsed."""
    return json.loads((ATS_FIXTURES / ats_name / f"{name}.json").read_text(encoding="utf-8"))


def recorded_text(ats_name: str, name: str) -> str:
    """A recorded response as its raw body, whatever the file's extension."""
    (path,) = (ATS_FIXTURES / ats_name).glob(f"{name}.*")
    return path.read_text(encoding="utf-8")


def board_url(ats_name: str, slug: str) -> str:
    return ats.ADAPTERS[ats_name].BOARD.format(slug=slug)


class Boards:
    """URL -> response. Anything not routed answers 404, like a wrong slug.
    `requests` lists every URL asked for, in order; `sent`, the requests themselves."""

    def __init__(self):
        self.routes, self.requests, self.sent = {}, [], []

    def board(self, ats_name, slug, body=None, *, status=200):
        self.routes[board_url(ats_name, slug)] = (status, body)

    def page(self, url, text, *, status=200):
        self.routes[url] = (status, text)

    def redirect(self, url, to, *, status=302):
        self.routes[url] = (status, {"location": to})

    def down(self, url):
        self.routes[url] = "down"

    def handle(self, request):
        url = str(request.url)
        self.requests.append(url)
        self.sent.append(request)
        route = self.routes.get(url, (404, {"error": "not found"}))
        if route == "down" or self.routes.get("*") == "down":
            raise httpx.ConnectError("network is down", request=request)
        status, body = route
        if 300 <= status < 400:
            return httpx.Response(status, headers={"Location": body["location"]})
        if isinstance(body, str):
            return httpx.Response(status, text=body)
        return httpx.Response(status, json=body)



def needs_checkout_file(path) -> None:
    """A test that reads one of a checkout's own gitignored files, `config/profile.yaml` say, calls this first: on
    Travis (the environment has TRAVIS set), with that file missing, it skips the test, the file named in the reason
    (issue 889; docs/build-guide.md, Test selection); called at a module's top, it skips the module. Anywhere else, or with the file there, it does nothing, so
    nothing but such a test skips on Travis."""
    path = Path(path)
    if os.environ.get("TRAVIS") and not path.exists():
        shown = path.relative_to(ROOT) if path.is_relative_to(ROOT) else path
        pytest.skip(f"on Travis, with no {shown}: a checkout's own file, gitignored (issue 889)",
                    allow_module_level=True)  # a module that reads the file as it is imported skips whole


TEST_WORKERS = Path.home() / ".config" / "jobagent" / "test-workers"   # the server's setup script writes 4 here


TEST_WORKERS_ENV = "JOBAGENT_TEST_WORKERS"   # the runner sets it, 2, on a session started while two builders run (#399)


def pytest_xdist_auto_num_workers(config):
    """-n auto (pyproject.toml) on this machine: JOBAGENT_TEST_WORKERS when it is set, which the runner sets to 2 on a
    session it starts while two builders run (issue 399); else the count in ~/.config/jobagent/test-workers, which only
    the server's setup script writes (4, its cores), else 2, the Mac's two cores. A file, not a shell variable, so every
    shell the server runs, a non-interactive one included, gets the same count; a bad variable or file fails loudly
    (docs/server.md)."""
    text = os.environ.get(TEST_WORKERS_ENV, "").strip()
    where = TEST_WORKERS_ENV
    if not text:
        where = TEST_WORKERS
        try:
            text = TEST_WORKERS.read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            return 2
    if not text.isdigit() or int(text) < 1:
        raise pytest.UsageError(f"{where} must hold a whole number of test workers, not {text[:20]!r}")
    return int(text)

@pytest.fixture
def boards(monkeypatch):
    """Every client the code makes comes from ats.client() itself, on a mock
    transport, so its timeout, User-Agent and redirects are the real ones."""
    fake, real = Boards(), ats.client
    monkeypatch.setattr(ats, "client", lambda: real(transport=httpx.MockTransport(fake.handle)))
    return fake


class Refusal:
    """A proxy on 127.0.0.1 that answers every request with 403 and keeps the host it was asked for (issue 1227): every
    browser a test launches goes through it for anything off this machine, so a page that reaches the network fails at
    once instead of waiting on a connection, and the test that let it fails naming the host. A route a test answers
    (page.route) never reaches it, nor a request to localhost or 127.0.0.1. One per test process, on its own thread."""

    # tests/ui/harness.py's own origin, which every request of its pages is routed to and no name server answers: a
    # request WebKit sends past the page's route (a PDF's, say) goes there, never to the network
    BYPASS = "localhost,127.0.0.1,proof.test"

    def __init__(self):
        self.hosts: list[str] = []
        self.server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.server.bind(("127.0.0.1", 0))
        self.server.listen(64)
        self.port = self.server.getsockname()[1]
        threading.Thread(target=self.serve, name="refusal-proxy", daemon=True).start()

    @property
    def proxy(self) -> dict:
        return {"server": f"http://127.0.0.1:{self.port}", "bypass": self.BYPASS}

    @staticmethod
    def host_of(line: str) -> str:
        """The host a proxy request names: `CONNECT host:443 HTTP/1.1` or `GET http://host/path HTTP/1.1`."""
        parts = line.split()
        if len(parts) < 2:
            return line.strip() or "(an empty request)"
        target = parts[1]
        if "://" in target:
            target = target.split("://", 1)[1]
        return target.split("/", 1)[0]

    def serve(self) -> None:
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            with conn:
                try:
                    conn.settimeout(5)
                    first = conn.recv(4096).decode("latin-1").split("\r\n", 1)[0]
                    if first.strip():                 # Chromium opens spare connections to its proxy and sends nothing
                        self.hosts.append(self.host_of(first))
                    conn.sendall(b"HTTP/1.1 403 Forbidden\r\nContent-Length: 0\r\nConnection: close\r\n\r\n")
                except OSError:
                    pass


REFUSAL: Refusal | None = None


FENCED = "MAP * ~NOTFOUND"   # a launch whose --host-resolver-rules end every other name here fences itself


def refused_launch(real):
    """BrowserType.launch or launch_persistent_context with the refusing proxy, unless the test names its own proxy or
    fences the browser itself, mapping the hosts it serves to this machine and every other name to nothing
    (--host-resolver-rules with MAP * ~NOTFOUND): a proxy would take those hosts from its map."""
    @functools.wraps(real)
    def launch(self, *args, **kwargs):
        fenced = any(str(a).startswith("--host-resolver-rules=") and FENCED in str(a) for a in kwargs.get("args") or ())
        if kwargs.get("proxy") is None and REFUSAL is not None and not fenced:
            kwargs["proxy"] = REFUSAL.proxy
        return real(self, *args, **kwargs)
    return launch


def browser_network_since(seen: int, refusal: Refusal | None = None) -> None:
    """Fails naming each host the refusing proxy was asked for since it had kept `seen` (issue 1227)."""
    refusal = refusal or REFUSAL
    if refusal is not None and len(refusal.hosts) > seen:
        hosts = sorted(set(refusal.hosts[seen:]))
        pytest.fail(f"a test's browser reached the network: {', '.join(hosts)}; answer it with page.route from a "
                    f"recorded fixture", pytrace=False)


@pytest.fixture(autouse=True)
def no_browser_network():
    """A test whose browser asked for anything off this machine fails, naming each host (issue 1227)."""
    seen = len(REFUSAL.hosts) if REFUSAL is not None else 0
    yield
    browser_network_since(seen)


@pytest.fixture(autouse=True)
def no_kept_model_failures():
    """Every test starts with no 429 and no connection error counted (issue 1494): llm keeps both in its module until a
    worker's pause resets them, so a test that raised one would leave a later test's worker loop pausing."""
    llm.connection_failures, llm.rate_limited = 0, False


@pytest.fixture(scope="session", autouse=True)
def offline(tmp_path_factory):
    """Set once per test process, not per test: nine patches on 1,200 tests cost
    more than the tests that change them. A test's own monkeypatch restores these
    values when it ends, so each test still starts from them.

    No network: any test that reaches it fails. pytest.fail raises a
    BaseException, so neither an agent nor the worker can swallow it.

    Replay: recorded model replies under the test policy and the frozen
    candidate block, with no API key set, so nothing can reach the API or read
    config/ (§3).

    A crash folder of its own (issues 1783 to 1785): each Chromium locks its crash reports' settings file as it starts
    and as it ends, by default under the home folder, one file for every browser there. On the lab that folder is on
    NFS, where a browser that finds the lock taken sleeps on it, some past the 180 s a launch may take."""
    def refuse(*args, **kwargs):
        asked = [a for a in args if not isinstance(a, socket.socket)]   # the address, not the socket it was asked of
        pytest.fail(f"a test reached the network: {', '.join(map(repr, asked)) or kwargs}; answer it from a recorded "
                    f"fixture")
    global REFUSAL
    REFUSAL = Refusal()                               # before the patches below: its socket binds, it never connects
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("BREAKPAD_DUMP_LOCATION", str(tmp_path_factory.mktemp("crash-reports")))   # Chromium's name for it
        try:
            from playwright.sync_api._generated import BrowserType
        except ImportError:                           # no browser extra: no browser to fence
            pass
        else:
            mp.setattr(BrowserType, "launch", refused_launch(BrowserType.launch))
            mp.setattr(BrowserType, "launch_persistent_context", refused_launch(BrowserType.launch_persistent_context))
        mp.setattr(socket, "getaddrinfo", refuse)
        mp.setattr(socket, "create_connection", refuse)
        mp.setattr(socket.socket, "connect", refuse)
        mp.setattr(socket.socket, "connect_ex", refuse)
        mp.setattr(llm, "REPLAY_DIR", LLM_FIXTURES)
        mp.setattr(llm, "RECORD_DIR", None)
        mp.setattr(llm, "PROFILE_PATH", TEST_POLICY)
        mp.delenv(llm.KEY_ENV, raising=False)
        mp.delenv(llm.GATEWAY_KEY_ENV, raising=False)   # nor the gateway's: a decision call replays too (issue 233)
        mp.setattr(triage, "FROZEN_BLOCK", TEST_CANDIDATE)
        mp.setattr(tailor, "CONFIG", TEST_TAILOR)    # a tiny ledger and bank: editing config/ breaks no recording
        mp.setattr(pdf, "CHECKS_PATH", TEST_TAILOR / "resume-checks.yaml")
        mp.setattr(tailor, "ONLY_CACHED", True)       # Tectonic is its own process: the socket patches can't stop it fetching
        mp.setattr(tailor, "COMPILE_TIMEOUT", 60)     # a compile that hangs fails in two minutes, saying what it waited on
        from jobagent.agents import apply             # Chromium is its own process too: no page is read unless a test routes it
        mp.setattr(apply, "READ_PAGE", lambda url: pytest.fail(f"a test reached the browser reader: {url}"))
        yield


def run_folder(config, factory) -> Path:
    """The test run's own temporary folder, shared by its processes: pytest's base temporary folder, which under
    xdist is the controller's, each worker's being a folder inside it. A new one each run, so nothing kept there
    outlives the run it was made in."""
    base = factory.getbasetemp()
    return base.parent if hasattr(config, "workerinput") else base


@pytest.fixture(scope="session", autouse=True)
def pdf_reads_by_content(request, tmp_path_factory):
    """pypdf reads each distinct PDF once (issues 108 and 242). verify/pdf.py caches a page's text by its path, size and
    times, so a copy of the same page in another test's folder, as the compile cache hands back, is read again: a
    second or more of pypdf for each plan-page test. Here the read is keyed by the file's bytes, and pypdf gives the
    same text for the same bytes, so every check still sees what the file prints. Each read is also kept on disk, in
    the run's own temporary folder (run_folder), for every later test process of the same run, never in out/ and never
    for another run (issue 268); it is keyed as well by pypdf's version and the source of the two verify/pdf.py
    functions that read, so a change to either reads the file again. A read that raises is not kept."""
    import inspect
    import pypdf
    reads = run_folder(request.config, tmp_path_factory) / "pdf-reads"   # one file per PDF and read
    texts, lines = {}, {}
    real_texts, real_baselines = pdf._page_texts, pdf.baselines
    reader = hashlib.sha256("\0".join((pypdf.__version__, inspect.getsource(real_texts.__wrapped__),
                                        inspect.getsource(real_baselines))).encode()).hexdigest()[:16]

    def digest(path):
        return hashlib.sha256(Path(path).read_bytes()).hexdigest()

    def kept(name, read):
        """The read stored as `name`, else made and stored, written whole or not at all."""
        stored = reads / f"{name}-{reader}.json"
        try:
            return json.loads(stored.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            got = read()
            reads.mkdir(parents=True, exist_ok=True)
            partial = stored.with_name(f".{stored.name}.{os.getpid()}")
            partial.write_text(json.dumps(got), encoding="utf-8")
            partial.replace(stored)
            return got

    def page_texts(path, size, mtime, ctime, layout):
        key = (digest(path), layout)
        if key not in texts:
            texts[key] = tuple(kept(f"{key[0]}-text{'-layout' if layout else ''}",
                                    lambda: list(real_texts.__wrapped__(path, size, mtime, ctime, layout))))
        return texts[key]

    def baselines(path):
        key = digest(path)
        if key not in lines:
            lines[key] = tuple(tuple((y, glyph) for y, glyph in page)
                               for page in kept(f"{key}-baselines", lambda: real_baselines(path)))
        return [list(page) for page in lines[key]]

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(pdf, "_page_texts", page_texts)
        mp.setattr(pdf, "baselines", baselines)
        yield


class ParsedOnce:
    """yaml.load parsing each distinct text once per test process (issue 242). The suite builds a tailor.Corpus about a
    thousand times, fifteen modules among them as they are imported, and each parses claims.yaml, a tenth of a second
    of libyaml, as do the policy and checks reads; the same text under the same loader always gives the same result.
    Each call is handed its own copy, unpickled from the first parse, so no caller can change another's, as before. It
    sits under yaml.load's name, so a test that spies on yaml.load or load_yaml still sees every call and its loader.
    Only text is kept; a stream, or a parse that raises, goes to the real loader each time. In place from
    pytest_configure, before any test module is imported, to pytest_unconfigure."""

    def __init__(self, real):
        self.real, self.parsed = real, {}

    def __call__(self, stream, Loader):
        if not isinstance(stream, str):
            return self.real(stream, Loader=Loader)
        key = (stream, Loader)
        if key not in self.parsed:
            self.parsed[key] = pickle.dumps(self.real(stream, Loader=Loader), pickle.HIGHEST_PROTOCOL)
        return pickle.loads(self.parsed[key])


def pytest_addoption(parser):
    """--map and --select-from: the test map and the tests tools/select_tests.py chose from it (issue 680); --shuffle,
    the run in an order of its seed's (issue 1227)."""
    coverage_map.addoption(parser)
    parser.addoption("--shuffle", dest="shuffle", metavar="SEED", type=int, default=None,
                     help="run the test files in an order shuffled by SEED, and each file's tests in its own, the "
                          "same on every xdist worker: a test that passes only after another fails (issue 1227)")


def shuffled(items: list, seed: int) -> list:
    """`items` in the order the standard library's random gives with `seed`: the files shuffled, then each file's tests
    among themselves, so a file's module fixtures (a browser) are set up once, as in a run in order. The same seed and
    the same tests give the same order on every worker, as xdist requires."""
    rng = random.Random(seed)
    files: dict[str, list] = {}
    for item in items:
        files.setdefault(item.nodeid.split("::", 1)[0], []).append(item)
    names = sorted(files)
    rng.shuffle(names)
    out = []
    for name in names:
        tests = files[name]
        rng.shuffle(tests)
        out += tests
    return out


SLOWEST = ROOT / "tests" / "slowest.txt"              # the slowest tests, each line its seconds and its node id (issue 1490)


def slowest_seconds(path: Path = SLOWEST) -> dict[str, float]:
    """The checked-in list of the slowest tests, {node id: seconds}; {} where there is none, as in a public export that
    leaves it out, and the run keeps its usual order. A line that isn't seconds and a node id raises."""
    if not path.is_file():
        return {}
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if line.strip() and not line.startswith("#")]
    return {nodeid: float(seconds) for seconds, nodeid in (line.split(None, 1) for line in lines)}


def slowest_first(items: list, workers: int, seconds: dict[str, float]) -> list:
    """`items` ordered so that under xdist's worksteal the tests `seconds` names start first (issue 1490). Worksteal
    hands each worker one unbroken run of the list, the lengths worked out here as it works them out, and an idle worker
    takes the end of the longest queue; so slow tests put together at the list's head would all go to one worker.
    Instead each worker's run begins with its share of them: the slowest first, each to the worker with the fewest slow
    seconds so far. The rest follow in the order they came. The same tests, count and list give the same order on every
    worker, as xdist requires."""
    slow = sorted((i for i in items if i.nodeid in seconds), key=lambda i: (-seconds[i.nodeid], i.nodeid))
    if workers < 2 or not slow:
        return list(items)
    rooms, left = [], len(items)
    for k in range(workers):
        rooms.append(left // (workers - k))
        left -= rooms[-1]
    heads, load = [[] for _ in rooms], [0.0] * workers
    for item in slow:
        k = min((k for k in range(workers) if len(heads[k]) < rooms[k]), key=lambda k: (load[k], k))
        heads[k].append(item)
        load[k] += seconds[item.nodeid]
    rest = iter([i for i in items if i.nodeid not in seconds])
    return [item for head, room in zip(heads, rooms) for item in (*head, *itertools.islice(rest, room - len(head)))]


@pytest.hookimpl(trylast=True)
def pytest_collection_modifyitems(config, items):
    seed = config.getoption("shuffle")
    if seed is not None:
        items[:] = shuffled(items, seed)
    elif workers := getattr(config, "workerinput", {}).get("workercount"):   # an xdist worker; one process keeps its order
        items[:] = slowest_first(items, workers, slowest_seconds())


def pytest_report_header(config):
    seed = config.getoption("shuffle")
    return [f"shuffled: --shuffle {seed}, the files and each file's tests in random.Random({seed})'s order"] \
        if seed is not None else []


def pytest_configure(config):
    yaml.load = ParsedOnce(yaml.load)
    coverage_map.configure(config, ROOT)


def pytest_unconfigure(config):
    if isinstance(yaml.load, ParsedOnce):
        yaml.load = yaml.load.real


REPO_DEFAULT_PATH = db.DEFAULT_PATH                  # this checkout's own data/pipeline.db, which no test opens


@pytest.fixture(autouse=True)
def no_checkout_database(request, tmp_path_factory):
    """Every test sees db.DEFAULT_PATH as a path in the run's own temporary folder, one per test, that doesn't exist
    (issue 293): a command given no --db reads the console's settings from its checkout's own database (§7), and a
    test must never read this checkout's, so its results never depend on that file. A test that sets its own path, as
    the scratch checkouts do, keeps it. Nothing is created here: the folder is named, never made."""
    name = hashlib.sha256(request.node.nodeid.encode()).hexdigest()[:16]
    fenced = run_folder(request.config, tmp_path_factory) / "no-checkout" / name / "data" / "pipeline.db"
    db.DEFAULT_PATH = fenced
    try:
        yield fenced
    finally:
        db.DEFAULT_PATH = REPO_DEFAULT_PATH


@pytest.fixture(scope="session", autouse=True)
def scratch_unsynced():
    """Every connection db.connect opens in a test process writes with synchronous OFF (issue 242): every database a
    test opens is a scratch file, which needs no durability, and a sync to disk on each commit, and on each close's
    checkpoint, cost the default run about a tenth of its time. Nothing a test checks reads it; the connection is
    otherwise db.connect's own, and a test that spies on db.connect wraps this one."""
    real = db.connect

    def connect(path=None, *, patient=False):     # db.connect's own signature and defaults: None is db.DEFAULT_PATH when called
        conn = real(path, patient=patient)
        conn.execute("PRAGMA synchronous = OFF")
        return conn

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(db, "connect", functools.wraps(real)(connect))
        yield


@pytest.fixture(scope="session")
def migrated(tmp_path_factory):
    """One database migrated once; each test gets a copy, closed so no -wal is left behind."""
    path = tmp_path_factory.mktemp("template") / "migrated.db"
    c = db.connect(path)
    db.migrate(c)
    c.close()
    return path


SCRATCH_PREFIX = "jobagent-tests-"
SCRATCH_STALE = 3600                                 # a crashed run's directory, removed by the next run after an hour
SCRATCH_MARK = ".jobagent-tests-run"                 # the file a run leaves in its own folder: the sweep removes no other (issue 992)


@pytest.fixture(scope="session")
def scratch():
    """One directory under which every test gets its own, one per test process.
    pytest's tmp_path scans its base directory for each test, which grows with
    the suite, and pytest deletes its oldest kept run, about 4,000 files of
    scratch databases, before a run can end: a second spent waiting. So it
    lives outside pytest's base directory. Each test's own files go when it
    ends (_done_with, issue 1908), and a detached rm removes the rest once
    the session is over (pytest_sessionfinish), unless a test failed: a failed
    test's files stay to be read, as pytest keeps its own. A directory a crashed run left is removed after an hour;
    only a run's own, marked with SCRATCH_MARK, never a build's folder of the same
    prefix (issue 992)."""
    root = Path(tempfile.gettempdir())
    sweep_stale_scratch(root, time.time())
    folder = Path(tempfile.mkdtemp(prefix=SCRATCH_PREFIX, dir=root))
    (folder / SCRATCH_MARK).write_text(f"{os.getpid()}\n")
    _SCRATCH.append(folder)
    return folder, itertools.count()


def sweep_stale_scratch(root: Path, now: float, stale: float = SCRATCH_STALE) -> list[Path]:
    """Removes each test run's folder under `root` unchanged for more than `stale` seconds, a run's that crashed or
    failed. A folder counts as a run's only when it holds SCRATCH_MARK, which the scratch fixture writes in its own:
    a session's `/tmp/jobagent-tests-<issue>` with its saved output, whose folder time doesn't move while a log is
    rewritten in place, is never one, nor is a link or a file (issue 992). Returns what it removes."""
    gone = []
    for old in Path(root).glob(f"{SCRATCH_PREFIX}*"):
        try:
            if (old.is_symlink() or not old.is_dir() or not (old / SCRATCH_MARK).is_file()
                    or now - old.stat().st_mtime <= stale):
                continue
            _remove_later(old)
            gone.append(old)
        except (OSError, ValueError):
            pass
    return gone


def _remove_later(path: Path) -> None:
    """rm -rf, detached, so the run never waits on it. Only a scratch directory:
    a path directly under the temp directory whose name starts with
    SCRATCH_PREFIX; anything else raises before anything runs."""
    path = Path(path)
    resolved = path.resolve()
    if (resolved.parent != Path(tempfile.gettempdir()).resolve() or not resolved.name.startswith(SCRATCH_PREFIX)
            or resolved.name == SCRATCH_PREFIX):
        raise ValueError(f"not a scratch directory, never removed: {path}")
    subprocess.Popen(["rm", "-rf", str(resolved)], start_new_session=True,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


_RMTREE, _UNLINK = shutil.rmtree, os.unlink         # the real ones, whatever a module's or a session's patch still replaces
_SCRATCH: list[Path] = []                            # this process's scratch folder, once a test has asked for it
_FAILED: set[str] = set()                            # the tests that failed in this process: their files stay
_ENDED: dict[str, list[Path]] = {}                   # each test's own files, from its fixtures' teardown to its report


def pytest_runtest_logreport(report):
    """Notes a failure in any phase; at the teardown's report, the test's last, removes its files unless one failed."""
    if report.failed:
        _FAILED.add(report.nodeid)
    if report.when == "teardown":
        paths = _ENDED.pop(report.nodeid, ())
        if report.nodeid not in _FAILED:
            _remove_now(paths)


@pytest.hookimpl(trylast=True)
def pytest_sessionfinish(session):
    """Removes the process's scratch folder unless a test failed. Not in the fixture's own teardown, which runs before
    the last test's teardown is reported: that failure wouldn't be counted yet (issue 2210)."""
    while _SCRATCH:
        folder = _SCRATCH.pop()
        if not session.testsfailed:
            _remove_later(folder)


def _done_with(request, *paths: Path) -> None:
    """Hands over a test's own scratch files as its fixtures end, removed once its teardown is reported, unless it
    failed in any phase, its teardown included (issues 1908 and 2210). Kept until the run's end, one
    database a test came to about 5 GB a whole suite, and a run with one failure left all of it for hours: on Dec 27
    that filled the lab server's disk and stopped every build. A file still in use elsewhere is left to the run's end."""
    _ENDED.setdefault(request.node.nodeid, []).extend(paths)


def _remove_now(paths) -> None:
    for path in paths:
        if path.is_dir() and not path.is_symlink():
            _RMTREE(path, ignore_errors=True)
        else:
            with contextlib.suppress(OSError):
                _UNLINK(path)


@pytest.fixture
def tmp_path(scratch, request):
    """An empty directory of the test's own, as pytest's tmp_path, without the scan, gone when the test passes.
    A file a later test reads is kept beside it, in tmp_path.parent, never in it."""
    folder, numbers = scratch
    path = folder / str(next(numbers))
    path.mkdir()
    yield path
    _done_with(request, path)


@pytest.fixture
def conn(scratch, migrated, request):
    folder, numbers = scratch
    path = folder / f"{next(numbers)}.db"            # the worker's lock sits beside it, so each test has its own
    shutil.copyfile(migrated, path)
    c = db.connect(path)                             # synchronous OFF, as every test connection (scratch_unsynced)
    yield c
    if hasattr(c, "setconfig"):                      # Python 3.12+: no checkpoint on close, the scratch file is discarded
        c.setconfig(sqlite3.SQLITE_DBCONFIG_NO_CKPT_ON_CLOSE, True)
    c.close()
    _done_with(request, *folder.glob(f"{path.name}*"), *folder.glob(f"{path.stem}.*"))   # its -wal, -shm and lock too


def fixed_line_counts(corpus):
    """Line counts with no compile: every bullet two lines, every exemplar its page."""
    return {"bullets": dict.fromkeys(corpus.bank, 2), "variants": dict.fromkeys(corpus.exemplars, 48)}


@pytest.fixture(autouse=True)
def no_measuring(monkeypatch):
    """Tests never compile to measure the bank; the slow test calls measure_lines itself (§2.6)."""
    from jobagent.agents import tailor
    real = tailor.line_counts
    monkeypatch.setattr(tailor, "line_counts", fixed_line_counts)
    return real


@pytest.fixture(autouse=True)
def stand_in_research_read(monkeypatch):
    """Every tailor test's page reads as a research page, Publications and all, as every page printed before Jev's read
    (issue 558), with no call; tests/test_publications_research_558.py reads through the real call, returned here, on Jev's
    replies from an httpx.MockTransport."""
    from jobagent.agents import tailor
    real = tailor.read_research
    monkeypatch.setattr(tailor, "read_research", lambda conn, job_id, posting: {"research": True, "stand_in": True})
    return real


@pytest.fixture(autouse=True)
def stand_in_degree_read(monkeypatch):
    """Every tailor test's posting reads as asking for no master's or doctorate (issue 627), with no call; the issue's own
    tests read through the real call, returned here, on Jev's replies from an httpx.MockTransport."""
    from jobagent.agents import tailor
    real = tailor.read_degree
    monkeypatch.setattr(tailor, "read_degree", lambda conn, job_id, posting: {"asks": False, "stand_in": True})
    return real


@pytest.fixture(autouse=True)
def stand_in_education_first(monkeypatch):
    """conftest's research stand-in reads every page as research, which would print Education first on every test page
    (issue 627): here only the degree read decides, so every other test's page prints Education after its first work
    section; tests/test_education_page_one.py applies the real rule, returned here."""
    from jobagent.agents import tailor
    real = tailor.education_first
    monkeypatch.setattr(tailor, "education_first", lambda reply: "degree" if (reply.get("degree") or {}).get("asks") else None)
    return real


@pytest.fixture(autouse=True)
def stand_in_first_run(monkeypatch):
    """Every bench test's prompts read as answered before (issue 890), so a run goes to every posting it names as it did
    before the first-run rule; tests/test_first_paid_run_890.py reads through the real check, returned here, on scratch
    databases of its own."""
    from jobagent import bench
    real = bench.never_answered
    monkeypatch.setattr(bench, "never_answered", lambda names, path, roots: [])
    return real


@pytest.fixture(scope="session")
def api_client(migrated, tmp_path_factory):
    """One app and TestClient per test process, its lifespan (migrate) run once
    on the template. Building them per test cost more than the tests (§5). It
    serves a stand-in build, so GET /api/alarms holds no `ui_build_missing`
    whether or not this checkout's ui/ is built (§6, issue 405)."""
    from fastapi.testclient import TestClient
    from jobagent import api as api_module
    dist = tmp_path_factory.mktemp("ui-dist")
    (dist / "index.html").write_text("<!doctype html><title>Proof</title>\n", encoding="utf-8")
    (dist / "build.json").write_text('{"build": "000000000000"}\n', encoding="utf-8")
    app = api_module.create_app(migrated, ui_dist=dist)
    with TestClient(app, **CLIENT_OPTIONS) as client:
        yield client


@pytest.fixture
def api(api_client, conn):
    """The API on the test's scratch database. TestClient sends one request at
    a time; the concurrency test drives the app another way."""
    (path,) = [r["file"] for r in conn.execute("PRAGMA database_list") if r["name"] == "main"]
    api_client.app.state.db_path = path
    yield api_client


@pytest.fixture(autouse=True)
def headless_submit(monkeypatch, scratch):
    """No test opens a visible window: nobody is at the screen during a build (§2.7, step 9 part two). The live view's
    sessions go to a scratch folder of the test's own, never the checkout's out/live."""
    from jobagent.agents import apply
    folder, numbers = scratch
    monkeypatch.setattr(apply, "LIVE", folder / f"live-{next(numbers)}")
    monkeypatch.setattr(apply, "SUBMIT_HEADED", False)
    monkeypatch.setattr(apply, "SCREEN_CHECK", lambda: True)    # a Mac's answer, whatever machine runs the tests; the server's own tests say False


# The stand-in name reader (#72, fix round 4): every test reads names from this table, never the API. A token labels as
# a name where NAME_TABLE says so, by (token, sentence) or by the token alone, else as a word; OTHER_NAMES are the names
# written in lowercase the reader returns unlisted when its sentence holds them. tests/test_form_truth.py replays the
# real name_reader call from hand-written replies.
NAME_TABLE = {t: "name" for t in (
    "Cassandra", "Flink", "left out of the public code: the working candidate's own material", "Snowflake", "Kafka", "left out of the public code: the working candidate's own material", "left out of the public code: the working candidate's own material", "Go", "Rust", "Terraform", "left out of the public code: the working candidate's own material",
    "Marlpit", "Pydantic", "Atlas", "Zoekt", "left out of the public code: the working candidate's own material", "Spark", "Kubernetes", "left out of the public code: the working candidate's own material", "Python")}
OTHER_NAMES = ("pandas",)


def stand_in_reading(keys) -> dict:
    """name_reader's reply as the stand-in gives it, in its schema: each listed token labelled, and any OTHER_NAMES."""
    import re
    labels, names = [], []
    for i, (sentence, tokens) in enumerate(keys, 1):
        for token in tokens:
            labels.append({"sentence": i, "token": token,
                           "label": NAME_TABLE.get((token, sentence), NAME_TABLE.get(token, "word"))})
        names += [{"sentence": i, "text": n} for n in OTHER_NAMES if re.search(rf"\b{re.escape(n)}\b", sentence)]
    return {"labels": labels, "names": names}


@pytest.fixture(autouse=True)
def stand_in_name_reader(monkeypatch):
    from jobagent.verify import ledger
    monkeypatch.setattr(tailor, "NAME_CALL", lambda conn, job_id, keys: stand_in_reading(keys))
    monkeypatch.setattr(tailor, "NAME_CACHE", {})
    monkeypatch.setattr(ledger, "FALLBACK_FETCH",
                        lambda todo: tailor.name_answers(stand_in_reading(list(todo)), list(todo))[0])
