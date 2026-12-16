#!/usr/bin/env python3
"""
check_ledger.py — is every résumé bullet still backed by claims.yaml?

    python3 check_ledger.py                  # claims.yaml + bullets.tex here
    python3 check_ledger.py --ledger path/claims.yaml --bank path/bullets.tex
    python3 check_ledger.py ... --candidate path/candidate.md
    python3 check_ledger.py ... --tech-report

A command-line wrapper around jobagent.verify.ledger (docs/architecture.md
§2.6, layer 1, and §2.4), which lists the checks and holds them since step
8a. It imports jobagent, so run it in the project's venv.

It also reports the keys of issue 705 (docs/architecture.md §1, §2.6): every
derived figure with the fact it comes from, whose arithmetic check_bank holds;
the projects marked no_figures, whose bullets hold no figure; the facts whose
audience is answer, for answers and letters and never a page; and each fact a
later one supersedes.

With --tech-report it also lists every tech entry that none of its project's
facts names as a whole word, ignoring case. A report, not yet a check: it
never changes the exit code.

Exit 0 clean, 1 on any failure. Run it after editing either file.
"""
import argparse, pathlib, sys
from jobagent.verify import ledger as checks
from jobagent.yamlio import load_yaml


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ledger", default="claims.yaml")
    ap.add_argument("--bank", default="bullets.tex")
    ap.add_argument("--candidate", help="candidate.md, for its 'Not in the inventory' line")
    ap.add_argument("--tech-report", action="store_true", help="list tech entries no fact of their project names (whole words, ignoring case)")
    a = ap.parse_args()

    ledger = load_yaml(pathlib.Path(a.ledger).read_text(encoding="utf-8"))
    bank = checks.load_bank(a.bank)
    projects = ledger["projects"]
    fails = checks.check_bank(ledger, bank, a.bank)
    if a.candidate:
        try:
            fails += checks.check_candidate(ledger, a.candidate)
        except (FileNotFoundError, ValueError) as e:
            sys.exit(str(e))

    print(f"{len(bank)} bullets, {len(projects)} projects, "
          f"{sum(len(p.get('facts', [])) for p in projects)} facts")
    derived = checks.derived_figures(ledger)
    print(f"{len(derived)} derived figures: " + (", ".join(f"{fid} '{say}' ({how})" for _, fid, say, how in derived) or "none"))
    print("no_figures: " + (", ".join(p["id"] for p in checks.no_figures_projects(ledger)) or "none"))
    answers = checks.answer_facts(ledger)
    print(f"{len(answers)} facts for answers and letters only (audience answer): "
          + (", ".join(fid for _, fid in answers) or "none"))
    later = checks.superseded(ledger)
    print("superseded: " + (", ".join(f"{old} by {new}" for old, new in later.items()) or "none"))
    if a.tech_report:
        unmentioned = checks.unmentioned_tech(projects)
        print(f"{len(unmentioned)} tech entries no fact of their project names (report only):")
        print("\n".join(f"  {pid}: {t}" for pid, t in unmentioned))
    if fails:
        print("\n".join("FAIL  " + f for f in fails))
        return 1
    print("Every bullet is backed by the ledger.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
