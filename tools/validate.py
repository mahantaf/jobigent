#!/usr/bin/env python3
"""
validate.py — ATS, layout and accuracy assertions for a compiled CV (docs/architecture.md §2.6).

left out of the public code: the working candidate's own material
"""

import argparse
import pathlib
import re
import sys

from jobagent.verify import pdf, review_inputs
from jobagent.verify.ledger import load_bank


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("--pages", type=int, default=pdf.PAGES,
                    help="expected page count (2 for every variant)")
    ap.add_argument("--tex", help="the .tex that compiled, to check the two-page layout against")
    ap.add_argument("--variant", help="A to E; by default the letter after cv- in the .tex's name")
    ap.add_argument("--keywords", nargs="*", default=[],
                    help="terms pulled from the posting that must appear verbatim")
    ap.add_argument("--latex", help="the folder holding bullets.tex and, one up or beside, claims.yaml; the .tex's own by default")
    ap.add_argument("--public", action="store_true", help="the public build of E: its contact line prints no phone")
    args = ap.parse_args()

    try:
        layout, letter, allowed = None, "", ()
        if args.tex:
            tex = pathlib.Path(args.tex)
            m = re.match(r"cv-([a-z])-", tex.name)
            letter = (args.variant or (m[1] if m else "")).upper()
            latex = (pathlib.Path(args.latex) if args.latex else tex.parent).resolve()   # claims.yaml one up from it
            bullets = latex / "bullets.tex"
            if not bullets.is_file():
                raise FileNotFoundError(f"no such file: {bullets}")
            layout = review_inputs.layout_targets(tex.read_text(encoding="utf-8"), bullets.read_text(encoding="utf-8"),
                                                  load_bank(str(bullets)), letter, skills=True)
            try:                                      # L21's own words, wherever it prints (issue 76)
                allowed = review_inputs.founding_allowed(tex.read_text(encoding="utf-8"), latex)
            except FileNotFoundError:                 # no ledger beside the page: the founding rules stay strict
                allowed = ()
        results = pdf.validate(args.pdf, pages=args.pages, keywords=args.keywords, layout=layout,
                               **({"allowed": allowed} if allowed else {}), **({"public": True} if args.public else {}))
        if args.tex and not letter:                   # no letter: the variant's own checks can't be chosen (§2.6)
            results.append(("skip", "anchor role and publications list checks", "no variant: pass --variant A to E"))
    except FileNotFoundError as e:
        print(f"FAIL  {e}")
        return 1
    for status, label, detail in results:
        shown = detail and status != "pass"
        print(f"{status}  {label}" + (f" ({detail})" if shown else ""))
    failures = [label for status, label, _ in results if status == "FAIL"]

    print()
    if failures:
        print(f"FAILED ({len(failures)}): {', '.join(failures)}")
        print("Do not send this PDF.")
        return 1
    print("All checks passed. Safe to send.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
