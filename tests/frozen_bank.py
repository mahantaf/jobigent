"""
The bank, ledger and variants as pages printed them before the bank pass of 2026-11-06: the
53f4166 snapshot the 38 frozen pairs resolve against (tests/fixtures/review/pairs/latex/53f4166),
laid out as a config folder a tailor.Corpus reads. Tests held to a live job's page from before the
pass (8015, 8018, the Vercel case) read their bullets here, as the frozen pairs do (docs/architecture.md
§2.6, Calibration); candidate.md and resume-checks.yaml are today's.
"""

import atexit
import functools
import shutil
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SNAPSHOT = ROOT / "tests" / "fixtures" / "review" / "pairs" / "latex" / "53f4166"


@functools.lru_cache(maxsize=1)
def frozen_config() -> Path:
    """A config folder holding the 53f4166 bank, built once per test process and removed at its exit."""
    base = Path(tempfile.mkdtemp(prefix="jobagent-frozen-bank-"))
    atexit.register(shutil.rmtree, base, True)
    config = base / "config"
    (config / "latex").mkdir(parents=True)
    for f in SNAPSHOT.iterdir():
        shutil.copyfile(f, config / ("claims.yaml" if f.name == "claims.yaml" else f"latex/{f.name}"))
    for name in ("candidate.md", "resume-checks.yaml"):
        shutil.copyfile(ROOT / "config" / name, config / name)
    return config
