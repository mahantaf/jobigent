"""The user's topics file's checks run once for each distinct input in a test process (issue 1560). topics.load checks every
topic and text of config/topics.yaml against the ledger, half a second, and most tests that load it test something else.

`topics_once`, a module's fixture, keeps the answers of topics.problems and of its two costly parts, _topic_ledger (one
topic) and _material_text (one text), each under everything it was asked with: the entry, the ledger, the user's documents, the
inventory, the Jev prompts' options, by content. So a changed entry, ledger, prompt or document is checked for real, and
only what a check already answered is answered from what it said. A check that raises is not kept, and each caller gets
its own list. A test module takes it with

    pytest_plugins = ("tests.topics_once",)
    pytestmark = pytest.mark.usefixtures("topics_once")

`topics_checked`, the session fixture under it, runs the whole check on the real file as it is set up, so the test map
(tests/coverage_map.py) gives every test of those modules the functions the kept answers came from. PYTEST_DONT_REWRITE: modules import it before pytest takes it as a plugin."""

import functools
import pickle

import pytest

from jobagent import llm, topics

def _options() -> list:
    """What the check reads besides its arguments: the two Jev prompts' options, and the names whose digits count for
    nothing."""
    out = [topics.NUMBER_NAMES]
    for prompt in (topics.TOPIC_PROMPT, topics.INTEREST_PROMPT):
        try:
            out.append(list(llm.decision_parts(prompt)[2]))
        except (OSError, ValueError) as e:
            out.append(repr(e))
    return out


# each check kept, and what it reads besides its arguments
KEPT = {"problems": _options, "_topic_ledger": lambda: None, "_material_text": lambda: topics.NUMBER_NAMES}


def once(real, reads):
    """`real`, a check that returns a list, asked once for each distinct input: its arguments and what `reads` gives."""
    kept = {}

    @functools.wraps(real)
    def check(*args, **kwargs):
        key = pickle.dumps((reads(), args, sorted(kwargs.items())), pickle.HIGHEST_PROTOCOL)
        if key not in kept:
            kept[key] = tuple(real(*args, **kwargs))
        return list(kept[key])

    return check


@functools.lru_cache(maxsize=None)
def _file() -> bytes:
    return pickle.dumps(topics.load(), pickle.HIGHEST_PROTOCOL)


def topics_file() -> dict:
    """topics.load() of the real file, for a module that needs it as it is imported: loaded and checked once a test
    process, each caller its own copy."""
    return pickle.loads(_file())


@pytest.fixture(scope="session")
def topics_checked():
    """{name: the check that keeps its answers}, the real file already checked."""
    checks = {name: once(getattr(topics, name), reads) for name, reads in KEPT.items()}
    with pytest.MonkeyPatch.context() as mp:
        for name, check in checks.items():
            mp.setattr(topics, name, check)
        topics.load()
    return checks


@pytest.fixture(scope="module")
def topics_once(topics_checked):
    """This module's tests ask topics.py's checks through `topics_checked`; the real ones are back after its last."""
    with pytest.MonkeyPatch.context() as mp:
        for name, check in topics_checked.items():
            mp.setattr(topics, name, check)
        yield
