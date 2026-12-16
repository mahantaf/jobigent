"""
The review's fixed suite, the frozen pairs Robin labels, his labels, and the
separation the suite is measured by. Implements docs/architecture.md §2.6
("Calibration", build 7.1).

The suite is a few pages, each run many times after any rubric or model change
(the Nov 3 research's first change): the full page, the weakened page, and
known-bad variants of the full page, each built here from real bank text by one
planted change: a required item nothing on the page proves, one number tripled,
and a role's end date moved so it overlaps the next role. What the suite tracks
is separation: how far the known-good page's mean sits from the known-bad pages'
means, in units of the review's own run-to-run SD.

The frozen pairs are the 38 page-posting pairs exactly as Robin labelled them:
each page's .tex and PDF, the posting's text and the requirement list he
labelled against, every file under its SHA-256, so an edit to a variant or the
bank can never change a labelled page unnoticed.

Functions over files: nothing here calls a model, and only freeze() reads a
database: a sqlite3 .backup copy of the live database, opened read-only, never
either checkout's own data/pipeline.db (CLAUDE.md).
"""

import hashlib
import json
import math
import re
import shutil
import statistics
import subprocess
from pathlib import Path

from jobagent.verify import review_score

PAGE_FIELDS = ("skim_view", "resume_text", "page_bullets")   # the page as the review reads it: where a planted change goes
KINDS = ("good", "weak", "bad")                      # a suite page's kind: separation is good against bad (§2.6)
PLANTS = ("add_requirement", "replace")              # the one change a variant plants in its base


# ---------------------------------------------------------------- the suite


def spaced(text: str) -> re.Pattern:
    """`text` as a pattern any run of whitespace matches between its words: the PDF's text spaces words out."""
    return re.compile(r"\s+".join(re.escape(word) for word in text.split()))


def plant(base: dict, change: dict) -> dict:
    """The base page {fields, items} with one change planted (§2.6):

    add_requirement  {text, section, after}: the item joins the posting's list after its last item of that
                     section, and its text the posting's own requirements, as a line of its own after
                     `after`, the posting's words for its last item of that section, found once
    replace          {old, new}: `old`, words matched across any spacing, becomes `new` in each page field
                     that holds it, at most once in each and at least once in all

    ValueError when the change can't be planted as one change."""
    (kind,) = change.keys() if len(change) == 1 else (None,)
    if kind not in PLANTS:
        raise ValueError(f"a variant plants exactly one of {', '.join(PLANTS)}: {sorted(change)}")
    fields, items = dict(base["fields"]), list(base["items"])
    spec = change[kind]
    if kind == "add_requirement":
        if spec.get("section") not in ("required", "preferred") or not spec.get("text", "").strip() or not spec.get("after", "").strip():
            raise ValueError(f"add_requirement needs a text, an after and a section: {spec}")
        if fields["jd"].count(spec["after"]) != 1:
            raise ValueError(f"add_requirement's after is in the posting {fields['jd'].count(spec['after'])} times, not once")
        last = max((i for i, item in enumerate(items) if item["section"] == spec["section"]), default=len(items) - 1)
        items.insert(last + 1, {"text": spec["text"], "section": spec["section"]})
        end = fields["jd"].index(spec["after"]) + len(spec["after"])
        fields["jd"] = f"{fields['jd'][:end]}\n\n{spec['text']}{fields['jd'][end:]}"
        return {"fields": fields, "items": items}
    pattern, found = spaced(spec["old"]), 0
    for name in PAGE_FIELDS:
        count = len(pattern.findall(fields.get(name, "")))
        if count > 1:
            raise ValueError(f"{spec['old']!r} is in {name} {count} times: the change must name one place")
        if count:
            fields[name] = pattern.sub(spec["new"], fields[name])
            found += 1
    if not found:
        raise ValueError(f"{spec['old']!r} is on no page field")
    return {"fields": fields, "items": items}


