#!/usr/bin/env python3
"""
pdftext.py: read a compiled PDF the way the checks need it, in pure Python.

    python3 pdftext.py pages cv-c-backend.pdf
    python3 pdftext.py text  cv-c-backend.pdf [--layout]
    python3 pdftext.py links cv-c-backend.pdf

A command-line wrapper around jobagent.verify.pdf (docs/architecture.md §2.6),
where the logic lives since step 8a. It imports jobagent, so run it in the
project's venv.
"""

import argparse
import sys

from jobagent.verify import pdf


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("what", choices=["pages", "text", "links"])
    ap.add_argument("pdf")
    ap.add_argument("--layout", action="store_true")
    a = ap.parse_args()
    if a.what == "pages":
        print(pdf.page_count(a.pdf))
    elif a.what == "text":
        print(pdf.text(a.pdf, layout=a.layout))
    else:
        print("\n".join(link.url for link in pdf.link_runs(a.pdf)))   # a wrapped link once
    return 0


if __name__ == "__main__":
    sys.exit(main())
