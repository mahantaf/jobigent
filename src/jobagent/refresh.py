"""Refreshing unsent pages and their answers: `cli refresh-pages` rebuilds each unsent application's tailored page from
today's bank with no model call, and `cli redraft-answers` queues Draft again on each unsent form with drafts, asking
before it spends (issue 349). Implements docs/architecture.md §2.6 (Refreshing unsent pages) and §5.

Neither runs by itself: no job kind and no schedule. Neither touches a sent application or an archived posting."""

import json
import re
import shutil
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from jobagent import db, jobs, llm
from jobagent.agents import review, tailor, tailor_skills
from jobagent.verify import clarity, ledger, plain, review_inputs

# Robin's bullet review, applied to the pages already in the queue (issue 349): each removed bullet's replacement, by ID,
# and the one removed with none. The old macros are named too, since today's bank no longer defines them.
# J4 retired too (issue 984, Robin, Dec 6): J6 takes its place, and J2's, as on the variants.
SWAPS = {"G3b": "G3", "G3c": "G3", "J2": "J6", "J4": "J6", "L16": "L6b", "L3c": "L3"}
DROPS = ("L11",)
OLD_MACROS = {"bulRecaShort": "G3b", "bulRecaAlly": "G3c", "bulJaFit": "J2", "bulJaJudges": "J4", "bulAgencyApi": "L16",
              "bulDriftwoodLatency": "L3c", "bulBookingRetry": "L11"}
ITEM_LINE = re.compile(r"^([ \t]*)\\cvitem\{\\([A-Za-z]+)\}[ \t]*(?:%[ \t]*(\S+)([ \t]+rewritten)?)?[ \t]*$", re.M)
REBUILT = "rebuilt from today's bank"                # the history line a landed rebuild records (issue 349)
WORK = "refresh"                                     # out/work/refresh/application-<id>: one rebuild's compile
NORTHWIND = {header: role for role, header in clarity.ROLE_HEADERS.items() if role}   # the two Northwind roles' headers (issue 357)


@dataclass
class Rebuild:
    """One unsent application's row: what it is, the swaps its page takes, and how it ended: `rebuilt` (landed, with
    --apply), `would` (passes; a dry run), `failed` (a check, named in `why`) or `left` (unchanged, `why` saying why)."""
    application_id: int
    posting_id: int
    company: str
    title: str
    variant: str | None
    swaps: list[str] = field(default_factory=list)
    outcome: str = "left"
    why: str = ""
    resume_path: str | None = None
    moves: list[str] = field(default_factory=list)
    whys: dict[str, str] = field(default_factory=dict)   # a line's own reason where its rule gave one (issue 558)
    education_first: bool = False                    # the page prints Education first (issue 627)


def unsent_pages(conn: sqlite3.Connection) -> list[dict]:
    """Every page still in the queue: the newest unsent application with a page, of a posting that is `tailored`, not
    archived, and holds no sent application (§1, the state machine), in posting order."""
    rows = conn.execute(f"""SELECT a.id, a.posting_id, a.resume_path, COALESCE(c.name, '') AS company, p.title
                            FROM application a JOIN posting p ON p.id = a.posting_id LEFT JOIN company c ON c.id = p.company_id
                            WHERE a.submitted_at IS NULL AND a.resume_path IS NOT NULL AND p.archived_at IS NULL AND p.state = 'tailored'
                              AND NOT EXISTS (SELECT 1 FROM application s WHERE s.posting_id = a.posting_id
                                              AND s.submitted_at IS NOT NULL)
                              AND a.id = (SELECT MAX(u.id) FROM application u WHERE u.posting_id = a.posting_id
                                          AND u.submitted_at IS NULL)
                            ORDER BY a.posting_id""").fetchall()
    return [dict(r) for r in rows]




def busy(conn: sqlite3.Connection, posting_id: int) -> str | None:
    """Why a page can't be rebuilt now, or None: a tailor, Revise or review of the posting still to finish, or a revised
    page waiting for Use revised or Keep current, would land over the rebuild or read the page it replaces."""
    for kind, said in (("tailor_resume", "a tailor"), ("revise_resume", "a Revise"), ("review_resume", "a review")):
        found = db.latest_job(conn, kind, posting_id)
        if found and found["state"] in db.PENDING:
            return f"{said} of this posting is still to finish"
    return None


def summary_arg(tex: str) -> str | None:
    """The text inside the page's \\cvsummary{...}, nested braces kept, or None when it has none."""
    return review_inputs.arg_after(tex, "cvsummary") if "\\cvsummary{" in tex else None


def swapped(corpus: tailor.Corpus, tex: str) -> tuple[str, list[str], list[str]]:
    """The page's .tex with each removed bullet swapped for its replacement, or its line gone when the replacement is
    already on the page or it has none: (the .tex, what changed in words, the IDs it can't place). A replacement the bank
    no longer holds can't be placed."""
    present = {m[3] or "" for m in ITEM_LINE.finditer(tex)} | {OLD_MACROS.get(m[2], "") for m in ITEM_LINE.finditer(tex)}
    said, missing = [], []

    def line(m: re.Match) -> str:
        indent, macro, bid = m[1], m[2], m[3]
        old = bid if bid in SWAPS or bid in DROPS else OLD_MACROS.get(macro)
        if old is None:
            return m[0]
        if old in DROPS:
            said.append(f"{old} taken out")
            return "\0"
        new = SWAPS[old]
        if new in present:
            said.append(f"{old} taken out, {new} already on the page")
            return "\0"
        if new not in corpus.bank:
            missing.append(new)
            return m[0]
        present.add(new)
        said.append(f"{old} to {new}")
        return f"{indent}\\cvitem{{\\{corpus.bank[new][0]}}}  % {new}"

    out = ITEM_LINE.sub(line, tex)
    out = re.sub(r"^\0\n?", "", out, flags=re.M)
    return out, said, missing


def role_title(corpus: tailor.Corpus, header: str) -> str:
    """A role's title as it prints, "Senior Software Engineer", from its header's line in today's bank."""
    return corpus.roles.get(header, header).splitlines()[0].split(",")[0].strip()


