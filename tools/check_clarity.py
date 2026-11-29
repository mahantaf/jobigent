#!/usr/bin/env python3
"""
check_clarity.py: would a busy reader from another industry get this bullet
in one read?

    python3 tools/check_clarity.py --ledger examples/candidate/claims.yaml --bank examples/candidate/bullets.tex
    python3 tools/check_clarity.py ... --warn-only        # report, exit 0
    python3 tools/check_clarity.py ... --domain logistics # allow that industry's own terms

A command-line wrapper around jobagent.verify.clarity (the design document,
§2.6, layer 3), which lists the rules and holds them. It imports jobagent, so
run it in the project's venv. The checks of the page layouts ship with the
tailor and are not in this release.
"""
import argparse, pathlib, sys
from jobagent.verify import clarity
from jobagent.yamlio import load_yaml
from jobagent.verify.ledger import load_bank


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ledger", default="claims.yaml")
    ap.add_argument("--bank", default="bullets.tex")
    ap.add_argument("--domain", default="", help="reader's domain, e.g. logistics")
    ap.add_argument("--warn-only", action="store_true")
    a = ap.parse_args()

    ledger = load_yaml(pathlib.Path(a.ledger).read_text(encoding="utf-8"))
    bank = load_bank(a.bank)
    flagged, page_bullets = clarity.check_bank(ledger, bank, a.domain)
    for bid, issues in flagged:
        print(f"{bid:5} " + "; ".join(issues))
    print(f"\n{len(flagged)} of {page_bullets} page bullets flagged")
    for bid, (macro, text) in sorted(bank.items()):
        for warning in clarity.bullet_warnings(text):
            print(f"warning  {bid:5} {warning}")
    return 1 if flagged and not a.warn_only else 0


if __name__ == "__main__":
    sys.exit(main())
