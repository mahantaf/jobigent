"""
The generated-text lint list of docs/architecture.md §4: the machine-prose
vocabulary, as one regex, and check_ai_tells, layer 2 of the tailor's verifier
(§2.6). Implements docs/architecture.md §4.

Step 8a moved the vocabulary here from tools/validate.py, so verify/pdf.py and
check_ai_tells read one copy; step 8 added its inflections and check_ai_tells.
It checks generated text only: the bank's heading lines keep their fixed dashes
because they never reach it.
"""

import functools
import pathlib
import re

from jobagent.yamlio import load_yaml

# Machine-prose vocabulary (docs/architecture.md section 4), inflections
# included. "orchestration" as in "Kubernetes orchestration" and "utilization"
# as in "CPU utilization" are technical terms and are allowed; the verbs are
# not. "state of the art" as a noun is a research term; the hyphenated
# adjective is not.
BANNED_VOCAB = re.compile(
    r"\b(leverag\w*|utiliz(e|ed|es|ing)|spearhead(ed|s|ing)?|"
    r"orchestrat(e|ed|es|ing)|pivotal(ly)?|robust(ly|ness)?|seamless(ly)?|cutting-edge|"
    r"state-of-the-art|comprehensive(ly)?|holistic(ally)?|synerg(y|ies|istic)|deep dives?|"
    r"game-chang\w*|best-in-class|passionate about|delv(e|es|ed|ing)|underscor(e|es|ed|ing)|"
    r"testaments? to|multifaceted|meticulous(ly)?|landscapes?|in today[’']s rapidly evolving)\b",
    re.IGNORECASE,
)

# Stock phrases a form answer or cover letter fails on (Robin, Nov 12, the form questions' part 6), matched in any case with
# a hyphen read as a space; the answer checks in agents/tailor.py read them (§2.6, The form questions). From issue 707
# jev_rules.md's stock_phrase block judges the same list, and verify/voice.py's report reads it beside Jev; the
# writer's check fails on it until the rules reader's failures feed the writer (§4, His voice rules).
STOCK_PHRASES = ("I am writing to express my interest", "I am excited to apply", "I am thrilled", "passionate about",
                 "perfect fit", "great fit", "dream job", "I have always been fascinated", "proven track record",
                 "team player", "detail-oriented", "hit the ground running", "results-driven", "self-starter",
                 "at your earliest convenience", "thank you for considering my application")


CONTRACTED = {"i'm": "i am", "i've": "i have"}        # read in full before a stock phrase is matched (fix round 2)

# left out of the public code: the working candidate's own material
# left out of the public code: the working candidate's own material
# `exempt_sentences` (issue 747). Only the whole sentence, exactly as written, is exempt: the phrase in any other
# sentence, or in a changed form of this one, still counts. jev_rules.md's stock_phrase block skips the same sentences
# (verify/voice.py; §4, His voice rules; issue 707).
CHECKS_PATH = pathlib.Path(__file__).resolve().parents[3] / "config" / "resume-checks.yaml"
EXEMPT_SPLIT = re.compile(r"(?<=[.!?])\s+")


@functools.lru_cache(maxsize=None)
def load_exempt(path=None):
    """resume-checks.yaml's `exempt_sentences`, a tuple, read once. A missing file or key raises: never a default (rule 6)."""
    path = pathlib.Path(path or CHECKS_PATH)
    if not path.is_file():
        raise FileNotFoundError(f"no such file: {path}")
    listed = (load_yaml(path.read_text(encoding="utf-8")) or {}).get("exempt_sentences")
    if listed is None:
        raise ValueError(f"{path}: no exempt_sentences list")
    return tuple(str(s) for s in listed)


def exempt(sentence, exempt_sentences=None):
    """Whether `sentence` is one of `exempt_sentences` (by default resume-checks.yaml's) word for word, the spaces around
    it aside."""
    listed = load_exempt() if exempt_sentences is None else exempt_sentences
    return sentence.strip() in listed


def stock_phrases(text, exempt_sentences=None):
    """Each stock phrase `text` holds, as STOCK_PHRASES writes it, hyphens, spacing and "I'm" and "I've" aside; a
    sentence of `exempt_sentences` (by default resume-checks.yaml's), word for word, is not read (issue 707)."""
    listed = load_exempt() if exempt_sentences is None else tuple(exempt_sentences)
    if any(e in text for e in listed):
        text = " ".join(s for s in EXEMPT_SPLIT.split(text) if not exempt(s, listed))
    flat = lambda t: " " + " ".join(re.sub(r"[-’']", lambda m: " " if m[0] == "-" else "'", t).casefold().split()) + " "
    said = flat(re.sub(r"[^\w\s'’-]", " ", text))
    for short, full in CONTRACTED.items():
        said = said.replace(f" {short} ", f" {full} ")
    return [p for p in STOCK_PHRASES if flat(p) in said]


EM_DASH, EN_DASH = "\u2014", "\u2013"           # written as escapes, so this file holds neither (rule 4, issue 747)
# The word with any accent, "r\u00e9sum\u00e9" and its plural included: written "resume" in everything Robin sends
# (rule 4's check, issue 1041, Robin, Dec 6). An e with its accent as a combining mark counts the same.
ACCENTED_RESUME = re.compile(r"\br(?:[e\u00e9]\u0301?)sum(?:[e\u00e9]\u0301?)s?(?![\w\u0301])", re.I)
RESUME_RULE = 'accented resume: write "resume"'