def moved(corpus: tailor.Corpus, tex: str) -> tuple[str, list[str], str | None]:
    """The page's .tex with each bullet printed under one Northwind role while today's ledger puts its first project under
    the other moved to the end of that role's block (issue 357, Robin, Nov 22): (the .tex, each move in words, why the
    page is left or None). The role is read from claims.yaml's page_role now, never from the code. A move into a role
    that already prints MAX_PER_ROLE bullets, into a role the page doesn't print, or one that would empty the role it
    leaves, isn't made: the page is left, and the why says which."""
    found = {m[1]: m for m in tailor.BLOCK.finditer(tex) if m[1] in NORTHWIND}
    lines = {h: m[2].strip("\n").split("\n") for h, m in found.items()}
    said, leaving = [], []
    for header, m in found.items():
        for line in list(lines[header]):
            item = ITEM_LINE.match(line)
            bid = item and item[3]
            if not bid or bid not in corpus.backers:
                continue
            target = clarity.ROLE_HEADERS.get(corpus.backers[bid][0].get("page_role"))
            if target not in NORTHWIND or target == header:
                continue
            if target not in found:
                return tex, [], f"{bid} belongs under {role_title(corpus, target)}, which the page doesn't print"
            if sum(1 for l in lines[target] if ITEM_LINE.match(l)) >= clarity.MAX_PER_ROLE:
                return tex, [], f"{role_title(corpus, target)} already prints {clarity.MAX_PER_ROLE} bullets"
            lines[header].remove(line)
            lines[target].append(line)
            leaving.append(header)
            said.append(f"{bid} to {role_title(corpus, target)}")
    for header in leaving:
        if not any(ITEM_LINE.match(l) for l in lines[header]):
            return tex, [], f"moving its bullets would leave {role_title(corpus, header)} with none"
    if not said:
        return tex, [], None
    out, at = [], 0
    for header, m in sorted(found.items(), key=lambda hm: hm[1].start()):
        out += [tex[at:m.start(2)], "\n" + "\n".join(lines[header]) + "\n"]
        at = m.end(2)
    return "".join(out) + tex[at:], said, None


def page_ids(tex: str) -> list[str]:
    """The bullet IDs the page prints, in order, from each item's ID comment."""
    return [bid for bid, _, _ in review_inputs.page_items(tex)]


DROPPED = "dropped {bid}: no longer in the bank"     # an ID the stored reply named that no bank entry holds (issue 1093)


def reply_ids(reply: dict | None) -> list[str]:
    """Every bullet ID a stored reply holds, in order, once each: its bullets, its plan's, the fill's adds (tailor.FILLED)
    and both sides of each longer version it swapped in (tailor.LENGTHENED, issue 1018)."""
    reply = reply or {}
    ids = [b.get("id") for b in reply.get("bullets") or []]
    ids += [bid for item in reply.get("plan") or [] for bid in item.get("bullets") or []]
    ids += [*(reply.get(tailor.FILLED) or []), *(bid for pair in reply.get(tailor.LENGTHENED) or [] for bid in pair)]
    return [bid for bid in dict.fromkeys(ids) if isinstance(bid, str)]


def reply_dropped(corpus: tailor.Corpus, kept: dict | None, tex: str) -> list[str]:
    """The IDs the stored reply holds that are in no bank entry after SWAPS, and that the page's .tex doesn't print (the
    .tex's own are swapped, taken out or fail the page by `swapped` and the bank check): each is dropped from the rebuilt
    reply, and the row names it, DROPPED (issue 1093). J4, retired with J6 its swap, is never one; an ID the bank lost
    with no swap is."""
    printed = set(page_ids(tex)) | {OLD_MACROS.get(m[2], "") for m in ITEM_LINE.finditer(tex)}
    return [bid for bid in reply_ids(kept) if bid not in printed
            and (bid in DROPS or SWAPS.get(bid, bid) not in corpus.bank)]


def reply_for(corpus: tailor.Corpus, kept: dict | None, tex: str, variant: str) -> dict:
    """The reply behind the rebuilt page, as page_reply finds it afterwards: the kept one with its bullets read from the
    rebuilt .tex (each keeping its tags, a replacement tagged with its page projects), its plan's IDs swapped the same
    way, and the version's summary; with none kept, one read from the .tex, its skills rows included."""
    reply = json.loads(json.dumps(kept)) if kept else {
        "variant": variant, "phrases": [],
        "skills": [{"label": ledger.plain(m[1]), "terms": tailor.split_terms(ledger.plain(m[2]))}
                   for m in tailor.SKILL.finditer(tex)]}
    tags = {b["id"]: b.get("projects") for b in (kept or {}).get("bullets") or []}
    pages = {p["id"] for p in corpus.page_projects()}
    reply["bullets"] = [{"id": bid, "rewrite": None, "facts": [],
                         "projects": tags.get(bid) or [p["id"] for p in corpus.backers.get(bid, []) if p["id"] in pages]}
                        for bid in page_ids(tex)]
    printed_ids = set(page_ids(tex))
    for item in reply.get("plan") or []:
        moved = [SWAPS.get(bid, bid) for bid in item.get("bullets") or [] if bid not in DROPS]
        item["bullets"] = [bid for bid in dict.fromkeys(moved) if bid in printed_ids]
    if tailor.FILLED in reply:                       # the fill's adds, swapped the same way: J4, retired, is J6 (issue 1018)
        moved = [SWAPS.get(bid, bid) for bid in reply[tailor.FILLED] or [] if bid not in DROPS]
        reply[tailor.FILLED] = [bid for bid in dict.fromkeys(moved) if bid in printed_ids]
    if tailor.LENGTHENED in reply:                   # and its longer versions, each kept while the page prints it
        reply[tailor.LENGTHENED] = [pair for pair in reply[tailor.LENGTHENED] or []
                                    if pair[1] in printed_ids and pair[0] in corpus.bank]   # an unknown shorter one too (issue 1093)
    reply["variant"] = variant
    reply.pop(tailor.SUMMARY_CHANGE, None)
    reply["summary"] = tailor.version_summary(corpus, variant)
    return reply