def load_suite(path: str | Path) -> list[dict]:
    """The suite's pages, in order, each {name, kind, gate, base, plant, names, latex, title, fields, items}: a base
    as frozen, or a variant planted from its base; `names` what a planted item names, `latex` the bank
    snapshot the pages print from, and `title` the posting's title (build 7.2), kept out of the prompt's fields. The fields are the recruiter_review prompt's but `requirements`,
    which the run fills from `items` (§2.6)."""
    suite = json.loads(Path(path).read_text(encoding="utf-8"))
    bank = (Path(path).parent / suite["latex"]).resolve()     # the bank the pages print from: their bullets' IDs (§1)
    bases = {name: {"fields": {k: v for k, v in case.items() if k not in ("requirement_items", "title")}, "items": case["requirement_items"],
                    "title": case.get("title")} for name, case in suite["bases"].items()}
    pages, names = [], set()
    for spec in suite["pages"]:
        if spec["name"] in names:
            raise ValueError(f"suite page {spec['name']!r} is listed twice")
        if spec["kind"] not in KINDS:
            raise ValueError(f"suite page {spec['name']!r}: kind {spec['kind']!r}, not one of {', '.join(KINDS)}")
        if (spec["kind"] == "bad") != ("plant" in spec):
            raise ValueError(f"suite page {spec['name']!r}: a bad page is a planted variant, and only a bad page is")
        names.add(spec["name"])
        page = plant(bases[spec["base"]], spec["plant"]) if "plant" in spec else bases[spec["base"]]
        pages.append({"name": spec["name"], "kind": spec["kind"], "gate": spec.get("gate"), "base": spec["base"],
                      "plant": spec.get("plant"), "names": spec.get("names", []), "latex": bank, "title": bases[spec["base"]]["title"],
                      **{k: page[k] for k in ("fields", "items")}})
    if sum(p["kind"] == "good" for p in pages) != 1 or not any(p["kind"] == "bad" for p in pages):
        raise ValueError("a suite needs one good page and a bad one: separation is between them")
    return pages


DIGITS = 2                                           # every mean, SD, gap and separation is rounded to 2 decimals (§2.6)
UNBOUNDED = "unbounded"                              # a positive gap over a pooled SD of 0
UNBOUNDED_BELOW = "-unbounded"                       # a negative gap over a pooled SD of 0
MIN_RUNS = 2                                         # the runs a page needs for an SD, and a pair of pages for a separation


def page_stats(scores: list[float]) -> dict:
    """One page's runs: n, mean and SD (None under two scores) (§2.6)."""
    return {"n": len(scores), "mean": round(statistics.fmean(scores), DIGITS) if scores else None,
            "sd": round(statistics.stdev(scores), DIGITS) if len(scores) >= MIN_RUNS else None}


def pooled_sd(scores: dict[str, list[float]]) -> float | None:
    """sqrt(Σ(n−1)s² / Σ(n−1)) over every page with two runs or more; None with no such page (§2.6)."""
    runs = [s for s in scores.values() if len(s) >= MIN_RUNS]
    if not runs:
        return None
    return math.sqrt(sum((len(s) - 1) * statistics.variance(s) for s in runs) / sum(len(s) - 1 for s in runs))


def ratio(gap: float, pooled: float) -> float | str:
    """A gap over the pooled SD: 0 for no gap, unbounded either way over an SD of 0 (§2.6). Zero, unbounded and
    the sign are read from the gap rounded to 2 decimals, as it is printed, so float noise is never a gap."""
    gap = round(gap, DIGITS)
    if gap == 0:
        return 0.0
    if round(pooled, DIGITS) == 0:                   # an SD that prints as 0.00 is no spread
        return UNBOUNDED if gap > 0 else UNBOUNDED_BELOW
    return round(gap / pooled, DIGITS)


def rank(value: float | str) -> float:
    return math.inf if value == UNBOUNDED else -math.inf if value == UNBOUNDED_BELOW else value


def separation(scores: dict[str, list[float]], kinds: dict[str, str]) -> dict:
    """The suite's measure (§2.6), with the one good page `good`:

    gaps         the good page's mean less each other page's, for every page with a score; always given
    pooled_sd    over every page with two runs or more (pooled_sd), None with none
    separations  for each bad page, its gap over the pooled SD, only when the good page and it each have two
                 runs or more: 0 for no gap, "unbounded" (or "-unbounded") over an SD of 0, else None
    headline     the smallest of the separations given, None when none is
    said         the headline in words, or why there is none

    A weak page's gap is printed beside the others and is never one of the bad pages'."""
    (good,) = [n for n, k in kinds.items() if k == "good"]
    means = {n: statistics.fmean(s) for n, s in scores.items() if s}
    pooled = pooled_sd(scores)
    gaps = {n: round(means[good] - means[n], DIGITS) for n in kinds if n != good and n in means and good in means}
    separations = {}
    for name, kind in kinds.items():
        if kind != "bad":
            continue
        enough = pooled is not None and len(scores.get(good, [])) >= MIN_RUNS and len(scores.get(name, [])) >= MIN_RUNS
        separations[name] = ratio(means[good] - means[name], pooled) if enough else None
    given = [v for v in separations.values() if v is not None]
    headline = min(given, key=rank) if given else None
    if headline is not None:
        said = f"separation {headline}, the smallest of the bad pages'"
    elif pooled is None:
        said = "one run per page: no SD and no separation"
    else:
        said = f"no separation: {good} and no bad page have two runs each"
    return {"good": good, "pooled_sd": round(pooled, DIGITS) if pooled is not None else None, "gaps": gaps,
            "separations": separations, "headline": headline, "said": said}


