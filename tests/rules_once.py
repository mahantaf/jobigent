"""What the review's, the tailor's and the page rules' tests ask over and over of the same text, worked out once in a
test process (issue 1562). A module's fixture:

    pytest_plugins = ("tests.rules_once",)
    pytestmark = pytest.mark.usefixtures("rules_once")

Kept under it, each under everything it was asked with, so a changed text, bank, page or model is still read for real:

- five functions of what they are handed alone: `clarity.quantities`, `clarity.prose_runs`, `ledger.tech_pattern`,
  `ledger.plain` and `ledger.check_bullet`;
- what other packages give the code for the same thing: pydantic's JSON schema of a reply model, and pypdf's reader of a
  PDF's bytes;
- the copy of a parsed policy or claims file that `llm.file_policy` and `review_inputs.read_claims` hand each caller,
  unpickled instead of walked: still each caller's own;
- a prompt's or a fixture policy's text, read again only once the file's size or times change.

Every other line of the code under test runs as it does without it. The session's fixture runs the five functions as it
is set up, and what they call, so the test map gives them to every test under it, and a kept text is still reported as opened (`sys.audit`),
so the map gives a test each file it read. PYTEST_DONT_REWRITE: modules import it before pytest takes it as a plugin."""

import functools
import hashlib
import io
import pickle
import sys
from pathlib import Path

import pydantic
import pytest
from pypdf.generic import ContentStream, NameObject

from jobagent import llm
from jobagent.verify import clarity, ledger, pdf, review_inputs

ROOT = Path(__file__).resolve().parents[1]
KEPT_FOLDERS = tuple(f"{ROOT / folder}/" for folder in ("src/jobagent/prompts", "tests/fixtures"))   # no test writes in either


def read_past(function):
    """`function`, a stand-in that opens a file, unseen by the test map: the map names the code that opened a file by the
    frames above the open, out to the first in a file under tests/ (tests/coverage_map.py, `stack`), so this one's code
    names no file of the repository's."""
    function.__code__ = function.__code__.replace(co_filename=f"<tests.rules_once.{function.__name__}>")
    return function


def quantities_once(real):
    kept = {}

    def quantities(body, tech=()):
        key = body, tuple(sorted(tech, key=len, reverse=True))   # the order the function blanks them in
        if key not in kept:
            kept[key] = real(body, tech)
        return list(kept[key])

    return quantities


def bullet_once(real):
    """ledger.check_bullet by the bullet, its projects as they stand and every option; each caller's list is its own."""
    kept = {}

    def check_bullet(bid, text, backers, *, all_tech, **options):
        key = bid, text, pickle.dumps((backers, options), pickle.HIGHEST_PROTOCOL), frozenset(all_tech)
        if key not in kept:
            kept[key] = real(bid, text, backers, all_tech=all_tech, **options)
        return list(kept[key])

    return check_bullet


def runs_once(real):
    kept = functools.lru_cache(maxsize=None)(real)
    return lambda text: set(kept(text))


class Parsed(dict):
    """A parsed file whose deep copy is unpickled from its first pickle: a plain dict, the caller's own."""

    def __deepcopy__(self, memo):
        if not hasattr(self, "pickled"):
            self.pickled = pickle.dumps(dict(self), pickle.HIGHEST_PROTOCOL)
        return pickle.loads(self.pickled)


def parsed(got):
    return Parsed(got) if type(got) is dict else got


class Policies(dict):
    """llm._PARSED, the parse file_policy keeps and only ever hands out copied."""

    def __setitem__(self, text, got):
        super().__setitem__(text, parsed(got))


def schema_once(real):
    """BaseModel.model_json_schema, by the model's class and its arguments; each caller's schema is its own."""
    kept = {}

    def model_json_schema(cls, *args, **kwargs):
        key = cls, args, tuple(sorted(kwargs.items()))
        if key not in kept:
            kept[key] = pickle.dumps(real(cls, *args, **kwargs), pickle.HIGHEST_PROTOCOL)
        return pickle.loads(kept[key])

    return classmethod(model_json_schema)


def reader_once(real):
    """pypdf's PdfReader by the file's bytes: the text, the baselines and the links of one page are read from one
    parse, its pages' contents parsed too, which pypdf would parse again for each. The last few only: a reader holds its
    whole file."""
    @functools.lru_cache(maxsize=4)
    def of(digest, data):
        got = real(io.BytesIO(data))
        for page in got.pages:
            if page.get("/Contents") is not None:
                page[NameObject("/Contents")] = ContentStream(page["/Contents"].get_object(), got, "bytes")   # as it does
        return got

    def reader(path):
        data = Path(path).read_bytes()
        return of(hashlib.sha256(data).digest(), data)

    return read_past(reader)


def read_text_once(real):
    kept = {}

    def read_text(self, *args, **kwargs):
        name = str(self)
        if not name.startswith(KEPT_FOLDERS):
            return real(self, *args, **kwargs)
        stat = self.stat()
        key = name, args, tuple(sorted(kwargs.items()))
        stamp = stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino
        if key in kept and kept[key][0] == stamp:
            sys.audit("open", name, "r", 0)
            return kept[key][1]
        text = real(self, *args, **kwargs)
        kept[key] = stamp, text
        return text

    return read_past(read_text)


@pytest.fixture(scope="session")
def rules_kept():
    """(owner, name, stand-in) for each, the five functions run here for the test map, with every function they call."""
    quantities = quantities_once(clarity.quantities)
    tech_pattern, plain = functools.lru_cache(maxsize=None)(ledger.tech_pattern), functools.lru_cache(maxsize=None)(ledger.plain)
    runs, check_bullet = runs_once(clarity.prose_runs), bullet_once(ledger.check_bullet)
    quantities("Cut 3 Kafka jobs to 2", ("Kafka",))
    tech_pattern("Kafka")
    plain(r"\textbf{Kafka}")
    runs("Cut the jobs that wait on a queue to none")
    project = {"id": "queue", "audience": "page", "tech": ["Kafka"], "never_say": ["real-time", "led"], "period": "2020",
               "facts": [{"id": "Q1", "text": "Cut 3 jobs to 2 (Robin, Nov 9).", "value": "3", "audience": "page",
                          "derived": [{"value": "1", "from": "3 - 2"}]}]}
    for generated in (False, True):
        assert check_bullet("Q1", "Led 3 Rust jobs", [project], all_tech={"Kafka", "Rust"}, held_bullet=False,
                            generated=generated) == ledger.check_bullet("Q1", "Led 3 Rust jobs", [project],
                                                                        all_tech={"Kafka", "Rust"}, held_bullet=False,
                                                                        generated=generated)
    schema = schema_once(pydantic.BaseModel.model_json_schema.__func__)
    return ((clarity, "quantities", quantities), (ledger, "tech_pattern", tech_pattern), (ledger, "plain", plain),
            (clarity, "prose_runs", runs), (ledger, "check_bullet", check_bullet),
            (pydantic.BaseModel, "model_json_schema", schema), (pdf, "PdfReader", reader_once(pdf.PdfReader)),
            (llm, "_PARSED", Policies()), (review_inputs, "load_yaml", lambda text, real=review_inputs.load_yaml: parsed(real(text))),
            (Path, "read_text", read_text_once(Path.read_text)))


@pytest.fixture(scope="module")
def rules_once(rules_kept):
    with pytest.MonkeyPatch.context() as mp:
        for owner, name, stand_in in rules_kept:
            mp.setattr(owner, name, stand_in)
        yield