def checks(corpus: tailor.Corpus, reply: dict, compiled: tailor.Compiled, *, domain: str) -> list[dict]:
    """left out of the public code: the working candidate's own material"""
    allowed = tailor.founding_printed(corpus, reply)
    if "plan" in reply and reply.get("order"):       # a plan page's layout is its order's, as the tailor checked it (issue 952)
        from jobagent.agents import tailor_facts as tf
        found = tf.check_page(corpus, compiled, {**tailor.plan_view(corpus, reply), "phrases": []}, allowed)
    else:
        found = tailor.check_page(compiled, reply["variant"], [], corpus, **({"allowed": allowed} if allowed else {}))
    if found:
        return found
    found = tailor.check_claims(corpus, reply) + tailor.check_tells(corpus, reply)[0]
    if found:
        return found
    clear = tailor.check_clarity(corpus, reply, domain=domain)
    return tailor.plan_clarity(clear) if "plan" in reply else clear


def work_folder(application_id: int) -> Path:
    return tailor.OUT / "work" / WORK / f"application-{application_id}"


def build(corpus: tailor.Corpus, tex: str, application_id: int) -> tailor.Compiled:
    """Compile the rebuilt .tex in its own folder, beside today's two files it reads, as a pass compiles (§2.6)."""
    folder = work_folder(application_id)
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True)
    for name in ("resume-common.sty", "bullets.tex"):
        shutil.copyfile(corpus.latex / name, folder / name)
    path = folder / f"{tailor.FILENAME}.tex"
    path.write_text(tex, encoding="utf-8")
    return tailor.compile_latex(path)


def first_failure(failures: list[dict]) -> str:
    return failures[0]["message"] + (f" (and {len(failures) - 1} more)" if len(failures) > 1 else "")


@dataclass
class Rebuilt:
    """A page rebuilt from today's bank before it compiles (`rebuilt_tex`): its posting, the reply kept behind the old
    page, the rebuilt .tex and the reply behind it."""
    posting: dict
    kept: dict | None
    tex: str
    reply: dict


def rebuilt_tex(conn: sqlite3.Connection, corpus: tailor.Corpus, row: dict, *, root: Path | None = None) -> tuple[Rebuild, Rebuilt | None]:
    """One application's page rebuilt from today's bank as .tex, nothing compiled or written (§2.6): (its row, the
    rebuilt page), the page None when it is left or fails before compiling, its row saying why. `root`, the checkout
    whose out/ holds the page's files, is this one unless given (`cli bench-select pages`, issue 343)."""
    posting = db.get(conn, "posting", row["posting_id"])
    kept = tailor.page_reply(conn, posting["id"], row["resume_path"])
    variant = (kept or {}).get("variant") or posting["variant"]
    out = Rebuild(row["id"], posting["id"], row["company"], row["title"], variant, resume_path=row["resume_path"])
    tex_path = (Path(root or tailor.ROOT) / row["resume_path"]).with_suffix(".tex")
    if not tex_path.is_file():
        out.why = "its .tex is gone"
        return out, None
    tex = tex_path.read_text(encoding="utf-8")
    if any(rewritten for _, rewritten, _ in review_inputs.page_items(tex)):
        out.why = "it prints a rewritten line"
        return out, None
    if kept and "entries" in kept:
        out.why = "a facts page, built from no bank bullets"
        return out, None
    if variant not in corpus.exemplars or summary_arg(tex) is None:
        out.why = f"no version {variant} summary to print" if summary_arg(tex) is not None else "it has no summary"
        return out, None
    if why := busy(conn, posting["id"]):
        out.why = why
        return out, None
    tex, retired = current_macros(tex)                # an older page's header names what a release removed (issue 558)
    new_tex, out.swaps, missing = swapped(corpus, tex)
    out.swaps += retired
    out.swaps += [DROPPED.format(bid=bid) for bid in reply_dropped(corpus, kept, tex)]   # the reply's own (issue 1093)
    if missing:
        out.outcome, out.why = "failed", f"the bank holds no {', '.join(missing)}"
        return out, None
    new_tex, out.moves, why = moved(corpus, new_tex)
    if why:
        out.why = why
        return out, None
    out.swaps += out.moves
    old_summary = summary_arg(new_tex)
    new_tex = new_tex.replace(rf"\cvsummary{{{old_summary}}}", rf"\cvsummary{{{corpus.exemplars[variant]['summary']}}}", 1)
    if old_summary != corpus.exemplars[variant]["summary"]:
        out.swaps.append(f"version {variant}'s summary")
    if gone := [bid for bid in page_ids(new_tex) if bid not in corpus.bank or bid in corpus.held]:
        out.outcome, out.why = "failed", f"{', '.join(gone)} no longer in the bank"
        return out, None
    return out, Rebuilt(posting, kept, new_tex, reply_for(corpus, kept, new_tex, variant))


def with_skills(corpus: tailor.Corpus, tex: str, added: list[dict]) -> str:
    """The .tex with the posting's skills added (issue 364): each term at the end of its row, a row the page lacks
    inserted where the versions place its label, as `tailor_skills.add` placed it in the reply."""
    for item in added:
        rows = list(tailor.SKILL.finditer(tex))
        term = tailor.escape(item["term"])
        row = next((m for m in rows if ledger.plain(m[1]) == item["label"]), None)
        if row is not None:
            at = row.end() - 1                       # inside the row's closing brace
            tex = tex[:at] + f", {term}" + tex[at:]
            continue
        line = f"\\cvskill{{{tailor.escape(item['label'])}}}{{{term}}}"
        before = tailor_skills.place(corpus, [{"label": ledger.plain(m[1])} for m in rows], item["label"])
        if before < len(rows):
            at = rows[before].start()
            tex = tex[:at] + line + "\n" + tex[at:]
        else:
            at = rows[-1].end()
            tex = tex[:at] + "\n" + line + tex[at:]
    return tex


RESEARCH_ASK = "Jev reads whether it cares about research with --apply"   # a dry run's row for a page with no read (issue 558)
RETIRED = {"\\contactNoScholar": "\\contactFull"}   # macros a release removed that an older page's .tex still names (issue 558)
SCHOLAR_ADDED = "Scholar in the contact line"        # a C or D page's row, when its old header is brought to today's (issue 558)