def accented_resume(text):
    """Every "resume" in `text` written with an accent, as (the word, its offset); the plain word is never one (§4)."""
    return [(m[0], m.start()) for m in ACCENTED_RESUME.finditer(text) if not m[0].isascii()]


MARKDOWN = re.compile(r"\*\*|\*|`")                  # leaked into text Python prints literally (§4)
LIGATURE = re.compile(r"\?`|!`|,,|<<|>>")             # TeX prints these as other characters (§4)
SENTENCE = re.compile(r"(?<=[.!?])\s+")
CONTRACTION = re.compile(r"\b\w+(?:'|’)(?:t|s|re|ve|ll|d|m)\b", re.I)
TRICOLON = re.compile(r"\w+, [\w -]+,? and [\w -]+")
PAST_IRREGULAR = {"built", "led", "cut", "kept", "ran", "found", "taught", "split", "made", "drew", "wrote", "won",
                  "held", "grew", "learned", "shipped", "brought", "chose", "gave", "took", "set", "put"}
CONSTRUCTIONS = (                                    # §4's Construction list, as warnings
    ("not just", re.compile(r"\bnot just\b.*\bit['’]s\b", re.I)),
    ("not about", re.compile(r"\bit['’]s not about\b", re.I)),
    ("experience opener", re.compile(r"^as an? [\w -]+ with \w+ years", re.I)),
    ("excited opener", re.compile(r"\bI am excited about the opportunity\b", re.I)),
    ("explicit thesis", re.compile(r"\bthere are \w+ reasons\b", re.I)),
    ("hedge stacking", re.compile(r"\bhelped to \w+ly\b", re.I)),
    ("success marker", re.compile(r"\bsuccessfully\b", re.I)),
)


def banned_words(text):
    """Every banned word in `text`, lowercased, sorted, each once."""
    return sorted({m.group(0).lower() for m in BANNED_VOCAB.finditer(text)})


def _hit(item, rule, token, offset):
    return {"where": item["where"], "rule": rule, "token": token, "offset": offset}


def _hard(item, *, ascii_only):
    """The hard failures in one item, each with its offset (§4)."""
    text, found = item["text"], []
    for pattern, rule in ((EM_DASH, "em dash"), (EN_DASH, "en dash in prose")):
        found += [_hit(item, rule, m[0], m.start()) for m in re.finditer(pattern, text)]
    found += [_hit(item, RESUME_RULE, word, at) for word, at in accented_resume(text)]
    if item.get("kind") == "bullet":
        found += [_hit(item, "semicolon in a bullet", ";", m.start()) for m in re.finditer(";", text)]
    found += [_hit(item, "banned vocabulary", m[0].lower(), m.start()) for m in BANNED_VOCAB.finditer(text)]
    found += [_hit(item, "markdown", m[0], m.start()) for m in MARKDOWN.finditer(text)]
    if ascii_only:                                   # TeX prints -- as an en dash and --- as an em dash (§4)
        found += [_hit(item, "double hyphen", m[0], m.start()) for m in re.finditer(r"--+", text)]
        found += [_hit(item, "TeX ligature sequence", m[0], m.start()) for m in LIGATURE.finditer(text)]
        found += [_hit(item, "control character", repr(ch), i) for i, ch in enumerate(text) if ord(ch) < 32 or ord(ch) == 127]
    if ascii_only:                                   # a résumé's own rule: settles mixed quotes (§2.6, §4)
        found += [_hit(item, "character outside plain ASCII and ×", ch, i) for i, ch in enumerate(text)
                  if not (ch.isascii() or ch == "×" or ch in (EM_DASH, EN_DASH))]
    return found


def _opens_in_past_tense(text):
    first = (re.match(r"[A-Za-z-]+", text) or [""])[0].lower()
    return first.endswith("ed") or first in PAST_IRREGULAR


def check_ai_tells(items, *, kind="resume"):
    """Layer 2 on `items`, each {where, text, kind}, kind "bullet", "summary" or
    "skills": {hard, warn, contraction_rate, constructions}. hard and warn
    hold {where, rule, token, offset}; only hard fails (§4). For a résumé,
    generated text is plain ASCII plus ×. The sentence-length σ check is
    retired (issue 338): §4's voice check (verify/voice.py) reads a whole
    written section instead."""
    hard, warn, constructions = [], [], []
    prose = [i for i in items if i.get("kind") != "skills"]
    for item in items:
        hard += _hard(item, ascii_only=kind == "resume")
        if item.get("kind") == "summary":
            warn += [_hit(item, "semicolon in the summary", ";", m.start()) for m in re.finditer(";", item["text"])]
    sentences = [s for i in prose for s in SENTENCE.split(i["text"].strip()) if s]
    for item in prose:
        for name, pattern in CONSTRUCTIONS:
            if m := pattern.search(item["text"]):
                constructions.append(_hit(item, name, m[0], m.start()))
    bullets = [i["text"] for i in items if i.get("kind") == "bullet"]
    if bullets and all(_opens_in_past_tense(b) for b in bullets):
        warn.append({"where": "page", "rule": "every bullet opens in the past tense", "token": "", "offset": 0})
    if bullets and 2 * sum(bool(TRICOLON.search(b)) for b in bullets) > len(bullets):
        warn.append({"where": "page", "rule": "a tricolon in over half the bullets", "token": "", "offset": 0})
    warn += constructions
    contractions = sum(len(CONTRACTION.findall(s)) for s in sentences)
    return {"hard": hard, "warn": warn, "constructions": constructions,
            "contraction_rate": contractions / len(sentences) if sentences else 0.0}