# ---------------------------------------------------------------- the frozen pairs


def sha(path: str | Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


PAIR_FILES = ("tex", "pdf", "jd", "requirements")    # what each frozen pair names, each under its SHA-256


def load_pairs(folder: str | Path) -> list[dict]:
    """The frozen pairs of folder/manifest.json, each with its files as paths under `folder`, after
    checking every file against its SHA-256 and every shared bank snapshot against its own. ValueError
    on a changed or missing file: a labelled page is never read in a form Robin didn't label (§2.6)."""
    folder = Path(folder)
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    for name, files in manifest["latex"].items():
        for file, digest in files.items():
            path = folder / "latex" / name / file
            if not path.is_file() or sha(path) != digest:
                raise ValueError(f"frozen bank file latex/{name}/{file} changed or is missing")
    pairs, seen = [], set()
    for pair in manifest["pairs"]:
        if pair["id"] in seen:
            raise ValueError(f"pair {pair['id']} is frozen twice")
        seen.add(pair["id"])
        if pair["latex"] not in manifest["latex"]:
            raise ValueError(f"pair {pair['id']} names an unfrozen bank, {pair['latex']}")
        out = {**pair, "latex": folder / "latex" / pair["latex"]}
        for key in PAIR_FILES:
            path = folder / pair[key]
            if not path.is_file() or sha(path) != pair["sha256"][key]:
                raise ValueError(f"pair {pair['id']}: its {key}, {pair[key]}, changed or is missing")
            out[key] = path
        out["requirements"] = json.loads(out["requirements"].read_text(encoding="utf-8"))
        ids = [r["id"] for r in out["requirements"]]
        if ids != [f"R{i}" for i in range(1, len(ids) + 1)]:
            raise ValueError(f"pair {pair['id']}: requirement ids {ids} are not R1, R2, ... in order")
        pairs.append(out)
    return pairs


def pair_items(pair: dict) -> list[dict]:
    """The pair's requirement list as the review reads it, {text, section} in the labelled order, so R1 is his R1 (§2.6)."""
    return [{"id": r["id"], "text": r["text"], "section": r["section"]} for r in pair["requirements"]]


VERSION_COMMIT = "53f4166"                           # the commit Robin's labelling page shows the version pages at
TAILORED_COMMIT = "8200eed"                          # the last change to bullets.tex before the tailored pages compiled, 2026-11-03 23:56
BANK_FILES = {"bullets.tex": "config/latex/bullets.tex", "resume-common.sty": "config/latex/resume-common.sty",
              "cv-rules.md": "config/latex/cv-rules.md", "claims.yaml": "config/claims.yaml"}


def git_show(root: Path, commit: str, path: str) -> bytes:
    return subprocess.run(["git", "-C", str(root), "show", f"{commit}:{path}"], capture_output=True, check=True, timeout=60).stdout


def snapshot(root: Path, out: Path, commit: str, extra: list[str]) -> dict:
    """The bank at `commit`, and `extra` (variant files), under out/latex/<commit>/; {file: sha256}."""
    folder = out / "latex" / commit
    folder.mkdir(parents=True, exist_ok=True)
    files = {**BANK_FILES, **{Path(p).name: p for p in extra}}
    for name, source in files.items():
        (folder / name).write_bytes(git_show(root, commit, source))
    return {name: sha(folder / name) for name in sorted(files)}


def freeze(labels: Path, db_copy: Path, out: Path, labels_out: Path, root: Path) -> int:
    """Write the frozen pairs under `out`, once, and copy bank.json and pairs.json to `labels_out`; how many pairs (§2.6):

    - the version pages: each variant's .tex and PDF at VERSION_COMMIT, read with git show, with the bank
      they print from at that commit;
    - the tailored pages: copies of their files, never moved or changed, with the bank at TAILORED_COMMIT;
    - each posting's text from `db_copy`, a sqlite3 .backup copy of the live database, opened read-only;
    - each pair's requirement list as labelled, from pairs.json, in its order, a file of its own.

    Every file is listed under its SHA-256 in out/manifest.json, which load_pairs checks. ValueError, before
    anything is written, for an `out` that exists or a `db_copy` that is either checkout's own database."""
    from jobagent import bench, db                   # on use: a verify module never loads the database at import
    if out.exists():
        raise ValueError(f"{out} exists: the pairs are frozen once")
    if refused := bench._place_refusal(db_copy):
        raise ValueError(refused)
    if not Path(db_copy).is_file():
        raise ValueError(f"no database at {db_copy}: pass a sqlite3 .backup copy of the live database")
    pairs = json.loads((labels / "pairs.json").read_text(encoding="utf-8"))
    live = db.read_only(db_copy)
    try:
        version = live.execute("PRAGMA user_version").fetchone()[0]
        if version > len(db.MIGRATIONS):             # older is fine: only posting.jd_text is read, there since migration 1
            raise ValueError(f"{db_copy} is at user_version {version}, newer than this code's {len(db.MIGRATIONS)}")
        texts = {}
        for pair in pairs:
            row = live.execute("SELECT jd_text FROM posting WHERE id = ?", (pair["posting"]["id"],)).fetchone()
            if not row or not (row[0] or "").strip():
                raise ValueError(f"posting {pair['posting']['id']} has no text in {db_copy}")
            texts[pair["posting"]["id"]] = row[0]
    finally:
        live.close()
    for folder in ("pages", "jds", "requirements"):
        (out / folder).mkdir(parents=True)
    variants = sorted({Path(p["pdf"]).stem for p in pairs if p["kind"] == "version"})
    latex = {VERSION_COMMIT: snapshot(root, out, VERSION_COMMIT, [f"config/latex/{v}{ext}" for v in variants for ext in (".tex", ".pdf")]),
             TAILORED_COMMIT: snapshot(root, out, TAILORED_COMMIT, [])}
    frozen = []
    for pair in sorted(pairs, key=lambda p: p["order"]):
        posting = pair["posting"]
        jd_path, req_path = out / "jds" / f"{posting['id']}.txt", out / "requirements" / f"{pair['id']}.json"
        jd_path.write_text(texts[posting["id"]], encoding="utf-8")
        req_path.write_text(json.dumps(posting["requirements"], ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        if pair["kind"] == "tailored":
            source, commit = Path(pair["pdf"]).expanduser(), TAILORED_COMMIT
            tex, pdf = out / "pages" / f"{pair['id']}.tex", out / "pages" / f"{pair['id']}.pdf"
            shutil.copyfile(source.with_suffix(".tex"), tex)     # a copy: the live files are never moved or changed
            shutil.copyfile(source, pdf)
        else:
            commit, stem = VERSION_COMMIT, Path(pair["pdf"]).stem
            tex, pdf = out / "latex" / commit / f"{stem}.tex", out / "latex" / commit / f"{stem}.pdf"
        files = {"tex": tex, "pdf": pdf, "jd": jd_path, "requirements": req_path}
        frozen.append({"id": pair["id"], "kind": pair["kind"], "posting_id": posting["id"], "company": posting["company"],
                       "title": posting["title"], "letter": pair["variant"], "latex": commit,
                       **{k: str(v.relative_to(out)) for k, v in files.items()}, "requirements_from": pair["requirements_from"],
                       "sha256": {k: sha(v) for k, v in files.items()}})
    manifest = {"about": "Frozen by tools/freeze_review_pairs.py (docs/architecture.md §2.6, Calibration; build 7.1).",
                "latex": latex, "pairs": frozen}
    (out / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    labels_out.mkdir(parents=True, exist_ok=True)
    for name in ("bank.json", "pairs.json"):
        shutil.copyfile(labels / name, labels_out / name)
    return len(frozen)


# ---------------------------------------------------------------- Robin's labels


BANK_LABELS = {"outcome": ("yes", "no", "na"), "clear": ("yes", "no"), "doubt": ("yes", "no")}
STATUSES = ("shown", "named", "missing")             # a requirement shown by a bullet, only named, or missing
LEVEL_LABELS = ("below", "fits", "above")
VERDICTS = ("send", "revise", "park")                # park: not worth sending even after fixes


def label_problems(labels: dict, pairs: list[dict], bank_ids: set[str]) -> list[str]:
    """Every way `labels` departs from the shape labels.json is exported in, as sentences; [] when it holds.
    A bullet or pair not yet labelled is simply absent; one that is labelled carries every field (§2.6), a pair's level
    and verdict null and its roles empty while Robin is still labelling it:

    bank   {bullet id: {outcome: yes|no|na, clear: yes|no, doubt: yes|no, note}}
    pairs  {pair id: {requirements: {R1: {status: shown|named|missing, bullets: [bank id], together?: true}}, every R
                      of its list, level: below|fits|above|null, roles: {role header: yes|no}, verdict: send|revise|park|null,
                      note}}

    Only a shown requirement names bullets, and it may name none yet; `together`, when given, is true or false, true
    only when the combination of two or more bullets proves it. A verdict of park means not worth sending even after
    fixes."""
    problems = []
    if set(labels) != {"bank", "pairs"}:
        problems.append(f"labels hold {sorted(labels)}, not bank and pairs")
    for bid, label in (labels.get("bank") or {}).items():
        if bid not in bank_ids:
            problems.append(f"bank label for {bid}, which the bank doesn't hold")
            continue
        if set(label) != {*BANK_LABELS, "note"}:
            problems.append(f"{bid}: fields {sorted(label)}, not {sorted({*BANK_LABELS, 'note'})}")
            continue
        problems += [f"{bid}: {field} {label[field]!r}, not one of {', '.join(allowed)}"
                     for field, allowed in BANK_LABELS.items() if label[field] not in allowed]
        if not isinstance(label["note"], str):
            problems.append(f"{bid}: note is not text")
    by_id = {p["id"]: p for p in pairs}
    for pid, label in (labels.get("pairs") or {}).items():
        if pid not in by_id:
            problems.append(f"pair label for {pid}, which is not a frozen pair")
            continue
        if set(label) != {"requirements", "level", "roles", "verdict", "note"}:
            problems.append(f"{pid}: fields {sorted(label)}, not level, note, requirements, roles and verdict")
            continue
        wanted = [r["id"] for r in by_id[pid]["requirements"]]
        if sorted(label["requirements"]) != sorted(wanted):
            problems.append(f"{pid}: requirements {sorted(label['requirements'])}, not its list's {wanted}")
        for rid, req in label["requirements"].items():
            if not isinstance(req, dict) or req.get("status") not in STATUSES or not isinstance(req.get("bullets"), list) \
                    or set(req) - {"status", "bullets", "together"}:
                problems.append(f"{pid} {rid}: {req!r} is not {{status: shown|named|missing, bullets: [...], together?}}")
            elif req["bullets"] and req["status"] != "shown":
                problems.append(f"{pid} {rid}: only a shown requirement names bullets")
            elif "together" in req and (not isinstance(req["together"], bool) or (req["together"] and len(req["bullets"]) < 2)):
                problems.append(f"{pid} {rid}: together is true or false, true only for two or more bullets")
            elif unknown := [b for b in req["bullets"] if b not in bank_ids]:
                problems.append(f"{pid} {rid}: bullets {unknown} are not in the bank")
        if label["level"] is not None and label["level"] not in LEVEL_LABELS:
            problems.append(f"{pid}: level {label['level']!r}, not one of {', '.join(LEVEL_LABELS)}")
        if not isinstance(label["roles"], dict) or any(v not in ("yes", "no") for v in label["roles"].values()):
            problems.append(f"{pid}: roles must map each role to yes or no")
        if label["verdict"] is not None and label["verdict"] not in VERDICTS:
            problems.append(f"{pid}: verdict {label['verdict']!r}, not one of {', '.join(VERDICTS)}")
        if not isinstance(label["note"], str):
            problems.append(f"{pid}: note is not text")
    return problems


def load_labels(path: str | Path, pairs: list[dict], bank_ids: set[str]) -> dict:
    """labels.json, or ValueError naming every way it departs from its shape (§2.6)."""
    labels = json.loads(Path(path).read_text(encoding="utf-8"))
    if problems := label_problems(labels, pairs, bank_ids):
        raise ValueError(f"{path}: " + "; ".join(problems))
    return labels


# ---------------------------------------------------------------- the pairs' lists against the key (build 7.5)


def append_plan(lists: dict, key: dict) -> dict:
    """Each labelled pair's list brought to the confirmed key (§2.6, build 7.5): {pair: {posting, corrected: [{id, from, to}],
    appended: [{id, text, section}]}}. `lists` is {pair: {posting, requirements}}; `key` the key by posting id. An item
    already listed keeps its ID, its section corrected in place where the key says otherwise; a key item no list holds is
    appended under the next free ID, R(n+1) on, so every label he made keeps its ID. Items match by the text the review
    reads (review_score.item_text) or by the item's own text without its lead-in, exactly, spacing and case aside, so an
    old sub-item saved without its lead-in is never appended a second time."""
    out = {}
    for pair, entry in lists.items():
        items = key.get(str(entry["posting"]))
        if items is None:
            continue
        have = {review_score.strict(r["text"]): r for r in entry["requirements"]}   # an old sub-item may lack its lead-in
        nxt = max((int(r["id"][1:]) for r in entry["requirements"]), default=0) + 1
        corrected, appended = [], []
        for item in items:
            text = review_score.item_text(item)
            found = have.get(review_score.strict(text)) or have.get(review_score.strict(item["text"]))
            if found is not None:
                if found["section"] != item["section"]:
                    corrected.append({"id": found["id"], "from": found["section"], "to": item["section"], "text": found["text"]})
                continue
            appended.append({"id": f"R{nxt}", "text": text, "section": item["section"]})
            nxt += 1
        if corrected or appended:
            out[pair] = {"posting": entry["posting"], "corrected": corrected, "appended": appended}
    return out


def apply_append(pairs_dir: Path, pairs_json: Path, plan: dict) -> None:
    """The plan written: each pair's requirements.json (corrections in place, new items appended), its SHA-256 in the
    manifest, and its list in pairs.json, the labelling page's copy, so the two stay one list (check_requirements)."""
    pairs_dir = Path(pairs_dir)
    manifest = json.loads((pairs_dir / "manifest.json").read_text(encoding="utf-8"))
    shown = json.loads(Path(pairs_json).read_text(encoding="utf-8"))
    for entry in manifest["pairs"]:
        change = plan.get(entry["id"])
        if not change:
            continue
        path = pairs_dir / entry["requirements"]
        items = json.loads(path.read_text(encoding="utf-8"))
        fixes = {c["id"]: c["to"] for c in change["corrected"]}
        items = [{**r, "section": fixes.get(r["id"], r["section"])} for r in items] + change["appended"]
        path.write_text(json.dumps(items, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        entry["sha256"]["requirements"] = sha(path)
        for p in shown:
            if p["id"] == entry["id"]:
                p["posting"]["requirements"] = items
    (pairs_dir / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    Path(pairs_json).write_text(json.dumps(shown, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def new_items_page(plan: dict, printed: dict) -> tuple[str, dict]:
    """(new-items.md, new-items.json): only the new items, page by page, each beside the page's printed bullets, for Robin to
    label as he labelled the rest (status shown, named or missing, and the bullets that prove it); the JSON his answers
    go in, every status empty."""
    lines, blank = ["# New requirement items to label", "",
                    "For each item, set its status in new-items.json to shown, named or missing, and list the bullets that prove it.", ""], {}
    for pair, change in plan.items():
        if not change["appended"]:
            continue
        lines += [f"## {pair}", "", "New items:"] + [f"- {r['id']} [{r['section']}] {r['text']}" for r in change["appended"]]
        lines += ["", "The page's bullets:"] + [f"- {b}" for b in printed.get(pair, [])] + [""]
        blank[pair] = {r["id"]: {"status": None, "bullets": []} for r in change["appended"]}
    return "\n".join(lines) + "\n", blank


def merge_new_labels(labels: dict, answers: dict) -> dict:
    """labels.json with his answers for the new items. ValueError naming every item left unanswered or answered with a
    status other than shown, named or missing."""
    bad = [f"{pair} {rid}" for pair, items in answers.items() for rid, a in items.items() if a.get("status") not in ("shown", "named", "missing")]
    if bad:
        raise ValueError(f"new items unanswered or with no valid status: {bad}")
    out = json.loads(json.dumps(labels))
    for pair, items in answers.items():
        out["pairs"][pair]["requirements"].update({rid: {"status": a["status"], "bullets": list(a.get("bullets") or [])} for rid, a in items.items()})
    return out