def research_tex(corpus: tailor.Corpus, tex: str, reply: dict) -> str:
    """left out of the public code: the working candidate's own material"""
    if tailor.line_page(reply):
        tex = tailor.without_publications(tex)
    ids = [b["id"] for b in reply["bullets"] if tailor.role_of(corpus, b["id"]) == "graHeader"]
    block = re.search(r"\\graHeader\s*\n\s*\\begin\{cvbullets\}(.*?)\\end\{cvbullets\}", tex, re.S)
    if block and ids:
        items = "\n".join(f"  \\cvitem{{\\{corpus.bank[bid][0]}}}  % {bid}" for bid in ids)
        tex = tex[:block.start(1)] + "\n" + items + "\n" + tex[block.end(1):]
    return tex


def research_estimate(conn: sqlite3.Connection, rows: list[dict]) -> tuple[int, float | None]:
    """How many unsent pages have no research read, and the most their Jev calls cost: each call's request at a token
    per byte, at Jev's input price, as llm.decide reserves it (issue 558); the most None when Jev has no price."""
    need, size = 0, 0
    for row in rows:
        posting = db.get(conn, "posting", row["posting_id"])
        kept = tailor.page_reply(conn, posting["id"], row["resume_path"])
        if tailor.kept_read(kept) is not None:      # a failed read is asked again (#567)
            continue
        need += 1
        _, body = llm.decision_request(tailor.RESEARCH_PROMPT, llm.JEV_MODEL, tailor.research_state(posting), None)
        size += len(json.dumps(body, ensure_ascii=False, sort_keys=True).encode())
    try:
        return need, size * llm.price(llm.policy(), llm.JEV_MODEL)["input"] / 1_000_000
    except KeyError:
        return need, None


EDUCATION_LINE = "Education on page 1"               # a row's line where the rebuild moved Education (issue 627)
EDUCATION_FIRST_LINE = "Education first: {why}"      # and where it prints first, with the read's reason
DEGREE_ASK = "Jev reads whether it asks for a master's or doctorate with --apply"   # a dry run's row with no degree read


def degree_needed(conn: sqlite3.Connection, rows: list[dict]) -> tuple[int, int]:
    """(how many unsent pages have no degree read, the bytes of their Jev requests) (issue 627): a failed read is asked
    again, as the research read is."""
    need, size = 0, 0
    for row in rows:
        posting = db.get(conn, "posting", row["posting_id"])
        if tailor.kept_read(tailor.page_reply(conn, posting["id"], row["resume_path"]), "degree") is not None:
            continue
        need += 1
        _, body = llm.decision_request(tailor.DEGREE_PROMPT, llm.JEV_MODEL, tailor.research_state(posting), None)
        size += len(json.dumps(body, ensure_ascii=False, sort_keys=True).encode())
    return need, size


def reads_estimate(conn: sqlite3.Connection, rows: list[dict]) -> tuple[int, int, float | None]:
    """(pages with no research read, pages with no degree read, the most their Jev calls cost together), each call's
    request at a token per byte at Jev's input price, as research_estimate reads it (issues 558 and 627); the most None
    when Jev has no price."""
    research, research_most = research_estimate(conn, rows)
    degree, size = degree_needed(conn, rows)
    try:
        price = llm.price(llm.policy(), llm.JEV_MODEL)["input"]
    except KeyError:
        return research, degree, None
    return research, degree, (research_most or 0.0) + size * price / 1_000_000


def education_tex(tex: str, reply: dict, research: dict | None, degree: dict | None) -> tuple[str, list[str], dict, bool]:
    """A page's .tex with Education where every page prints it (issue 627): first, directly after the summary, on an
    education-first page by its reads, else directly after its first work section; a plan page's order the same. (the
    .tex, the row's lines, each line's why, whether it prints first). A page already so laid out says nothing."""
    first = tailor.education_first({"research": research, "degree": degree})
    if degree is not None:
        reply["degree"] = degree
    if reply.get("order"):
        reply["order"] = tailor.education_placed(reply["order"], first is not None)
    moved_tex = tailor.education_moved(tex, first is not None)
    if moved_tex == tex:
        return tex, [], {}, first is not None
    lines = [EDUCATION_LINE]
    whys = {EDUCATION_LINE: "left out of the public code: the working candidate's own material"}
    if first:
        lines.append(line := EDUCATION_FIRST_LINE.format(why=tailor.EDUCATION_FIRST[first]))
        whys[line] = f"Education prints first on a page whose posting asks for a master's or doctorate or that is a research page (issue 627)"
    return moved_tex, lines, whys, first is not None


BUDGET_LEFT = ("left: Jev's read waits for the day's budget, which is spent (daily_cost_ceiling); run --apply again "
               "once it is raised in Settings, or after midnight UTC (4 PM PST, 5 PM PDT), when the budget's day "
               "starts again")   # issues 558 and 599


def research_budget(conn: sqlite3.Connection) -> tuple[float, float] | None:
    """(spent, ceiling): the day's dollars spent and policy.daily_cost_ceiling, the day's budget a CLI run's Jev reads
    count against, with no console overdraft (§2.1 Budget); None when the policy has no ceiling."""
    pol = llm.policy()
    if "daily_cost_ceiling" not in pol:
        return None
    today, _ = llm.budget_day(conn)
    return llm.spent_cost(conn, pol, since=today), pol["daily_cost_ceiling"]


def research_refusal(conn: sqlite3.Connection | None = None, most: float | None = None) -> str | None:
    """Why --apply can't ask Jev its research reads, before anything is written (issue 558): no Jev price in the
    profile, no gateway key, or, with `conn`, a day's budget without room for the reads' `most`; None when it can."""
    try:
        llm.price(llm.policy(), llm.JEV_MODEL)
    except KeyError as e:
        return f"{e.args[0]}: give Jev's price in the profile's prices: lines"
    if llm.REPLAY_DIR is None:
        try:
            llm.check_gateway_key()
        except ValueError as e:
            return str(e)
    if conn is not None and most is not None:
        return budget_refusal(conn, most, "the reads need")
    return None


