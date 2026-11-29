"""
YAML parsed safely, with libyaml's loader where PyYAML has it. Implements the
Configuration row of the design document, §12 (YAML through pyyaml).

It imports nothing else from jobagent, so the verify modules can parse a ledger
without loading anything more.
"""

import yaml


def load_yaml(text: str):
    """YAML text parsed safely: libyaml's loader where PyYAML was built with it,
    several times faster, and the pure-Python one where it wasn't."""
    return yaml.load(text, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
