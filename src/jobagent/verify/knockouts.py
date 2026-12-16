"""
Must-have knockouts before tailoring. Implements docs/architecture.md §2.6 ("The review, typed", Knockouts; build 7.6).

A knockout is a posting's hard minimum the record certainly fails, found in code before anything is paid for: the
extracted list's item marks itself a hard minimum (`hard_minimum`, its quote verified in the item, agents/extract.py)
and the record misses it with no doubt. Never a rejection (rule 1): the posting goes back to triaged with its reasons
on `posting.knockout`, flagged in the console, and "Tailor anyway" tailors it with the check skipped (`skip_knockout`).

  education  a degree floor above his highest degree (one in progress counted only where the item allows it)
  clearance  a clearance asked for while his record holds none
  years      overall years short by 3 years or more of a hard minimum (Robin's rule); never a skill's years, which the ledger's
             tech lists undercount

Work authorization stays triage's (rule 1's two hard stops and its flags): no knockout repeats it.
"""

import datetime

from jobagent.verify import record, review_checks

YEARS_SHORT = 36                                     # months short of a hard minimum that knock out: 3 years (Robin, Nov 8)
NO_CLEARANCE = ("", "none", "no")                     # a record clearance that holds none


def knockouts(items: list[dict], *, profile: dict, claims: dict, today: datetime.date | None = None) -> list[dict]:
    """Each knockout of a posting's extracted list against the record: [{id, kind, text, quote, why}], in list order.
    Only an item the extraction marked a hard minimum, its quote verified, can knock out, and only a certain gap does."""
    out = []
    for it in items:
        if not it.get("hard_minimum") or not it.get("minimum_quote"):
            continue
        base = {"id": it.get("id"), "text": it.get("text"), "quote": it["minimum_quote"]}
        floor = it.get("degree_floor")
        if floor in record.DEGREES:
            have = record.highest_degree(profile["degrees"], in_progress=bool(it.get("in_progress_ok")))
            if have < record.DEGREES.index(floor):
                out.append({**base, "kind": "education", "why": f"asks for a {floor} degree as a minimum; the record's highest is "
                                                                 f"{record.DEGREES[have] if have >= 0 else 'none'}"})
                continue
        if it.get("floor_kind") == "clearance" and str(profile.get("clearance") or "").strip().lower() in NO_CLEARANCE:
            out.append({**base, "kind": "clearance", "why": "asks for a security clearance; the record holds none"})
            continue
        if it.get("type") == "years" and not (it.get("years_skill") or "").strip() and "years_skill_unverified" not in (it.get("flags") or []):
            years = [y for y in review_checks.experience_years(it.get("text") or "") if y["unit"] == "year"]
            if years:
                kind = it.get("experience_kind") if it.get("experience_kind") in record.EXPERIENCE_KINDS else "any"
                got = record.record_months(claims, kind, today)
                short = years[0]["low"] * 12 - got["months"]
                if short >= YEARS_SHORT and not got["unread"]:
                    out.append({**base, "kind": "years", "why": f"asks for at least {years[0]['low']} years; the record holds "
                                                                f"{got['months'] // 12} years {got['months'] % 12} months"})
    return out