def budget_refusal(conn: sqlite3.Connection, most: float, need: str = "the run needs", bound: str = "at most") -> str | None:
    """Why the day's budget has no room for `most` dollars, said before anything is sent, or None when it has (issue
    611): the one check refresh-pages --apply, cli jev-queue, jev-test run and jev-regression run make after their
    estimate, a CLI run's calls counting against policy.daily_cost_ceiling with no console overdraft (§2.1 Budget,
    §2.4, §2.6). `need` says what needs the money, in the words printed, and `bound` what kind of figure `most` is: "about"
    for an expected cost (issue 1135)."""
    budget = research_budget(conn)
    if budget is None:
        return "policy has no daily_cost_ceiling (§7)"
    spent, ceiling = budget
    if spent + most > ceiling:
        return (f"the day's budget, daily_cost_ceiling ${ceiling:.2f}, has ${spent:.2f} spent and {need} {bound} "
                f"${most:.4f}: raise it in Settings by at least ${spent + most - ceiling:.4f}, or run after "
                "midnight UTC (4 PM PST, 5 PM PDT), when the budget's day starts again")
    return None


JOBAGENT_LEFT = "the Jobigent entry left off: the page had no room for it"   # issue 556
JOBAGENT_ADDED = "added the Jobigent entry"                                  # its bullets follow in brackets (issue 556)


def with_jobagent(corpus: tailor.Corpus, tex: str, posting: dict) -> tuple[str, list[str]]:
    """A requirement first page's .tex with the Jobigent entry's first bullet and J7 put in when it prints none of the
    entry (issue 556, Robin, Nov 23): first in Projects, or in a Projects section where the title's order puts it, before
    the work section after it, else before Education; (the .tex, the IDs put in), the .tex unchanged and none when it
    prints the entry already."""
    from jobagent.agents import tailor_facts as tf
    if any(tailor.role_of(corpus, bid) == tailor.JOBAGENT_HEADER for bid in page_ids(tex) if bid in corpus.backers):
        return tex, []
    core = tailor.jobagent_core(corpus)
    block = ("\\%s\n\\begin{cvbullets}\n%s\n\\end{cvbullets}\n"
             % (tailor.JOBAGENT_HEADER, "\n".join(f"  \\cvitem{{\\{corpus.bank[bid][0]}}}  % {bid}" for bid in core)))
    projects = re.search(r"^\\section\{Projects\}[ \t]*\n", tex, re.M)
    if projects:
        return tex[:projects.end()] + block + "\n" + tex[projects.end():], core
    work = [tf.RESEARCH, tf.PROJECTS, tf.INDUSTRY] if tf.is_research(posting) else [tf.INDUSTRY, tf.PROJECTS, tf.RESEARCH]
    for name in (work[2], tf.EDUCATION):
        if after := re.search(rf"^(?:%-+\n)?\\section\{{{re.escape(name)}\}}", tex, re.M):
            section = f"%---------------------------------------------------------------\n\\section{{{tf.PROJECTS}}}\n{block}\n"
            return tex[:after.start()] + section + tex[after.start():], core
    return tex, []


def with_filled(corpus: tailor.Corpus, tex: str, reply: dict) -> str:
    """The .tex with each bullet the fill added to `reply` (tailor.FILLED) or swapped in for a shorter version of it
    (issue 1018), which the .tex doesn't print yet, put in its role's block at the place the reply gives it: last or ahead
    of a selection that closes the role, or the shorter one's; and each line whose bullet the reply no longer prints taken
    out: the research role's, trimmed to fit page 1 (issue 952), and the shorter version's."""
    kept = {b["id"] for b in reply["bullets"]}
    tex = ITEM_LINE.sub(lambda m: m[0] if not m[3] or m[3] in kept else "\0", tex)
    tex = re.sub(r"^\0\n?", "", tex, flags=re.M)
    for bid in [b for b in fill_ids(reply) if b not in page_ids(tex)]:
        header = tailor.role_of(corpus, bid)
        block = next((m for m in tailor.BLOCK.finditer(tex) if m[1] == header), None)
        if block is None:
            continue
        lines = block[2].split("\n")
        items = [i for i, line in enumerate(lines) if ITEM_LINE.match(line)]
        order = [x for x in tailor.role_ids(corpus, reply, header) if x == bid or x in page_ids(block[2])]
        at = order.index(bid)
        line = f"  \\cvitem{{\\{corpus.bank[bid][0]}}}  % {bid}"
        where = items[at] if at < len(items) else (items[-1] + 1 if items else len(lines) - 1)
        lines.insert(where, line)
        tex = tex[:block.start(2)] + "\n".join(lines) + tex[block.end(2):]
    return tex


def fill_ids(reply: dict) -> list[str]:
    """The bullets the fill put on the page: those it added (tailor.FILLED), then those it swapped in for a shorter
    version, each a printed bullet the rebuilt .tex didn't hold (issue 1018)."""
    swapped_in = [new for _, new in reply.get(tailor.LENGTHENED) or []]
    return list(dict.fromkeys([*(reply.get(tailor.FILLED) or []), *swapped_in]))


def with_publications(corpus: tailor.Corpus, tex: str, reply: dict) -> str:
    """The .tex with its variant's Publications section put back where the fill moved the research role to page 1
    (tailor.PUBLICATIONS_MOVED, issue 952): before Skills on a plan page, as its order prints it, else where the variant
    prints it. Unchanged on any other page, or one that prints the section."""
    if reply.get("publications") != tailor.PUBLICATIONS_MOVED or re.search(r"^\\section\{Publications\}", tex, re.M):
        return tex
    src = corpus.exemplars[reply["variant"]]["src"]
    section = tailor.PUBLICATIONS_SECTION.search(src)
    if section is None:
        return tex
    skills = re.search(r"^(?:%-+\n)?\\section\{Skills\}", tex, re.M)
    after_skills = src.find("\\section{Skills}") < section.start() and "plan" not in reply
    at = skills.start() if skills and not after_skills else tex.rindex("\\end{document}")
    return tex[:at] + section[0] + tex[at:]


