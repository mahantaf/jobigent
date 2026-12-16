#!/usr/bin/env python3
"""
score_review.py — turn a recruiter review into a score, a verdict and fixes.

    python3 tools/score_review.py review.json --requirements items.json          # scorecard
    python3 tools/score_review.py review.json --requirements items.json --json   # the score as JSON

review.json is the JSON that prompts/recruiter_review.md returns (paste it
into a file when running the review by hand in a chat).

A command-line wrapper around jobagent.verify.review_score
(docs/architecture.md §2.6, "After the layers"), where the score is computed
since step 8a. It imports jobagent, so run it in the project's venv.
"""
import argparse, json, sys

from jobagent.verify.review_score import WEIGHTS, join_requirements, score


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("review", help="the JSON returned by prompts/recruiter_review.md")
    ap.add_argument("--requirements", help="the posting's list the review was given: JSON, [{text, section}, ...]; required")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    if not a.requirements:                       # the reply's rows name only IDs, so without the list no row counts as required
        sys.exit("the score needs the posting's list: --requirements items.json")
    try:
        reply = join_requirements(json.load(open(a.review)), json.load(open(a.requirements)))
    except ValueError as e:
        sys.exit(str(e))
    s = score(reply)
    if a.json:
        print(json.dumps(s, indent=1))
        return 0
    meaning = {"send": "send it", "revise": "one more tailoring pass with the fixes below",
               "park": "stop and decide yourself: the posting may just be a weak fit"}
    print(f"SCORE {s['score']} / 100  ->  {s['verdict'].upper()} ({meaning[s['verdict']]})\n")
    for k, w in WEIGHTS.items():
        print(f"  {k:10} {s['parts'][k]:5.2f} x {w:2}  = {s['parts'][k] * w:5.1f}")
    print(f"  {'penalties':10} {s['errors']} error(s), {s['doubts']} credibility doubt(s)  = -{s['penalty']}")
    if s["missing"]:
        print("\nRequired, not on the page:\n  - " + "\n  - ".join(s["missing"]))
    if s["skills_only"]:
        print("\nRequired, only in the skills list or summary:\n  - " + "\n  - ".join(s["skills_only"]))
    if s["fixes"]:
        print("\nFixes:")
        for f in s["fixes"]:
            swap = f" with {f['with']}" if f.get("with") else ""
            print(f"  {f.get('rank')}. {f.get('action')} '{f.get('target')}'{swap}: {f.get('serves')}")
    g = s["gut_call"]
    if g:
        print(f"\nGut call (not scored): {g.get('interview')}. {g.get('reason')}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
