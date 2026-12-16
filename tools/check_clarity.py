#!/usr/bin/env python3
"""
check_clarity.py — would a busy reader from another industry get this bullet
in one read?

    python3 check_clarity.py                 # bullets.tex + claims.yaml + cv-*.tex here
    python3 check_clarity.py --warn-only     # report, exit 0
    python3 check_clarity.py --domain travel # allow travel-industry terms

A command-line wrapper around jobagent.verify.clarity (docs/architecture.md
§2.6, layer 3), which lists the rules and holds them since step 8a. It
imports jobagent, so run it in the project's venv.
"""
import argparse, glob, pathlib, sys
from jobagent.verify import clarity
from jobagent.yamlio import load_yaml
from jobagent.verify.ledger import load_bank


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ledger", default="claims.yaml")
    ap.add_argument("--bank", default="bullets.tex")
    ap.add_argument("--variants", default="cv-*.tex", help="glob of variant files")
    ap.add_argument("--domain", default="", help="reader's domain, e.g. travel")
    ap.add_argument("--warn-only", action="store_true")
    a = ap.parse_args()

    ledger = load_yaml(pathlib.Path(a.ledger).read_text(encoding="utf-8"))
    bank = load_bank(a.bank)
    flagged, page_bullets = clarity.check_bank(ledger, bank, a.domain)
    for bid, issues in flagged:
        print(f"{bid:5} " + "; ".join(issues))
    print(f"\n{len(flagged)} of {page_bullets} page bullets flagged")
    problems = clarity.check_variants(ledger, bank, sorted(glob.glob(a.variants)))
    for p in problems:
        print(p)
    print(f"{len(problems)} variant problem(s)")
    return 1 if (flagged or problems) and not a.warn_only else 0


if __name__ == "__main__":
    sys.exit(main())