def filled(corpus: tailor.Corpus, posting: dict, reply: dict, tex: str, added: list[dict], compiled: tailor.Compiled,
           application_id: int) -> tailor.Fill:
    """The rebuilt page with page 1 filled (tailor.fill_page, issue 952), each try the .tex with its added bullets put in
    (`with_filled`), compiled in the rebuild's folder and given the rebuild's checks. Each try's build replaces the one
    before in that folder, so a page that took a bullet is built once more from the reply the fill ends with. A try whose
    added bullet the .tex has no block for fails, so the reply never lists a bullet the page doesn't print (#956). A
    section the fill moved up (tailor.RAISED, issue 994) is moved in the .tex last, after the publications list is put
    back before Skills where it goes. A page no try changed is built again too, since a try's files replaced its own."""
    domain = domain_of(posting)
    page_tex = lambda revised: tailor.raised_tex(with_skills(corpus, with_publications(corpus, with_filled(corpus, tex, revised), revised),
                                                             added), revised.get(tailor.RAISED))   # moved up last (issue 994)

    tries = []

    def attempt(revised: dict):
        tex_ = page_tex(revised)
        if unplaced := [bid for bid in fill_ids(revised) if bid not in page_ids(tex_)]:
            return [tailor.fail("structure", unplaced[0], f"{unplaced[0]}: its role has no block in the page's .tex")], None, None
        tries.append(1)
        built = build(corpus, tex_, application_id)
        return checks(corpus, revised, built, domain=domain), built, None

    fill = tailor.fill_page(corpus, posting, reply, compiled, attempt, reader=ledger.Reading(), rewrites=False)
    if fill.changed or tries:                        # the kept page's files: rebuilt, as each try replaced the folder's,
        fill.compiled = build(corpus, page_tex(fill.reply), application_id)   # a page no try changed too (issue 994)
    return fill


def domain_of(posting: dict) -> str:
    """left out of the public code: the working candidate's own material"""
    return "travel" if tailor.TRAVEL.search(posting["jd_text"] or "") else ""


def rebuild_one(conn: sqlite3.Connection, corpus: tailor.Corpus, row: dict, *, apply: bool) -> Rebuild:
    """One application's page rebuilt from today's bank, landed with `apply` when every check passes (§2.6). Its research
    read decides Publications or the one line (issue 558): the page's own, else, with `apply`, one Jev call; a dry run
    asks nothing and says so. A requirement first page that prints no Jobigent entry is built with its first bullet and
    J7 first, and without them when that page fails a check (issue 556). A page that passes has page 1 filled in code as
    the tailor fills it, each bullet added and each page-check line one of its row's lines (issue 952), each step it took
    named, the research role moved and a section moved up among them, and the lines page 1 leaves empty (issue 994)."""
    out, page = rebuilt_tex(conn, corpus, row)
    if page is None:
        return out
    posting, kept = page.posting, page.kept
    read = tailor.kept_read(kept)                    # the page's own answer; a failed read is asked again (#567)
    degree = tailor.kept_read(kept, "degree")        # and its degree read, the same way (issue 627)
    try:
        if read is None and apply:
            read = tailor.read_research(conn, None, posting)
        if degree is None and apply:
            degree = tailor.read_degree(conn, None, posting)
    except jobs.Defer:                               # the day's budget, checked before any call: nothing was paid
        out.outcome, out.why = "left", BUDGET_LEFT
        return out
    tries = [(page.tex, page.reply, [])]             # each (.tex, reply, the Jobigent IDs it puts in), the first tried first
    if kept and "plan" in kept:
        agent_tex, agent_ids = with_jobagent(corpus, page.tex, posting)
        if agent_ids:
            agent_reply = reply_for(corpus, kept, agent_tex, page.reply["variant"])
            agent_reply["order"] = tailor.plan_order(corpus, agent_reply, posting)
            tries.insert(0, (agent_tex, agent_reply, agent_ids))
    built = []                                       # each try under the read: (.tex, reply, Jobigent IDs, the rule's changes)
    for tex, reply, agent_ids in tries:
        applied = tailor.publications_rule(corpus, reply, read) if read is not None else []
        tex, lines, whys, first = education_tex(research_tex(corpus, tex, reply) if read is not None else tex, reply, read, degree)
        applied += [{"what": line, "why": whys[line]} for line in lines]
        built.append((tex, reply, agent_ids, applied))
    try:
        for k, (tex, reply, agent_ids, applied) in enumerate(built):
            added = tailor_skills.add(corpus, reply, posting)    # the posting's skills, in its words (issue 364)
            while True:                              # an added term that overflows the page goes, the last first
                compiled = build(corpus, with_skills(corpus, tex, added), row["id"])
                failures = checks(corpus, reply, compiled, domain=domain_of(posting))
                if not added or not tailor.skills_overflow(failures, compiled):
                    break
                tailor_skills.drop_last(reply, added)
            if not (failures and agent_ids and k + 1 < len(built)):
                break                                # no room for the entry: the page without it is tried next
        if not failures:                             # page 1 filled in code, as the tailor fills it (issue 952)
            fill = filled(corpus, posting, reply, tex, added, compiled, row["id"])
            if fill.changed:
                reply, compiled = fill.reply, fill.compiled
                failures = checks(corpus, reply, compiled, domain=domain_of(posting))
            applied = [*applied, *fill.applied]
            out.whys.update({w: "a page-check line: the page lands as it is (issue 952)" for w in fill.warnings})
            applied += [{"what": w, "why": out.whys[w]} for w in fill.warnings]
            if fill.after is not None and not fill.warnings_short:   # the lines left empty, on every page (issue 994)
                left = tailor.LEFT_EMPTY.format(n=fill.after, s="" if fill.after == 1 else "s")
                out.whys[left] = f"within the limit of {tailor.FILL_LIMIT} (issue 994)"
                applied.append({"what": left, "why": out.whys[left]})
        out.swaps += [a["what"] for a in applied]
        out.whys.update({a["what"]: a["why"] for a in applied})
        out.education_first = tailor.education_first({"research": read, "degree": degree}) is not None
        if read is None:
            out.swaps.append(RESEARCH_ASK)
        if degree is None:
            out.swaps.append(DEGREE_ASK)
        if degree is not None and degree.get("failed"):
            out.swaps.append(line := "read the posting as asking for no master's or doctorate")
            out.whys[line] = degree.get("said") or tailor.DEGREE_FAILED_SAID
        if agent_ids:
            out.swaps.append(f"{JOBAGENT_ADDED} ({', '.join(agent_ids)})")
        elif len(built) > 1 and not failures:        # left off only when the page without it passes
            out.swaps.append(JOBAGENT_LEFT)
        if added:
            out.swaps.append(tailor_skills.said(added))
        if failures:
            out.outcome, out.why = "failed", first_failure(failures)
            return out
        if not apply:
            out.outcome = "would"
            return out
        if reply.get("phrases"):                     # a phrase only a removed bullet printed is no longer the page's claim
            gone = set(tailor.unprinted_phrases(compiled.pdf, reply["phrases"]))
            reply["phrases"] = [p for p in reply["phrases"] if p not in gone]
        if why := land(conn, corpus, row, posting, kept, reply, compiled, out.swaps, out.moves, out.whys):
            out.why = why
            return out
        out.outcome = "rebuilt"
        return out
    finally:
        shutil.rmtree(work_folder(row["id"]), ignore_errors=True)


