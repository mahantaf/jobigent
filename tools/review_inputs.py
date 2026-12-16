#!/usr/bin/env python3
"""
review_inputs.py — build the recruiter review for one résumé and one posting.

    python3 tools/review_inputs.py cv-c-backend jd.txt --requirements items.json > review.txt
    python3 tools/review_inputs.py cv-c-backend jd.txt --part skim

Prints prompts/recruiter_review.md with every field filled, ready to paste
into Claude. A command-line wrapper around jobagent.verify.review_inputs
(docs/architecture.md §2.6, "After the layers"), which builds the fields since
step 8a; the prompt is loaded and filled by llm.py, as the pipeline fills it.
It imports jobagent, so run it in the project's venv.

Needs the compiled PDF beside the .tex (run the build first). The variants
default to the job-agent repo layout; --latex overrides them.
"""
import argparse, json, pathlib, re, sys

from jobagent import llm
from jobagent.verify import review_inputs

HERE = pathlib.Path(__file__).resolve().parent


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("variant", help="e.g. cv-c-backend (no extension)")
    ap.add_argument("jd", help="text file with the posting")
    ap.add_argument("--latex", default=str(HERE.parent / "config" / "latex"))
    ap.add_argument("--rules", default=None, help="cv-rules.md (default: beside the .tex)")
    ap.add_argument("--requirements", help="the posting's list: JSON, [{text, section}, ...]; required for the whole prompt")
    ap.add_argument("--part", choices=["all", "skim", "bank", "traits"], default="all")
    a = ap.parse_args()

    try:
        whole = a.part == "all"                  # a part needs neither the posting nor the PDF
        named = re.search(r"cv-([a-e])-", a.variant)
        if not named:
            raise ValueError(f"{a.variant}: expected a name like cv-c-backend")
        latex = pathlib.Path(a.latex)
        if whole and not a.requirements:
            raise ValueError("the whole prompt needs the posting's list: --requirements items.json")
        items = json.loads(pathlib.Path(a.requirements).read_text()) if whole else []
        fields = review_inputs.fields(named[1].upper(), latex / f"{a.variant}.tex", latex / f"{a.variant}.pdf",
                                      pathlib.Path(a.jd).read_text() if whole else "", latex, a.rules, with_text=whole, requirements=items)
    except (FileNotFoundError, ValueError) as e:
        sys.exit(str(e))
    if a.part != "all":
        print(fields[{"skim": "skim_view", "bank": "bank", "traits": "target_traits"}[a.part]])
        return 0
    _, body = llm.load("recruiter_review")
    print("".join(llm.fill(body, fields)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
