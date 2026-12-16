"""
YAML parsed safely, with libyaml's loader where PyYAML has it. Implements the
Configuration row of docs/architecture.md §12 (YAML through pyyaml) for the
files §7 names.

It imports nothing from jobagent, so the verify modules can parse claims.yaml
and resume-checks.yaml without loading the database or the queue. llm keeps
the name: llm.load_yaml is this function.
"""

import yaml


def load_yaml(text: str):
    """YAML text parsed safely: libyaml's loader where PyYAML was built with it,
    several times faster, and the pure-Python one where it wasn't. Both give the
    same result on every file in config/ and tests/fixtures/ (tests/test_llm.py)."""
    return yaml.load(text, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