def current_macros(tex: str) -> tuple[str, list[str]]:
    """An older page's .tex with each macro a release removed replaced by today's (RETIRED), and the row's line for it:
    a C or D page tailored before issue 558 opens with `\\cvheader{\\contactNoScholar}`, which no longer compiles, and
    prints Scholar, the website and GitHub like every page now."""
    lines = []
    for old, new in RETIRED.items():
        if old in tex:
            tex = tex.replace(old, new)
            lines.append(SCHOLAR_ADDED)
    return tex, lines


def swap_why(line: str, moves=(), whys: dict | None = None) -> str:
    """Why one of a rebuilt page's lines happened, as its history records it: the reason its rule gave (the research
    read's, issue 558), a skill added, the Jobigent entry added or left off (issue 556), a bullet moved to the other
    Northwind role, else a bullet the bank removed."""
    if whys and line in whys:
        return whys[line]
    if re.fullmatch(DROPPED.format(bid=r"\S+"), line):
        return "the stored reply named a bullet no bank entry holds, and none replaces it (issue 1093)"
    if line == SCHOLAR_ADDED:
        return "left out of the public code: the working candidate's own material"
    if line.startswith(tailor_skills.ADDED):
        return tailor_skills.WHY
    if line.startswith(JOBAGENT_ADDED):
        return "the Jobigent entry prints on every page that has room for it (issue 556)"
    if line == JOBAGENT_LEFT:
        return "the page had no room for the Jobigent entry (issue 556)"
    if line in moves:
        return "its project's role in the ledger is the other Northwind role (issue 357)"
    return "the bank removed the bullet (issue 349)"


def land(conn: sqlite3.Connection, corpus: tailor.Corpus, row: dict, posting: dict, kept: dict | None, reply: dict,
         compiled: tailor.Compiled, swaps: list[str], moves: list[str] = (), whys: dict | None = None) -> str | None:
    """Land the rebuilt page as a re-tailor lands one (§1, §2.6), in one transaction: the new PDF on the same unsent

left out of the public code: the working candidate's own material
"""
    applied = [{"what": REBUILT, "why": "the bank changed since this page landed (issue 349)",
                "said": f"Rebuilt from today's bank{': ' + '; '.join(swaps) if swaps else ''}."}]
    applied += [{"what": s, "why": swap_why(s, moves, whys)} for s in swaps]
    with db.transaction(conn):
        fresh = db.get(conn, "application", row["id"])
        if fresh["submitted_at"] is not None or db.sent_application(conn, posting["id"]):
            return "it was sent while the rebuild ran"
        if fresh["resume_path"] != row["resume_path"] or db.get(conn, "posting", posting["id"])["archived_at"] is not None:
            return "its page changed while the rebuild ran"
        stamp = db.now(conn)
        record = {"payload": {"posting_id": posting["id"], "rebuilt": True}, "started_at": stamp, "finished_at": stamp, "attempts": 1}
        job_id = db.insert(conn, "job", {**record, "kind": "revise_resume", "state": "done"})   # a record, never claimable
        path = tailor.copy_files(posting["id"], job_id, compiled.pdf)
        tailor.record_page(conn, posting, path, model=fresh["tailor_model"] or "", prompt_hash=fresh["tailor_prompt_hash"] or "",
                           variant=reply["variant"], columns=dict(review.NO_REVIEW))
        entry = {"pass": 1, "code": True, "failures": [], "warnings": [], "applied": applied,
                 "placed": tailor.placed(corpus, reply), "changes": [], "reply": reply}
        plain.annotate(entry, tailor.view_names(corpus, reply))
        result = {"posting_id": posting["id"], "application_id": row["id"], "resume_path": path,
                  "tex_path": str(Path(path).with_suffix(".tex")), "landed": "revised", "rebuilt": True, "swaps": swaps,
                  "earlier_resume_path": row["resume_path"], "earlier_score": fresh["review_score"], "revised_score": None,
                  "projected": None, "fixes": [], "last_reply": reply, "layers": [entry], "passes": 1,
                  "changes": tailor.page_changes(corpus, kept, reply) if kept else {}}
        db.update(conn, "job", job_id, {"result": result})
    tailor.retire_pages(posting["id"], path)
    return None


def refresh_pages(conn: sqlite3.Connection, *, apply: bool = False, corpus: tailor.Corpus | None = None) -> list[Rebuild]:
    """`cli refresh-pages` (issue 349, §2.6): each unsent page rebuilt from today's bank, a dry run unless `apply`, and
    no model call either way. One Rebuild per application."""
    corpus = corpus or tailor.Corpus()
    return [rebuild_one(conn, corpus, row, apply=apply) for row in unsent_pages(conn)]


# ---------------------------------------------------------------- redraft-answers

ESTIMATE_DRAFTS = 20                                 # the drafts the mean reads, newest first (issues 349, 821)
MIN_DRAFTS = 3                                       # at today's prompt hashes, or no estimate and nothing queued (issues 357, 821)
CAP = 2.0                                            # dollars: nothing enqueued past it unless --cap says otherwise
PRIORITY = jobs.CONSOLE_PRIORITY - 1                 # below the console's Draft again, above every background band (§2.1)


def redraftable(conn: sqlite3.Connection) -> tuple[list[dict], list[dict]]:
    """(the unsent applications whose form has drafts and can be drafted again, those that can't with why), as Draft
    again refuses (§5): only a posting still in the queue (`tailored`), never a sent application or an archived posting; a closed posting's form, and one with a
    form job still to finish, are listed and left."""
    rows = conn.execute("""SELECT a.id, a.posting_id, COALESCE(c.name, '') AS company, p.title FROM application a
                           JOIN posting p ON p.id = a.posting_id LEFT JOIN company c ON c.id = p.company_id
                           WHERE a.submitted_at IS NULL AND p.archived_at IS NULL AND p.state = 'tailored'
                             AND NOT EXISTS (SELECT 1 FROM application s WHERE s.posting_id = a.posting_id
                                             AND s.submitted_at IS NOT NULL)
                           ORDER BY a.posting_id, a.id""").fetchall()
    ready, left = [], []
    for r in rows:
        app = db.get(conn, "application", r["id"])
        if not app["form_drafts"]:
            continue
        item = dict(r)
        if (app["form"] or {}).get("gone"):           # a by-hand company's drafts are redrafted too (issue 549)
            left.append({**item, "why": "the posting closed"})
        elif db.pending_form_job(conn, r["id"]):
            left.append({**item, "why": "a form job is still to finish"})
        else:
            ready.append(item)
    return ready, left


def answer_estimate(conn: sqlite3.Connection) -> tuple[float | None, int]:
    """(the mean whole cost of the last ESTIMATE_DRAFTS drafts at today's prompt, how many it read; issues 357 and 821).
    A draft is a tailor_answer job of a whole form, `draft` again or due (never one, the console's per-field redraft,
    which costs a fraction of the form), whose tailor_answer calls were all logged at one of `answer_prompt_hashes()`, newest
    first by its last such call, and its cost every llm_call row of that job, the Jev calls and the readers included,
    since that is what Draft again spends. Each row at the standard price (db._STANDARD_COST, as db.ask_fixes_estimate
    reads it): the jobs this command queues are never batched, so a batched call counts at twice what it paid, and a
    timed-out one at its timeout_cost. A draft with a call at an older prompt says nothing of what the new writer costs.
    (None, N) with fewer than MIN_DRAFTS."""
    hashes = sorted(answer_prompt_hashes())
    marks = ", ".join("?" * len(hashes))
    costs = [r[0] for r in conn.execute(f"""
        WITH drafts AS (SELECT c.job_id, MAX(c.created_at) AS at, MAX(c.id) AS last FROM llm_call c
                        JOIN job j ON j.id = c.job_id AND j.kind = 'tailor_answer'
                                  AND COALESCE(json_extract(j.payload, '$.draft'), 'due') IN ('again', 'due')
                        WHERE c.prompt = ? GROUP BY c.job_id
                        HAVING SUM(c.prompt_hash NOT IN ({marks})) = 0)
        SELECT SUM({db._STANDARD_COST}) FROM drafts d JOIN llm_call ON llm_call.job_id = d.job_id
        GROUP BY d.job_id ORDER BY MAX(d.at) DESC, MAX(d.last) DESC LIMIT ?""",
        (tailor.ANSWER_PROMPT, *hashes, ESTIMATE_DRAFTS))]
    return (sum(costs) / len(costs) if len(costs) >= MIN_DRAFTS else None), len(costs)


def writer_hash(writer: str, pol: dict) -> str:
    """The prompt hash a tailor_answer call of `writer` logs under `pol`: today's file in that writer's wording, s for
    the story-bank writer, t for the topics writer and p for it under policy.letter_plan on (issue 744), m for the
    mindset writer's answers (issue 971), with that
    writer's reply, brief or not as the policy sends it (§3)."""
    from jobagent import questions                  # read when called, as tailor reads it (questions_mod)
    if writer == "topics":
        wording = tailor.PLAN_WORDING if questions.letter_plan_mode(pol) == "on" else tailor.WORDINGS["topics"]
        reply = tailor.TopicReply
    elif writer == "mindset":                        # the form read's writer, wording m (issue 971)
        wording, reply = tailor.MIND_WORDING, tailor.MindReply
    else:
        wording, reply = tailor.WORDINGS["stories"], tailor.AnswerReply
    raw, _ = llm.load(tailor.ANSWER_PROMPT)
    return llm.variant_hash(raw, wording, False, llm.brief_on(tailor.ANSWER_PROMPT, reply, pol))


def answer_prompt_hash() -> str:
    """The prompt hash the next draft's tailor_answer call logs for a form's questions: policy.answer_writer's writer
    (issue 711), in wording p under the topics writer while policy.letter_plan is on (issue 821)."""
    pol = llm.policy()
    return writer_hash(tailor.answer_writer(pol), pol)


def answer_prompt_hashes() -> set[str]:
    """Every prompt hash the next draft's tailor_answer calls may log: `answer_prompt_hash()`, and the story-bank
    writer's too under answer_writer topics while policy.letter_writer is stories, since it drafts the cover letter
    then (issues 740, 821), and policy.letter_writer's under answer_writer mindset, which drafts the letter (issue 971)."""
    pol = llm.policy()
    out = {answer_prompt_hash()}
    if tailor.answer_writer(pol) == "topics" and tailor.letter_writer(pol) == "stories":
        out.add(writer_hash("stories", pol))
    if tailor.answer_writer(pol) == "mindset":       # the letter keeps its own writer's call (issue 971)
        out.add(writer_hash(tailor.letter_writer(pol), pol))
    return out


def redraft_answers(conn: sqlite3.Connection, *, yes: bool = False, cap: float = CAP) -> dict:
    """`cli redraft-answers` (issue 349, §5): every unsent form with drafts gets a tailor_answer job with draft "again",
    as Draft again queues one, at PRIORITY. It enqueues nothing without `yes`, nothing with no estimate to go by (fewer
    than MIN_DRAFTS drafts at today's prompt, issues 357 and 821), and nothing past `cap` dollars: the first that fit, in posting order. {ready, left, mean, drafts, estimate, queued,
    over_cap, job_ids}."""
    ready, left = redraftable(conn)
    mean, drafts = answer_estimate(conn)
    fit = len(ready) if mean is None or mean <= 0 else min(len(ready), int(cap / mean + 1e-9))
    out = {"ready": ready, "left": left, "mean": mean, "drafts": drafts, "estimate": None if mean is None else mean * len(ready),
           "queued": [], "over_cap": ready[fit:] if mean is not None else [], "job_ids": []}
    if not yes or mean is None or not ready:
        return out
    with db.transaction(conn):
        for item in ready[:fit]:
            if db.pending_form_job(conn, item["id"]):
                continue
            out["job_ids"].append(jobs.enqueue(conn, "tailor_answer", {"posting_id": item["posting_id"], "application_id": item["id"],
                                                                         "draft": "again"}, priority=PRIORITY))
            out["queued"].append(item)
    return out
