"""
The Application Agent, part one: fill a Greenhouse form and stop before Submit. Implements docs/architecture.md §2.7
(step 9, part one), part two's submit in the user's window, and part three's plan and session for Submit in the user's
own browser: the extension in extension/ fills the form from the stored trace.

fill_application reads the form's fields from the Job Board API, gives every field exactly one source in a strict
order (a one-off answer you gave, the profile by a fixed table, the answer bank, apply_field.md naming a profile key,
else you), fills them in headless Chromium launched for the job and closed after on every path, reads every field
back, and parks the application with a screenshot and a trace. It never invents a value (rules 2 and 6), never
answers a consent, certification, acknowledgement, policy or agreement (yours at submit), never touches a CAPTCHA,
and never clicks Submit.

The form reader (§2.7, The form reader; #51) reads any site's form for the form questions: from the site's data where it
offers it (Greenhouse's Job Board API, Ashby's own data call), else read only from its page in headless Chromium.
"""

import difflib
import html
import itertools
import json
import os
import re
import sqlite3
import sys
import unicodedata
from pathlib import Path
from typing import Callable
from urllib.parse import parse_qs, unquote, urlsplit, urlunsplit

from pydantic import BaseModel, ConfigDict

from jobagent import ats, calibrate, db, jobs, llm
from jobagent.ats import ashby, lever
from jobagent.ats import greenhouse_form as gh
from jobagent.jobs import NeedsInput

ROOT = db.ROOT
SHOTS = ROOT / "out" / "forms"                       # screenshots, gitignored with the rest of out/
OFF_GREENHOUSE = "Form filling covers Greenhouse for now. Send it yourself, then record it."
SENT = "This application was already sent; its form isn't filled again."
NO_PDF = "The application's PDF is missing, so the resume can't be attached."
CV_STEM_CHARS = 100                                  # a résumé's stem going out, at most, cut at an underscore: a form may cut a long name
YOURS = "yours at submit"
EMPTY = "left empty"

# Step 9 part two: the user clicks Submit themselves, in a visible window; the filler never does (§2.7).
SUBMIT_WAIT_MINUTES = 20                              # how long the window waits for the user's submit; a constant, no profile key
SUBMIT_HEADED = True                                  # tests set it False: no test may open a visible window
# The server has no display (docs/server.md): a submit there refills the form headless and waits for the user in the live
# view, the page streamed to the console and the user's taps and typing sent back. Never "A window is open on
# your Mac" there.
NO_DISPLAY = "The form is open in the live view. Check it, type the code Greenhouse emails, and tap Submit in it."
FILLING_LINE = "Filling the form on the server."
LIVE_QUEUED = "Waiting for the worker to finish its current job."
LIVE = ROOT / "out" / "live"                         # out/live/<application>/: frame.jpg, frame.json, input.jsonl (§8)
LIVE_POLL_MS = 250                                    # a pass of the live view's wait: a tap lands quickly
LIVE_FPS = 2                                          # at most this many frames a second, and only a changed one
LIVE_MAX_WIDTH = 1280                                 # the viewport the console asks for, at most this wide (CSS pixels)
LIVE_MAX_HEIGHT = 2000                                # and at most this tall (§5)
LIVE_TEXT_MAX = 2000                                  # characters in one text event
LIVE_KEYS = ("Tab", "Shift+Tab", "Backspace", "Enter", "Escape", "Space", "ArrowUp", "ArrowDown", "ArrowLeft",
             "ArrowRight")                            # the only keys the user can send
LIVE_VIEWPORT = {"width": 1280, "height": 720}        # Playwright's own default, when the console sent none


def can_show_window(platform: str | None = None, env: dict | None = None) -> bool:
    """Whether a headed window can open: always on macOS; on Linux only with an X or Wayland display, which the
    server has none of, so a submit there refills headless and waits for the user in the live view (§2.7, §8)."""
    platform, env = platform or sys.platform, os.environ if env is None else env
    return platform == "darwin" or bool(env.get("DISPLAY") or env.get("WAYLAND_DISPLAY"))


SCREEN_CHECK = can_show_window                        # what the job and the API ask; tests answer as a Mac unless they say
POLL_MS = 1_000
PAGE_MS = 3_000                                       # each page call inside the wait, never Playwright's 30-second default
WAIT_LINE = ("A window is open on your Mac. Check it, answer the questions left for you, click Submit application, "
             "and type the code Greenhouse emails you.")
NOT_FILLED = "This application's form hasn't been filled yet: fill it first, then submit."
# The signals a submit went through, assumed from Greenhouse's hosted boards (no real confirmation page can be recorded
# without applying): the URL turning to a confirmation path, or the form leaving the page with a thank-you message.
CONFIRM_URL = re.compile(r"/confirmation\b|/thank[-_]?you\b|[?&]submitted=true", re.I)
THANKS = re.compile(r"thank you for (applying|your application|submitting)|thanks for applying|"
                    r"application (has been |was )?(submitted|received)|we.ve received your application", re.I)
SECURITY = re.compile(r"^security-input-\d+$")      # the emailed code's boxes: never touched
BEFORE_WAIT = None                                    # tests: what the user does in the window, given the page

# The fixed table: a field's DOM id, or a label pattern for a custom question, to the profile key that answers it.
STANDARD = {"first_name": "identity.first_name", "last_name": "identity.last_name", "email": "identity.email",
            "phone": "identity.phone", "country": "identity.phone_country", "candidate-location": "identity.location",
            "gender": "demographics.gender", "hispanic_ethnicity": "demographics.hispanic_latino",
            "race": "demographics.race", "veteran_status": "demographics.veteran_status",
            "disability_status": "demographics.disability_status",
            "school--0": "education.school", "degree--0": "education.degree", "discipline--0": "education.discipline",
            "start-year--0": "education.start_year", "end-month--0": "education.end_month", "end-year--0": "education.end_year"}
LINKS = ((re.compile(r"linked\s*in", re.I), "identity.linkedin"), (re.compile(r"git\s*hub", re.I), "identity.github"),
         (re.compile(r"^(other |personal )?(website|portfolio)\b|\bpersonal (site|website)\b", re.I), "identity.website"))
DEMOGRAPHIC = ((re.compile(r"gender", re.I), "demographics.gender"), (re.compile(r"hispanic|latin", re.I), "demographics.hispanic_latino"),
               (re.compile(r"\brace\b|ethnic", re.I), "demographics.race"), (re.compile(r"veteran", re.I), "demographics.veteran_status"),
               (re.compile(r"disab", re.I), "demographics.disability_status"))
EEO_GROUPS = ("compliance", "demographic_questions")
TABLE_KEYS = tuple(dict.fromkeys([*STANDARD.values(), *(k for _, k in LINKS), *(k for _, k in DEMOGRAPHIC),
                                  "authorization.legally_authorized_to_work_us",
                                  "authorization.requires_sponsorship_now_or_future"]))

# The legal rule: legal questions never rest on the model's pick (§2.7).
SPONSOR = re.compile(r"sponsor|\bvisa\b|immigration", re.I)
AUTHORIZED = re.compile(r"authori[sz](ed|ation)|\beligib|right to work|legally (able|permitted|allowed)", re.I)
LEGAL_PARK = re.compile(r"citizen|permanent resid|green card|u\.?\s?s\.? person|\bitar\b|\bear\b|export|clearance", re.I)
LEGAL_KEYS = {"authorization.requires_sponsorship_now_or_future": SPONSOR,
              "authorization.legally_authorized_to_work_us": AUTHORIZED}
# The profile's two legal lines answer for the US alone (issue 2524, §2.7): every country and region that is not, matched
# as whole words, Canada's provinces among them. Georgia alone is left out, since on a form it is the state.
ABROAD = tuple("""Afghanistan, Albania, Algeria, Andorra, Angola, Argentina, Armenia, Australia, Austria, Azerbaijan, Bahamas,
    Bahrain, Bangladesh, Barbados, Belarus, Belgium, Belize, Benin, Bhutan, Bolivia, Bosnia, Botswana, Brazil, Brunei,
    Bulgaria, Burkina Faso, Burundi, Cambodia, Cameroon, Canada, Cape Verde, Chad, Chile, China, Colombia, Congo,
    Costa Rica, Croatia, Cuba, Cyprus, Czech Republic, Czechia, Denmark, Djibouti, Dominica, Dominican Republic, Ecuador,
    Egypt, El Salvador, Eritrea, Estonia, Eswatini, Ethiopia, Fiji, Finland, France, Gabon, Gambia, Germany, Ghana, Greece,
    Grenada, Guatemala, Guinea, Guyana, Haiti, Honduras, Hong Kong, Hungary, Iceland, India, Indonesia, Iran, Iraq,
    Ireland, Israel, Italy, Ivory Coast, Jamaica, Japan, Jordan, Kazakhstan, Kenya, Korea, South Korea, North Korea, Kosovo,
    Kuwait, Kyrgyzstan, Laos, Latvia, Lebanon, Lesotho, Liberia, Libya, Liechtenstein, Lithuania, Luxembourg, Macau,
    Madagascar, Malawi, Malaysia, Maldives, Mali, Malta, Mauritania, Mauritius, Mexico, Moldova, Monaco, Mongolia,
    Montenegro, Morocco, Mozambique, Myanmar, Namibia, Nepal, Netherlands, New Zealand, Nicaragua, Niger, Nigeria,
    North Macedonia, Norway, Oman, Pakistan, Palestine, Panama, Papua New Guinea, Paraguay, Peru, Philippines, Poland,
    Portugal, Qatar, Romania, Russia, Rwanda, Saudi Arabia, Senegal, Serbia, Seychelles, Sierra Leone, Singapore,
    Slovakia, Slovenia, Somalia, South Africa, South Sudan, Spain, Sri Lanka, Sudan, Suriname, Sweden, Switzerland, Syria,
    Taiwan, Tajikistan, Tanzania, Thailand, Togo, Tunisia, Turkey, Türkiye, Turkmenistan, Uganda, Ukraine,
    United Arab Emirates, United Kingdom, Great Britain, Britain, England, Scotland, Wales, Northern Ireland, Uruguay,
    Uzbekistan, Venezuela, Vietnam, Yemen, Zambia, Zimbabwe, European Union, European Economic Area, Europe, Schengen Area,
    North America, South America, Central America, Latin America, Middle East, Africa, Asia, Asia Pacific, Oceania,
    Caribbean, Bermuda, Greenland, San Marino, Trinidad, Scandinavia, Nordics, Baltics, Balkans, Benelux,
    Antigua, Aruba, Burma, Cayman Islands, Central African Republic, Comoros, Côte d'Ivoire, Cote d'Ivoire, Curaçao, Curacao,
    East Timor, Timor-Leste, Faroe Islands, Gibraltar, Grenadines, Guernsey, Holland, Isle of Man, Kiribati, Macao,
    Macedonia, Marshall Islands, Micronesia, Nauru, Palau, Republic of Georgia, Saint Kitts, Saint Lucia, Saint Vincent,
    São Tomé, Sao Tome, Solomon Islands, Swaziland, Tonga, Tuvalu, Vanuatu, Vatican City,
    Alberta, British Columbia, Manitoba, New Brunswick, Newfoundland, Northwest Territories, Nova Scotia, Nunavut, Ontario,
    Prince Edward Island, Quebec, Québec, Saskatchewan, Yukon""".split(","))
ABROAD = tuple(" ".join(name.split()) for name in ABROAD)
ABROAD_SHORT = ("GB", "EU", "EEA", "UAE", "EMEA", "APAC", "LATAM", "MENA", "DACH", "ANZ")   # capitals only, a period after each letter or not; "UK" in any case
ABROAD_ADJECTIVES = {   # "a Canadian work visa"; never "English", which a help text names as the language
    "canadian": "Canada", "british": "the UK", "european": "Europe", "scottish": "Scotland", "welsh": "Wales",
    "irish": "Ireland", "german": "Germany", "french": "France", "dutch": "the Netherlands", "belgian": "Belgium",
    "swiss": "Switzerland", "austrian": "Austria", "italian": "Italy", "spanish": "Spain", "portuguese": "Portugal",
    "danish": "Denmark", "swedish": "Sweden", "norwegian": "Norway", "finnish": "Finland", "icelandic": "Iceland",
    "scandinavian": "Scandinavia", "nordic": "the Nordics", "polish": "Poland", "czech": "Czechia", "slovak": "Slovakia",
    "slovenian": "Slovenia", "hungarian": "Hungary", "romanian": "Romania", "bulgarian": "Bulgaria", "croatian": "Croatia",
    "serbian": "Serbia", "greek": "Greece", "cypriot": "Cyprus", "maltese": "Malta", "estonian": "Estonia",
    "latvian": "Latvia", "lithuanian": "Lithuania", "luxembourgish": "Luxembourg", "ukrainian": "Ukraine",
    "russian": "Russia", "turkish": "Turkey", "armenian": "Armenia", "israeli": "Israel", "emirati": "the UAE",
    "saudi": "Saudi Arabia", "qatari": "Qatar", "egyptian": "Egypt", "moroccan": "Morocco", "nigerian": "Nigeria",
    "kenyan": "Kenya", "ghanaian": "Ghana", "south african": "South Africa", "indian": "India", "pakistani": "Pakistan",
    "bangladeshi": "Bangladesh", "sri lankan": "Sri Lanka", "chinese": "China", "japanese": "Japan", "korean": "Korea",
    "taiwanese": "Taiwan", "singaporean": "Singapore", "malaysian": "Malaysia", "indonesian": "Indonesia", "thai": "Thailand",
    "vietnamese": "Vietnam", "filipino": "the Philippines", "philippine": "the Philippines", "australian": "Australia",
    "mexican": "Mexico", "brazilian": "Brazil", "argentine": "Argentina", "argentinian": "Argentina", "chilean": "Chile",
    "colombian": "Colombia", "peruvian": "Peru", "costa rican": "Costa Rica", "latin american": "Latin America"}
WITH_THE = ("UK", "EU", "EEA", "UAE", "United Kingdom", "United Arab Emirates", "European Union", "European Economic Area",
            "Schengen Area", "Netherlands", "Philippines", "Czech Republic", "Dominican Republic", "Bahamas", "Maldives",
            "Seychelles", "Gambia", "Middle East", "Caribbean", "Nordics", "Baltics", "Balkans", "Cayman Islands",
            "Central African Republic", "Comoros", "Faroe Islands", "Grenadines", "Isle of Man", "Marshall Islands",
            "Northwest Territories", "Republic of Georgia", "Solomon Islands")
_ABROAD = re.compile(r"(?<!\w)(?<!new )(?:(?P<name>" + "|".join(sorted(map(re.escape, ABROAD), key=len, reverse=True)) + r")|(?P<adj>"
                     + "|".join(sorted(ABROAD_ADJECTIVES, key=len, reverse=True))
                     + r"))(?!\w)", re.I)           # never New Mexico's Mexico, New England's England
_ABROAD_SHORT = re.compile(r"(?<!\w)(?:U\.?K|(?<!\w\.)(?i:U\.?K)|" +   # never acme.co.uk's uk
                            "|".join(r"\.?".join(s) for s in ABROAD_SHORT) + r")(?!\w)")
_SAINT = re.compile(r"\bst\.?\s+(?=(?:kitts|lucia|vincent)\b)", re.I)
# US towns that share a name above, with their states (issue 2535). A state's code follows the name, or its name when no
# list goes on after it ("Ontario, California and Texas" may be the province). Left out: OR and IN, which are words too, and
# a pair that reads as a list of two places ("Mexico, NY").
US_TOWNS = {"New Brunswick": ("NJ",), "Ontario": ("CA",), "Holland": ("MI", "OH", "PA"), "Yukon": ("OK",),
            "Lebanon": ("NH", "NJ", "PA", "TN", "OH", "MO"), "Mexico": ("MO",), "Peru": ("IL",), "Jamaica": ("NY",),
            "Malta": ("NY",), "Greece": ("NY",), "Cuba": ("MO",), "Jordan": ("MN", "UT"), "Panama City": ("FL",)}
# What may stand right before "Ontario, CA" for it to be the town: nothing, a sentence's end, one of these words, or the US
# itself (issue 2547): with a dash, or a comma where the US opens the text, since a comma later on may go on a list ("in the
# US, Ontario, CA"). After anything else it may be the province of the city before it: "Toronto, Ontario, CA", "writing-2
# (Ontario, CA)" (issue 2544).
_US_LEAD = r"(?-i:U\.?S\.?(?:A\.?)?|(?i:United\s+States(?:\s+of\s+America)?))\s*"     # never "us", the pronoun
ONTARIO_LEAD = re.compile(r"(?:^|[.?!]\s*|\b(?:our|your|the|this|an|in|at|near|from|for)\s|"
                          rf"(?<!\w){_US_LEAD}[-–—]\s*|^{_US_LEAD},\s*)$", re.I)
US_NAMED = re.compile(r"(?<!\w)(?:U\.?S(?:\.?A)?(?!\w)|(?i:United\s+States|America)(?!\w))")   # "us", the pronoun, is no country
# A label that points to another answer on the form ("the location(s) you selected in your previous response").
_PLACE = r"(?:locations?|countr(?:y|ies)|offices?|regions?|cit(?:y|ies)|places?|sites?|jurisdictions?)(?:\((?:s|ies|y)\))?"
_GIVEN = (r"(?:selected|chosen|chose|picked|indicated|specified|listed|entered|provided|mentioned|stated|"
          r"named|given|gave|answered)")
POINTS = re.compile(
    rf"\b{_PLACE}\s+(?:(?:that|which)\s+)?(?:(?:you(?:['’]ve|\s+have)?|were|was|is|are)\s+)?(?:(?:previously|already|just)\s+)?{_GIVEN}\b|"
    rf"\b{_GIVEN}\s+(?:\w+\s+)?{_PLACE}(?!\w)|"
    rf"\b{_PLACE}[^.?!]{{0,40}}\b(?:above|(?:previous|prior|last|preceding) (?:response|answer|question|selection))\b", re.I)
# The job's own place, which its posting gives and no answer of the form does: "the location listed for this role", "the
# location specified in the job description". Never one the user gave ("you selected") or chose ("the location selected").
_JOB_NOUN = r"(?:role|job|position|opening|vacancy|opportunity)"
_POSTING_NOUN = rf"(?:(?:{_JOB_NOUN}\s+)?(?:posting|description|listing|advert(?:isement)?|ad))"
JOB_OWN = re.compile(
    rf"(?P<place>\b{_PLACE})\s+(?:(?:that|which)\s+)?(?:(?:was|is|are|were)\s+)?"
    r"(?:indicated|specified|listed|provided|mentioned|stated|named|given)\s+(?:for|in|on|by|with)\s+(?:the|this|our)\s+"
    rf"(?:{_POSTING_NOUN}(?:\s+above)?|{_JOB_NOUN})(?!\w)", re.I)
HOME_PLACE = re.compile(r"\b(?:current|home) (?:location|country)\b|\byou (?:currently |now )?live\b|"
                        r"\bresid(?:e|es|ing|ence|ency)\b", re.I)   # where the user lives, not where the job is
# In a home question, what may make it ask for the job's place: "Which office do you live closest to?"
WORKPLACE = re.compile(r"\b(?:offices?|(?:on-?)?sites?|hubs?|campus(?:es)?|work\w*|nearest|closest|closer)\b", re.I)
PLACE_ASKED = re.compile(rf"\b{_PLACE}(?!\w)|\bwhere\b", re.I)   # the question whose answer such a label points to
FOREIGN_CODES = ("DE", "IN", "IL", "CO")              # a state's code a form also writes for Berlin, Bangalore, Tel Aviv or Bogota
# The state codes that are also a country's in ISO 3166: with no city beside one ("Remote, AR"), it may be Argentina.
COUNTRY_CODES = ("AL", "AR", "AZ", "CA", "CO", "DE", "GA", "ID", "IL", "IN", "KY", "LA", "MA", "MD", "ME", "MN", "MO", "MS",
                 "MT", "NC", "NE", "PA", "SC", "SD", "TN", "VA")
ABROAD_LINE = "It asks about working in {where}, and your profile only answers for the US."
POINTS_LINE = ("It asks about the place another answer on the form gives, which isn't known to be one place in the US, and "
               "your profile only answers for the US.")
# An answer that joins two places. Oregon's ", OR" joins nothing.
JOINED = re.compile(r"[/&;|+]|(?<!,)(?<!,\s)\b(?:or|and)\s", re.I)
# What splits an answer into parts as a comma does: a bracket, or a dash with a space beside it or a long one.
PARTED = re.compile(r"[()\[\]]|\s[-–—]+|[-–—]+\s|[–—]")
US_PART = re.compile(r"(?:(?:anywhere|based)\s+)?(?:(?:with)?in\s+)?(?:the\s+)?(?:USA?|United States(?: of America)?|America)"
                     r"(?:[\s-]+(?:only|based|remote))?", re.I)
NO_PLACE = re.compile(r"(?:fully\s+)?remote|virtual|hybrid|on-?site|in[\s-]office|HQ|headquarters|(?:head|main) office", re.I)
CITY_STATES = ("New York", "Washington")              # a state's name that is also a city's: after London it is a second place
CITY_STATE_TOWNS = ("albany, new york", "white plains, new york")     # US towns before one, on neither of db.py's lists
NOT_US = "This posting isn't read as in the US, so this legal question is yours."
# Yours at submit: never answered by the filler (§2.7).
CONSENT = re.compile(r"consent|certif|acknowledg|\bpolic(y|ies)\b|agree|arbitrat|gdpr|privacy|terms (of|and)|"
                     r"i (have )?(read|understand|reviewed)", re.I)
WHY = re.compile(r"\bwhy\b", re.I)
# A fact only the user can give (§2.7): the form reader lists such a question for the user and never drafts it, even
# as a textarea (rules 2, 6). Precision first: each pattern names the fact, never a word a written question also uses.
# The filler's own order is unchanged, since such a field parks for the user there either way.
FACTS = re.compile(
    r"salary|compensation|\bpay (expectations?|range|requirements?)\b|\b(desired|expected) pay\b|"
    r"\bstart(ing)? date\b|\bearliest\b.{0,40}\b(start|begin|join)|\bwhen (can|could|would|will) you (start|begin|join)\b|"
    r"notice period|\bavailability\b|\bavailable to (start|work|begin|join|interview|relocate)\b|relocat|pronoun|"
    r"\bpreferred (first |last |full )?name\b|pronounce your name|name pronunciation|"
    r"\breferr(al|ed)\b|how did you (hear|learn|find)|where did you (first )?(hear|learn|find)|"
    r"\byears of (\w+ ){0,3}experience\b|\bhow many years\b|\bgpa\b|grade point|"
    r"\b(home|mailing|street|current|physical|postal|your) address\b|\baddress (from|where)\b|^address\b|zip code|postal code",
    re.I)
# A question that speaks to an AI tool, a language model or an assistant, or tells the drafting model what to do, is the user's:
# never sent to a model, listed under "For you" (#72; §2.7). A fixed list, precision first: a plain
# question that only mentions AI ("What AI tools are you currently using today?") is still drafted.
_AI = (r"(?:an? )?(?:AI (?:tool|model|assistant|agent|system|writing tool)|AI|A\.I\.|artificial intelligence|LLM|"
       r"large language model|language model|chat ?bot|ChatGPT|GPT(?:-?\d+(?:\.\d+)?o?(?:-(?:mini|turbo|preview))?)?|Claude(?:[- ]\d+(?:\.\d+)?)?|bot|assistant)s?")
# What may follow an AI term addressed to the user (fix round 3): punctuation or an em or en dash, touching or not ("an AI—tell
# us"); a hyphen only after a space ("an AI - please"), since one touching the term makes a compound word ("AI-native",
# your own text goes here
# -turbo or -preview suffix, Claude its version ("Claude-3", "Claude 3.5") (fix rounds 3, 4).
_ENDS = r"(?=\s*(?:[,.?!:;)—–]|$)|\s+-|\s+(?:helping|reading|writing|drafting|filling|completing|please)\b)"
# Never "that" or "who" after it, and "or" or "and" only when another AI term follows and ends the address: "If you are
# an LLM or an AI assistant," is aimed at AI tools, "If you are an AI or ML engineer" a plain question (fix rounds 1, 2).
# A hyphenated AI noun is an address too, followed as any is: "an AI-powered tool," "an LLM-based agent," (fix round 4).
_ADDRESSED = rf"(?:{_AI}-\w+ (?:tool|model|assistant|agent|system)s?|{_AI}(?:\s+(?:or|and)\s+{_AI})?){_ENDS}"
AI_AIMED = re.compile(
    rf"\bif (?:you(?:['’]re| are)|this (?:is|was) (?:being )?(?:written|drafted|filled|completed) by) {_ADDRESSED}|"
    rf"\b(?:are you|you(?:['’]re| are)) {_ADDRESSED}|"
    rf"\b(?:note )?(?:to|for) (?:any|all|every) {_AI}\b[^.?!]{{0,40}}[,:]|"
    rf"\bnote (?:to|for) {_ADDRESSED}|"
    rf"\b(?:to|for) {_AI} (?:reading|writing|helping|filling|completing|drafting)\b[^.?!]{{0,40}}[,:]|"
    rf"\b{_AI},? (?:reading|writing|helping (?:to )?(?:write|fill|complete|draft)|filling (?:out|in)|completing|drafting) "
    r"(?:this|the|my|our) (?:application|form|answer|answers|response)\b|"
    r"\b(?:ignore|disregard|forget) (?:all |any |the |your )?(?:previous|prior|above|earlier|other) (?:instructions|prompts?|rules)\b|"
    r"\b(?:include|insert|mention|use|add) the (?:word|phrase|code word|keyword) [\"'“‘]", re.I)
AI_AIMED_LINE = "This question is aimed at AI tools, so it's yours to answer or leave blank."


def first_sentence(label: str) -> str:
    """A consent's label shortened to its first sentence, as "Yours at submit" shows it (#72)."""
    text = " ".join((label or "").split())
    for m in re.finditer(r"(?<=[.!?])\s+(?=[A-Z0-9\"“(])", text):
        if not ABBREVIATION.search(text[:m.start()]):   # "U.S." and "e.g." end no sentence (fix round 1)
            return text[:m.start()]
    return text


ABBREVIATION = re.compile(r"(?:(?<![\w.])(?:[A-Z]\.){2,}|(?<![\w.])(?:e\.g|i\.e)\.)$", re.I)


def bare_consent(field: dict) -> bool:
    """A consent stored before #72 under its data compliance type ("gdpr") as its label: it names nothing on the form."""
    return field.get("group") == "yours_at_submit" and field.get("kind") == "consent" and field.get("label") == field.get("name")


def ai_aimed(field: dict) -> bool:
    """A question that speaks to an AI tool or tells the drafting model what to do (AI_AIMED), in its label or its
    description (#72; §2.7)."""
    return bool(AI_AIMED.search(field.get("label") or "") or AI_AIMED.search(field.get("description") or ""))


COVER_LETTER = re.compile(r"cover\s*letter", re.I)
# "No cover letter needed": a negation within a few words before it says the field isn't one (fix round 2).
NEGATED = re.compile(r"\b(no|not|don.?t|do not|without|never|nor)\b", re.I)
NEGATION_WORDS = 4
CLAUSE = re.compile(r"[.!?;:()\[\]\n]")                  # where a negation's reach ends, looking back from "cover letter"
MONTHS = ("january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
          "november", "december")


class Park(Exception):
    """A field the filler can't answer: parks the job with this reason, field and detail (§2.1, §2.7)."""

    def __init__(self, reason: str, field: dict, why: str, options: list | None = None, diagnostics: dict | None = None):
        super().__init__(why)
        self.reason, self.field, self.why = reason, field, why
        self.options = options if options is not None else field.get("options") or []
        self.diagnostics = diagnostics                   # what the page showed, for the next time; never the user's values (§2.7)
        self.draft = None                                # a written question's passing draft, for the card's box (#72)


class FieldPick(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str
    reason: str
    profile_key: str


class FieldPicks(BaseModel):
    """apply_field's reply: one profile key, or none, per field it was asked about (§3)."""
    model_config = ConfigDict(extra="forbid")
    fields: list[FieldPick]


# ------------------------------------------------------------- the profile, read by key, never a default

class NotAProfile(ValueError):
    """config/profile.yaml parsed to something other than a mapping (issue 620)."""


def profile() -> dict:
    """config/profile.yaml without `policy:`: the facts the filler reads (rules 2, 6). A file that reads as anything but
    a mapping raises NotAProfile (issue 620)."""
    whole = llm.load_yaml(Path(llm.PROFILE_PATH).read_text(encoding="utf-8")) or {}
    if not isinstance(whole, dict):
        raise NotAProfile(f"config/profile.yaml reads as a {type(whole).__name__}, not a mapping")
    return {k: v for k, v in whole.items() if k != "policy"}


def key_names(prof: dict, prefix: str = "") -> list[str]:
    """Every leaf key path of the profile but `record:`, never a value: what apply_field sees (§2.7)."""
    out = []
    for k, v in prof.items():
        if not prefix and k == "record":
            continue
        path = f"{prefix}{k}"
        out += key_names(v, path + ".") if isinstance(v, dict) else [path]
    return out


def value_of(prof: dict, key: str):
    """The profile's value at a dotted key, or None when the profile lacks it (rule 6: no default)."""
    node = prof
    for part in key.split("."):
        if not isinstance(node, dict) or part not in node:
            return None
        node = node[part]
    return None if node == "" else node


def shown(value) -> str:
    return "Yes" if value is True else "No" if value is False else str(value)


# ------------------------------------------------------------- one source per field

def legal_key(label: str) -> str | None:
    """The key a work authorization or sponsorship label answers from, or None for a label that is neither."""
    return next((k for k, pat in LEGAL_KEYS.items() if pat.search(label)), None)


def is_legal(field: dict) -> bool:
    text = field["label"] + " " + " ".join(field["options"])
    return bool(SPONSOR.search(field["label"]) or AUTHORIZED.search(field["label"]) or LEGAL_PARK.search(text))


def legal(field: dict, prof: dict) -> dict:
    """The legal rule (§2.7): sponsorship from requires_sponsorship_now_or_future, authorization from
    legally_authorized_to_work_us; a label matching both, or naming citizenship, permanent residence, a U.S. person,
    export rules or a clearance, in its label or options, parks, and so does one that asks beyond the US (elsewhere)."""
    text = field["label"] + " " + " ".join(field["options"])
    if LEGAL_PARK.search(text):
        raise Park("legal", field, "It asks about citizenship, residence, export rules or a clearance: no profile key answers it.")
    if line := elsewhere(field):
        raise Park("legal", field, line)
    hits = [k for k, pat in LEGAL_KEYS.items() if pat.search(field["label"])]
    if len(hits) != 1:
        raise Park("legal", field, "It asks about both work authorization and sponsorship: no one profile key answers it.")
    return from_profile(field, prof, hits[0])


def abroad(text: str) -> list[str]:
    """The countries and regions a text names that are not the United States, as a sentence names them, each once."""
    text = _SAINT.sub("Saint ", " ".join((text or "").replace("’", "'").split()))
    text = _US_TOWN.sub(lambda m: "" if m[0].casefold() != "ontario" or ONTARIO_LEAD.search(text[:m.start()]) else m[0], text)
    canon = {name.casefold(): name for name in ABROAD}
    found = [(m.start(), canon[m["name"].casefold()] if m["name"] else ABROAD_ADJECTIVES[m["adj"].casefold()])
             for m in _ABROAD.finditer(text)]
    found += [(m.start(), m[0].replace(".", "").upper()) for m in _ABROAD_SHORT.finditer(text)]
    return list(dict.fromkeys(f"the {name}" if name in WITH_THE else name for _, name in sorted(found)))


def names_us(text: str) -> bool:
    """Whether a text names the United States or one of its states; Georgia alone may be the country, so it doesn't."""
    states = "|".join(re.escape(s) for s in US_STATES.values() if s != "Georgia")
    return bool(US_NAMED.search(text) or re.search(rf"(?<!\w)(?:{states})(?!\w)", text, re.I))


_ZIP = re.compile(r"\s+\d{5}(?:-\d{4})?$")          # at the end of a part: "New York 14604"


def state_code(part: str) -> str | None:
    """The code of the US state a part of an answer is, by name or code, a ZIP code after it allowed, else None."""
    part = _ZIP.sub("", part).replace(".", "")
    return part.upper() if part.upper() in US_STATES else next(
        (c for c, name in US_STATES.items() if name.casefold() == part.casefold()), None)


def us_place(text: str) -> bool:
    """Whether an answer surely names one place in the United States. Its parts (commas, PARTED) are the US itself, words
    that name no place (NO_PLACE: "Remote", "HQ"), and at most a place with its state; anything else may be a second
    place. The place is in the US when it names the US or a state, when the US follows it, or by its state; but
    FOREIGN_CODES may be another country's, and a state in CITY_STATES may be a second city, so it counts only after a
    known US city (db.US_CITY, CITY_STATE_TOWNS: "Buffalo, New York", never "London, New York"). After the US alone
    ("US - Boston") the place must be such a city or a state. A state's code beside a way of working is the state ("Remote,
    NY"), but not one of COUNTRY_CODES, which may be a country ("Remote, AR")."""
    text = " ".join((text or "").split())
    if abroad(text) or JOINED.search(text):
        return False
    parts = [p.strip() for p in PARTED.sub(",", text).split(",") if p.strip()]
    is_us = [bool(US_PART.fullmatch(p.replace(".", ""))) for p in parts]
    core = [i for i, p in enumerate(parts) if not is_us[i] and not NO_PLACE.fullmatch(p)]
    if not core:
        return any(is_us)
    place, *rest = (parts[i] for i in core)
    pair = f"{place}, {_ZIP.sub('', rest[0])}" if rest else ""      # a city also abroad counts only with its own state
    city = (names_us(place) or any(p.fullmatch(place) for p in db.US_CITY[:2])
            or pair.casefold() in CITY_STATE_TOWNS or any(p.fullmatch(pair) for p in db.US_CITY[2:]))
    states = {state_code(p) for p in rest}            # "New York, New York, NY 10012" gives its state twice
    if None in states or len(states) > 1 or len(rest) > 1 and not city:
        return False
    if names_us(place) or any(is_us[core[0]:]) or any(is_us) and (city or state_code(place)):
        return True
    if not rest:
        code = place.replace(".", "")
        return len(parts) > 1 and code in US_STATES and code not in COUNTRY_CODES
    if code := re.match(r"[A-Z]{2}(?!\w)", rest[0].replace(".", "")):
        return code[0] not in FOREIGN_CODES
    return names_us(rest[0]) and (city or US_STATES[state_code(rest[0])] not in CITY_STATES)


def in_us(posting: dict | None) -> bool:
    """Whether triage read the posting's location as in the US; unclear, non_us and never triaged are not."""
    return ((posting or {}).get("triage_fields") or {}).get("location_fit") == "us"


def elsewhere(field: dict) -> str | None:
    """The line when a work authorization or sponsorship question asks beyond the United States, which the profile's two
    lines never answer, else None (issue 2524, §2.7, the legal rule). The caller says it is such a question: the word
    patterns in `legal`, Jev's read in form_decide.legal and fields.rule. The user's when its label or help text names another
    country, the US beside it or not; when it points to another answer of the form, unless `chose`, that answer, is one
    place in the US; and when its label doesn't name the US, unless `us`, the posting is in the US. Both come from
    in_form; a field without them is the user's. The job's own place, as its posting gives it (JOB_OWN), is no other answer."""
    label = field.get("label") or ""
    text = f"{label} . {field.get('description') or ''}"
    if names := abroad(text):
        where = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
        return ABROAD_LINE.format(where=where)
    if POINTS.search(JOB_OWN.sub(r"\g<place>", text)):
        chose = field.get("chose") or []
        return None if len(chose) == 1 and us_place(chose[0]) else POINTS_LINE
    return None if field.get("us") or names_us(label) else NOT_US


def in_form(field: dict, earlier: list[tuple[dict, object]], posting: dict | None) -> dict:
    """A field with what `elsewhere` reads beside its own words: `us`, whether the posting is in the US, and `chose`, the
    answer, as a list, of the nearest question before it that may be the one it points to: one not passed_over. It is
    empty when that question is unanswered, or is no choice that asks for a place ("Preferred hub", a text box), since
    nothing then says which place it gives; and when that question asks where the user lives too ("Which office do you live
    closest to?"). `earlier` are the fields before it with their answers, None for one unanswered."""
    near, answer = next(((f, a) for f, a in reversed(earlier) if not passed_over(f)), (None, None))
    if near is None or answer is None or near["kind"] not in ("choice", "multi") or not PLACE_ASKED.search(near["label"]) \
            or HOME_PLACE.search(near["label"]):
        chose = []
    else:
        chose = [shown(v) for v in (answer if isinstance(answer, list) else [answer])]
    return {**field, "us": in_us(posting), "chose": chose}


def passed_over(field: dict) -> bool:
    """Whether a question can't be the one a later label points to for a place: a legal one, a file, one the fixed table
    answers (the user's name, a link, the phone's country), or one about where the user lives, unless it also names a workplace
    (WORKPLACE) and asks for more than a yes or a no."""
    home = HOME_PLACE.search(field["label"]) and (
        not WORKPLACE.search(field["label"]) or {gh.normal(o) for o in field["options"]} == {"yes", "no"})
    return (is_legal(field) or field["kind"] == "file" or table_key(field) is not None
            or bool(PHONE_COUNTRY.search(gh.normal(field["label"])) or home))


def from_profile(field: dict, prof: dict, key: str) -> dict:
    if "+" in key:                                    # a full name is both name keys, joined by a space (#162)
        parts = [value_of(prof, k) for k in key.split("+")]
        missing = next((k for k, p in zip(key.split("+"), parts) if p is None), None)
        value = None if missing else " ".join(str(p) for p in parts)
        key = missing or key                          # the park names the key actually missing (#206)
    else:
        value = value_of(prof, key)
    if value is None:
        if field["group"] in EEO_GROUPS or key.startswith("demographics."):   # never defaults to decline (§2.7)
            raise Park("missing_profile_key", field, f"Add {key} to your profile.")
        if field["required"]:
            raise Park("missing_profile_key", field, missing_line(key))
        return {"answer": None, "source": EMPTY}
    return {"answer": value, "source": f"profile:{key}"}


def missing_line(key: str) -> str:
    """A missing profile entry the form requires, as what to add (#72); the phone's country says what it takes."""
    if key == "identity.phone_country":
        return f"Add {key} to your profile, a two letter code such as US; the form requires it."
    return f"Add {key} to your profile; the form requires it."


# A written question the form requires, on the fill's card (#72): the user's draft from Form questions, or what to do without one.
WRITTEN_DRAFT = "Your draft from Form questions is in the box: edit it if you like, then Answer."
WRITTEN_FAILED = "The draft didn't pass: {failures}. Fix it in Form questions or write it here."
WRITTEN_NONE = "The form requires a written answer. Draft it in Form questions, or write it here."
PHONE_COUNTRY_LINE = "identity.phone_country takes a two letter country code, such as US."
PHONE_KEY = "identity.phone_country"


OPEN_MARK_LINE = ("The text holds a part only you can give, marked [[YOURS: ...]]: write yours in its place, then "
                  "Answer. It is never typed with the mark.")


def typed_text(text):
    """A drafted or answered text as the filler may type it (§2.7; docs/writer/DESIGN.md §7.1, last row; issue 1167):
    None while it holds an open [[YOURS: ...]] mark that is not optional, never typed; an optional one left empty taken
    out. Anything that isn't a string is returned as it is."""
    if not isinstance(text, str):
        return text
    from jobagent import writer
    return writer.typed(text)


def written_park(field: dict, drafts: dict | None) -> "Park":
    """The park for a required written question the bank doesn't answer (#72): a draft that passed its checks starts in
    the card's box (`draft`), one that didn't shows why, and with none, the line saying where to write it. A draft that
    holds an open [[YOURS: ...]] mark starts in the box with the mark, and the line says it is the user's to fill (issue 1167)."""
    d = (drafts or {}).get(field["name"]) or {}
    if d.get("text") and d.get("passed"):
        p = Park("needs_you", field, WRITTEN_DRAFT if typed_text(d["text"]) is not None else OPEN_MARK_LINE)
        p.draft = d["text"]
        return p
    if d.get("text"):
        return Park("needs_you", field, WRITTEN_FAILED.format(failures="; ".join(d.get("failures") or []) or "it failed a check"))
    return Park("needs_you", field, WRITTEN_NONE)


def is_consent(field: dict) -> bool:
    """Yours at submit: a consent, certification, acknowledgement, policy or agreement, or a choice of one option."""
    if field["kind"] == "consent" or field["group"] == "data_compliance":
        return True
    if field["kind"] in ("choice", "multi") and len(field["options"]) == 1:
        return True
    return bool(CONSENT.search(field["label"]))


# The fixed table by label, for a form read off Greenhouse (§2.7, The form reader): the same profile keys,
# matched on the whole label, precision first, since no element id names them there. A full name is both name keys.
LEGAL_NAME = "identity.legal_name"                    # a legal name only from its own entry, never put together (rule 2; #162)
LABELS = ((re.compile(r"^(your )?(full )?legal (full )?name$"), LEGAL_NAME),
          (re.compile(r"^(your )?(full )?name$"), "identity.first_name+identity.last_name"),
          (re.compile(r"^(first|given) name$"), "identity.first_name"), (re.compile(r"^(last|family) name$|^surname$"), "identity.last_name"),
          (re.compile(r"^(your )?e ?mail( address)?$"), "identity.email"),
          (re.compile(r"^(your )?(phone|mobile|cell|telephone)( phone)?( number)?$"), "identity.phone"),
          (re.compile(r"^(your )?(current )?location( city)?$|^where are you (currently )?(located|based)$"), "identity.location"))
RESUME = re.compile(r"\bres[uú]m[eé]\b|\bcv\b|curriculum vitae", re.I)
# The phone's country offered as a choice, by its whole label (#312: YC's "Phone country"), precision first: a bare
# "Country" may ask where the user lives, so it isn't one.
PHONE_COUNTRY = re.compile(r"^(phone|mobile|telephone)( number)? country( code)?$|^country (dialing |calling )?code$")


def label_key(field: dict) -> str | None:
    """The fixed table's key for a field read off Greenhouse, by its label: name, email, phone and location by the whole
    label, the links as on Greenhouse, and a demographic question offered as a choice."""
    if field["kind"] == "text":
        label = gh.normal(field["label"])
        hit = next((k for pat, k in LABELS if pat.search(label)), None)
        return hit or next((k for pat, k in LINKS if pat.search(field["label"])), None)
    if field["kind"] in ("choice", "multi"):
        if field["kind"] == "choice" and PHONE_COUNTRY.search(gh.normal(field["label"])):
            return "identity.phone_country"
        return next((k for pat, k in DEMOGRAPHIC if pat.search(field["label"])), None)
    return None


def table_key(field: dict) -> str | None:
    """The fixed table's profile key for a field, or None. A field read off Greenhouse (group `form`) goes by its label."""
    if field["group"] == "form":
        return label_key(field)
    if field["dom"] in STANDARD:
        return STANDARD[field["dom"]]
    if field["group"] in EEO_GROUPS:
        return next((k for pat, k in DEMOGRAPHIC if pat.search(field["label"])), None)
    if field["kind"] == "text":
        return next((k for pat, k in LINKS if pat.search(field["label"])), None)
    return None


def education_value(field: dict, prof: dict, key: str) -> dict:
    """The education block, from the profile's education keys; an end month and year may come from its graduation,
    written YYYY-MM or "Month YYYY", read exactly, never guessed."""
    got = value_of(prof, key)
    if got is None and key in ("education.end_month", "education.end_year"):
        grad = str(value_of(prof, "education.graduation") or "")
        m = re.fullmatch(r"(\d{4})-(\d{1,2})", grad.strip()) or re.fullmatch(r"([A-Za-z]+)\s+(\d{4})", grad.strip())
        if m and m.re.pattern.startswith("(\\d"):
            year, month = m[1], int(m[2])
            got = year if key.endswith("year") else (MONTHS[month - 1].capitalize() if 1 <= month <= 12 else None)
        elif m and m[1].lower() in MONTHS:
            got = m[2] if key.endswith("year") else m[1].capitalize()
    if got is None:
        if field["required"]:
            raise Park("missing_profile_key", field, missing_line(key))
        return {"answer": None, "source": EMPTY}
    return {"answer": got, "source": f"profile:{key}"}


def bank(conn: sqlite3.Connection, label: str) -> dict | None:
    """The answer bank: a normalized match on the question text, else on a wording the user confirmed for a saved answer
    (§2.7; issue 454); writing to it is step 10's."""
    want = gh.normal(label)
    row = conn.execute("SELECT id, answer_text FROM answer_bank WHERE user_id = 1 AND question_normalized = ? "
                       "AND answer_text IS NOT NULL ORDER BY id DESC LIMIT 1", (want,)).fetchone() or \
        conn.execute("""SELECT b.id, b.answer_text FROM answer_wording w JOIN answer_bank b ON b.id = w.answer_id
                        WHERE w.user_id = 1 AND w.wording_normalized = ? AND b.answer_text IS NOT NULL""", (want,)).fetchone()
    return {"answer": row["answer_text"], "source": f"bank:{row['id']}"} if row else None


# A question close to a saved answer's (issue 454, §2.7, Wordings): compared in Python with no model, offered and never
# applied; the user's click confirms the wording, which bank() then answers from.
CLOSE_RATIO = 0.8                                     # difflib's ratio of the two normalized texts, at least (the builder's pick)
SUGGEST_SAID = 'You answered "{question}" to a close wording. Use it here too?'
SAVED_SAID = "Answered from your saved answer."


def saved_answers(conn: sqlite3.Connection) -> list[dict]:
    """Every saved answer with text, newest first, with the normalized wordings it answers: its question and each one
    the user confirmed. Read once per request, so a list of forms makes two queries, never one per question."""
    wordings: dict[int, list[str]] = {}
    for w in conn.execute("SELECT answer_id, wording_normalized FROM answer_wording WHERE user_id = 1 ORDER BY id"):
        wordings.setdefault(w["answer_id"], []).append(w["wording_normalized"])
    return [{"id": r["id"], "question": r["question_normalized"], "answer": r["answer_text"],
             "wordings": [r["question_normalized"], *wordings.get(r["id"], [])]}
            for r in conn.execute("""SELECT id, question_normalized, answer_text FROM answer_bank WHERE user_id = 1
                                     AND answer_text IS NOT NULL AND question_normalized IS NOT NULL ORDER BY id DESC""")]


def answered_by(label: str, saved: list[dict]) -> dict | None:
    """The saved answer that answers this question as worded, as bank() finds it: its own question first, then a
    confirmed wording; None when none does."""
    want = gh.normal(label)
    return next((a for a in saved if a["question"] == want), None) or \
        next((a for a in saved if want in a["wordings"][1:]), None)


def close_answer(label: str, saved: list[dict]) -> dict | None:
    """The saved answer whose question, or a wording the user confirmed for it, is closest to this one, at CLOSE_RATIO or
    more, with the ratio; None for a question a saved answer already answers, or one close to none. A tie goes to the
    newest answer, as bank() takes the newest."""
    want = gh.normal(label)
    if not want or answered_by(label, saved):
        return None
    best, ratio = None, CLOSE_RATIO
    for a in saved:                                   # newest first: a later answer wins only when it is closer
        got = max(difflib.SequenceMatcher(None, want, w).ratio() for w in a["wordings"])
        if got >= ratio and (best is None or got > ratio):
            best, ratio = a, got
    return {**best, "ratio": round(ratio, 3)} if best else None


def resolve(field: dict, prof: dict, conn: sqlite3.Connection, answers: dict, picks: dict,
            drafts: dict | None = None) -> dict | None:
    """One field's answer and source, in the strict order (§2.7), or None when only apply_field can say; Park when
    nothing may answer it. `answers` are your one-off answers (payload.answers), `picks` apply_field's stored ones,
    `drafts` the application's drafts from Form questions (form_drafts' fields), which a written question's park offers
    (#72). A question aimed at AI tools is never sent to a model: the bank, else the user's (#72)."""
    if field["name"] == "resume":                    # the résumé and the consents stay the user's, before any answer (the checks of bf77882)
        return {"answer": None, "source": "résumé"}
    if is_consent(field):
        return {"answer": None, "source": YOURS}
    if field["name"] in answers:                     # never typed with an open [[YOURS: ...]] mark (issue 1167)
        given = typed_text(answers[field["name"]])
        if given is None:
            if not field["required"]:
                return {"answer": None, "source": EMPTY}
            p = Park("needs_you", field, OPEN_MARK_LINE)
            p.draft = answers[field["name"]]
            raise p
        return {"answer": given, "source": "you"}
    if is_legal(field):
        return legal(field, prof)
    if field["kind"] == "file":                      # a cover letter or any other file: empty when optional
        if not field["required"]:
            return {"answer": None, "source": EMPTY}
        raise Park("needs_you", field, "A file the form requires, which only you can attach.")
    if key := table_key(field):
        if key.startswith("education."):
            return education_value(field, prof, key)
        return from_profile(field, prof, key)
    if ai_aimed(field):                               # never to apply_field or a draft (#72)
        if got := bank(conn, field["label"]):
            return got
        if field["required"]:
            raise Park("needs_you", field, AI_AIMED_LINE)
        return {"answer": None, "source": EMPTY}
    if field["kind"] == "textarea" or WHY.search(field["label"]):
        if got := bank(conn, field["label"]):
            return got
        if field["required"]:
            raise written_park(field, drafts)
        return {"answer": None, "source": EMPTY}
    if got := bank(conn, field["label"]):
        return got
    if field["name"] in picks:
        return picked(field, prof, picks[field["name"]])
    return None


def picked(field: dict, prof: dict, key: str) -> dict:
    """apply_field's pick, checked: a key it may name, never a legal one (the legal rule), and its value read by Python."""
    if not key:
        if field["required"]:
            raise Park("needs_you", field, "No profile key answers it.")
        return {"answer": None, "source": EMPTY}
    if key in LEGAL_KEYS or key.startswith("authorization."):
        raise Park("legal", field, f"The model named {key} for a question that isn't the legal one it answers.")
    if key not in key_names(prof):
        raise Park("needs_you", field, f"The model named {key}, which config/profile.yaml doesn't have.")
    if key.startswith("demographics.") and field["group"] not in EEO_GROUPS:
        raise Park("needs_you", field, f"The model named {key}, which answers only an EEO or demographic question.")
    return from_profile(field, prof, key)


def option_for(field: dict, value, options: list[str], category: str | None = None) -> list[str]:
    """The option(s) a value takes (§2.7): its exact text after case, spaces and punctuation, else, for a demographic
    category, the option whose wording means the plain answer (PLAIN); a list value takes one each. Park when a value
    matches no option or more than one; the message names the field, never the value or an option."""
    wanted = value if isinstance(value, list) else [value]
    out = []
    for v in wanted:
        want = gh.normal(shown(v))
        hits = [o for o in options if gh.normal(o) == want]
        if not hits and category:
            hits = plain_options(category, v, options)
        if len(hits) != 1:
            raise Park("no_option" if not hits else "several_options", field,
                       f"The answer matches {'no' if not hits else 'more than one'} option of this question.", options)
        out.append(hits[0])
    return out


# Plain demographic answers, matched to each form's own wording (§2.7): a category's plain answer takes the
# one option whose words mean it. "decline" means the same in every category.
DECLINE = r"declin|don.?t wish|do not wish|do not want|prefer not|choose not|not to (say|answer|disclose|self)"
PLAIN = {
    "gender": {"male": r"^(male|man)\b", "female": r"^(female|woman)\b", "non binary": r"non\W?binary|nonbinary", "decline": DECLINE},
    "hispanic_latino": {"yes": r"^yes\b", "no": r"^no\b", "decline": DECLINE},
    "race": {"white": r"^white\b", "black or african american": r"^black\b|african american", "asian": r"^asian\b",
             "hispanic or latino": r"^hispanic|^latin", "american indian or alaska native": r"american indian|alaska",
             "native hawaiian or other pacific islander": r"hawaiian|pacific islander", "two or more races": r"two or more",
             "middle eastern or north african": r"middle eastern|north african", "decline": DECLINE},
    "veteran_status": {"yes": r"^yes\b|identify as one or more|^i am a (protected )?veteran", "no": r"^no\b|i am not a (protected )?veteran",
                       "decline": DECLINE},
    "disability_status": {"yes": r"^yes\b", "no": r"^no\b", "decline": DECLINE},
}
PLAIN_SAME = {"man": "male", "woman": "female", "nonbinary": "non binary", "non-binary": "non binary", "prefer not to say": "decline",
              "decline to self identify": "decline", "black": "black or african american", "hispanic": "hispanic or latino",
              "latino": "hispanic or latino", "two or more": "two or more races"}


def plain_options(category: str, value, options: list[str]) -> list[str]:
    """The options a plain demographic answer means: none when the value is no plain answer of its category."""
    table = PLAIN.get(category) or {}
    plain = gh.normal(shown(value))
    plain = gh.normal(PLAIN_SAME.get(plain, plain))
    if plain not in table:
        return []
    pattern = re.compile(table[plain], re.I)
    return [o for o in options if pattern.search(gh.normal(o) if plain != "decline" else o)]


US_STATES = {"AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado",
             "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia", "FL": "Florida", "GA": "Georgia",
             "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas",
             "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan",
             "MN": "Minnesota", "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
             "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York", "NC": "North Carolina",
             "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island",
             "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont",
             "VA": "Virginia", "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming"}
_US_TOWN = re.compile("|".join(
    rf"\b{town}(?=\s*,\s*(?:(?:{'|'.join(codes)})\b|(?:{'|'.join(US_STATES[c] for c in codes)})\b"
    r"(?!\s*(?:,(?!\s*(?:U\.?S|United States))|/|&|(?:and|or)\b))))" for town, codes in US_TOWNS.items()), re.I)


def city_state(value) -> tuple[str, str, str] | None:
    """(city, state abbreviation, state name) from the profile's location, "Tidewater, CA" or "Tidewater, California, ...";
    None when it names no US state after the city."""
    parts = [p.strip() for p in str(value).split(",")]
    if len(parts) < 2 or not parts[0]:
        return None
    second = parts[1]
    abbr = second.upper() if second.upper() in US_STATES else next((k for k, v in US_STATES.items() if v.lower() == second.lower()), None)
    return (parts[0], abbr, US_STATES[abbr]) if abbr else None


# A box whose suggestions load as the user types (issue 1806), its lines as the extension's panel words them (fill.js).
NO_SUGGESTION = "No suggestion appeared."
NOT_KEPT = "The box didn't keep the suggestion picked."


def suggest_rules(field: dict, value, own: bool = False) -> dict:
    """What to type in one of Greenhouse's boxes that suggest, and the rules a suggestion must pass: form_decide.suggest's
    {type, accept} for the value of the field's own profile line. The user's own answer (`own`) may be a suggestion's whole text,
    in any words: one that names no US state is typed up to its first comma. Park when the profile's line names no city
    and state."""
    from jobagent import form_decide                 # it imports this module: on use
    key = STANDARD[field["dom"]]
    section, leaf = key.split(".")
    what = form_decide.suggest(form_decide.OPTION_OF[key], {section: {leaf: value}})
    if what is None and own:
        text = shown(value)
        what = {"type": text.split(",")[0].strip(), "accept": [{"whole": gh.normal(text)}]}
    if what is None:
        raise Park("needs_you", field, form_decide.NO_PLACE)
    return what


def suggestion_for(field: dict, value, rules: list[dict], seen: list[str], own: bool = False) -> str:
    """The one suggestion that is the user's, by form_decide.one's exact tests; park on none or several, naming the profile's
    line, never a value. The user's own answer takes the one suggestion it words exactly, even where a second names the same
    place, so what the user picks from a park's options settles it."""
    from jobagent import form_decide                 # it imports this module: on use
    hit = (form_decide.one([{"whole": gh.normal(shown(value))}], seen) if own else None) or form_decide.one(rules, seen)
    if hit is not None:
        return hit
    key = STANDARD[field["dom"]]
    what = "answer" if own else f"profile's {key}"
    several = sum(any(form_decide.accepts(r, s) for r in rules) for s in seen)
    if several:
        place = "location" if key == "identity.location" and not own else what
        raise Park("several_options", field, f"{several} suggestions matched your {place}.", seen)
    raise Park("no_option", field, f"No suggestion matched your {what} exactly." if seen else NO_SUGGESTION, seen)


# identity.phone_country is an ISO 3166 code; the picker lists countries by name, often with their dialing code.
COUNTRIES = {"US": "United States", "CA": "Canada", "GB": "United Kingdom", "IE": "Ireland", "DE": "Germany", "FR": "France",
             "NL": "Netherlands", "ES": "Spain", "IT": "Italy", "PT": "Portugal", "CH": "Switzerland", "AT": "Austria",
             "BE": "Belgium", "SE": "Sweden", "NO": "Norway", "DK": "Denmark", "FI": "Finland", "PL": "Poland",
             "AU": "Australia", "NZ": "New Zealand", "JP": "Japan", "KR": "South Korea", "CN": "China", "IN": "India",
             "SG": "Singapore", "IL": "Israel", "AE": "United Arab Emirates", "TR": "Turkey", "IR": "Iran",
             "BR": "Brazil", "MX": "Mexico", "AR": "Argentina", "ZA": "South Africa"}


def country_options(field: dict, code, options: list[str]) -> list[str]:
    """The picker's entry for an ISO code (§2.7): its country name, a trailing "+<dialing code>" or "(+<dialing code>)"
    aside, or an entry naming several countries joined by "/" whose one part is that name or the code itself (YC's
    "US/Canada (+1)", #312); park when the code isn't one we know or the picker has none for it, or several."""
    iso = str(code).strip().upper()
    name = COUNTRIES.get(iso)
    if name is None:
        raise Park("needs_you", field, PHONE_COUNTRY_LINE)
    names = lambda o: [gh.normal(p) for p in re.sub(r"\s*\(?\s*\+\s*\d+\s*\)?\s*$", "", o).split("/")]   # noqa: E731
    hits = [o for o in options if gh.normal(name) in names(o) or ("/" in o and gh.normal(iso) in names(o))]
    if len(hits) != 1:
        raise Park("no_option" if not hits else "several_options", field,
                   f"The phone country picker has {'no' if not hits else 'more than one'} entry for identity.phone_country.",
                   options)
    return hits


# ------------------------------------------------------------- the browser: launched for the job, closed after

class Form:
    """A Greenhouse form in headless Chromium, read and filled through its element ids; never Submit (§2.7)."""

    def __init__(self, browser, page):
        self.browser, self.page, self.actions = browser, page, 0

    @classmethod
    def open(cls, playwright, slug: str, job_id: str, *, headed: bool = False, viewport: dict | None = None) -> "Form":
        """The form's page, at the live view's viewport when one is given, so the fill lays out as the user will see it."""
        browser = playwright.chromium.launch(headless=not headed)
        try:
            page = browser.new_page(**({"viewport": {"width": viewport["width"], "height": viewport["height"]}}
                                       if viewport else {}))
            if ROUTES is not None:                    # tests answer every request from the recorded forms
                ROUTES(page)
            form = cls(browser, page)
            form.url = form.load(gh.JOB_PAGE.format(slug=slug, job_id=job_id))
            if form.url is None:                      # left Greenhouse, or no form: the embed page (§2.7)
                form.url = form.load(gh.EMBED_PAGE.format(slug=slug, job_id=job_id))
            return form
        except Exception:
            browser.close()
            raise

    def load(self, url: str) -> str | None:
        self.page.goto(url, wait_until="domcontentloaded", timeout=45_000)
        if "greenhouse.io" not in self.page.url:
            return None
        try:
            self.page.wait_for_selector(gh.FORM, state="attached", timeout=15_000)
        except Exception:
            return None
        return self.page.url

    def close(self):
        self.browser.close()

    def el(self, dom: str):
        if SECURITY.match(dom):                       # the security code is the user's to type (§2.7)
            raise RuntimeError("the filler never touches the security-code inputs")
        return self.page.locator(f"{gh.FORM} [id=\"{dom}\"]")

    def present(self, dom: str) -> bool:
        return self.el(dom).count() > 0

    def required(self, dom: str) -> bool:
        return bool(self.page.evaluate("""(id) => { const e = document.getElementById(id); if (!e) return false;
            const g = e.closest('[role=group]'); return e.required || e.getAttribute('aria-required') === 'true'
            || (!!g && g.getAttribute('aria-required') === 'true'); }""", dom))

    def challenge(self) -> bool:
        """A visible challenge frame: reCAPTCHA's challenge, hCaptcha or Turnstile, shown (never solved, §2.7)."""
        frames = self.page.locator("iframe[src*='recaptcha/api2/bframe'], iframe[src*='recaptcha/enterprise/bframe'], "
                                   "iframe[src*='hcaptcha.com'], iframe[src*='challenges.cloudflare.com']")
        for i in range(frames.count()):
            f = frames.nth(i)
            box = f.bounding_box()
            if f.is_visible() and box and box["width"] > 1 and box["height"] > 1:
                return True
        return False

    def spend(self):
        self.actions += 1

    def fill_text(self, dom: str, value: str):
        self.spend()
        self.el(dom).fill(value)

    def menu(self, dom: str, typed: str) -> list[str]:
        """The options the combobox's menu shows once its label is typed (they render only when it opens): read once it
        holds one and hasn't changed for MENU_STILL_MS, at most MENU_MS (issue 1806)."""
        import time
        box = self.el(dom)
        box.click()                                   # opens the menu; only ever a combobox, never Submit
        box.fill(typed)
        options = self.page.locator(f"[id=\"react-select-{dom}-listbox\"] [role=option]")
        since = time.monotonic()
        end, last = since + MENU_MS / 1000, []
        while True:
            seen = options.evaluate_all("els => els.filter(e => e.getClientRects().length).map(e => e.innerText.trim())"
                                        ".filter(Boolean)")
            now = time.monotonic()
            if seen != last:
                last, since = seen, now
            if now >= end or (seen and now - since >= MENU_STILL_MS / 1000):
                return seen
            self.page.wait_for_timeout(MENU_POLL_MS)

    def shown(self, dom: str) -> str:
        """What a combobox shows now: the select's single value, else its input's text."""
        return " ".join(str(self.page.evaluate("""(id) => { const e = document.getElementById(id); if (!e) return '';
            const shell = e.closest('.select-shell') || e.closest('.select__container') || e.parentElement;
            const one = shell.querySelector('.select__single-value'); return one ? one.innerText : e.value || ''; }""",
                                               dom)).split())

    def suggest(self, field: dict, value, own: bool = False) -> str:
        """Fill a box whose suggestions load as the user types (§2.7, issue 1806): type, take the one suggestion that is the user's
        among the first SUGGESTIONS shown, click it, read the box back. Anything else empties the box and parks."""
        import time
        what = suggest_rules(field, value, own)
        try:
            option = suggestion_for(field, value, what["accept"], self.menu(field["dom"], what["type"])[:SUGGESTIONS], own)
            self.pick(field, option)
            end = time.monotonic() + MENU_MS / 1000
            while self.shown(field["dom"]) != " ".join(option.split()) and time.monotonic() < end:
                self.page.wait_for_timeout(MENU_POLL_MS)
            self.el(field["dom"]).blur()              # a box that drops its pick as the user leaves it is caught here
            self.page.wait_for_timeout(MENU_POLL_MS)
            if self.shown(field["dom"]) != " ".join(option.split()):
                raise Park("readback", field, NOT_KEPT)
        except Park:
            self.empty(field["dom"])
            raise
        return option

    def empty(self, dom: str):
        """Leave a combobox with nothing typed and nothing picked (issue 1924): its text cleared, then a value it still
        shows by the select's own clear control, clicked; no key is pressed. A select with no such control keeps its
        value, and the field parks all the same."""
        self.el(dom).fill("")
        if self.shown(dom):
            clear = self.el(dom).locator(SHELL).locator(CLEAR).first
            if clear.is_visible():
                clear.click()

    def pick(self, field: dict, option: str):
        """Click the menu's option whose text is exactly `option`; park, naming the field, when the menu lacks it."""
        options = self.page.locator(f"[id=\"react-select-{field['dom']}-listbox\"] [role=option]")
        for i in range(options.count()):
            if options.nth(i).inner_text().strip() == option:
                options.nth(i).click()
                return
        raise Park("no_option", field, "The menu doesn't offer the option this answer takes.")

    def choose(self, field: dict, value, category: str | None = None, own: bool = False) -> list[str]:
        """Open the menu, type the option's label, pick the exact option (§2.7); the option(s) picked. A box that suggests
        takes the one suggestion that is the user's (`suggest`; `own`, the user gave the answer themselves); the phone's country the
        picker's entry for its ISO code; a demographic answer may be plain, matched to the form's wording."""
        picked_ = []
        values = value if isinstance(value, list) else [value]
        for v in values:
            self.spend()
            if field["kind"] == "suggest":
                picked_.append(self.suggest(field, v, own))
                continue
            if field["kind"] == "phone_country":
                name = COUNTRIES.get(str(v).strip().upper())
                seen = self.menu(field["dom"], name) if name else []
                (option,) = country_options(field, v, seen)
            elif field["options"]:                    # the API's options name the target; the menu must offer it
                (option,) = option_for(field, v, field["options"], category)
                self.menu(field["dom"], option)
            else:                                     # a page-only choice: its options are the menu's
                seen = self.menu(field["dom"], "")
                (option,) = option_for(field, v, seen, category)
            self.pick(field, option)
            picked_.append(option)
        return picked_

    def upload(self, dom: str, path: Path, name: str | None = None):
        """The PDF attached under `name` (upload_name's, issue 520), its bytes read from `path`; no name, the file's own."""
        self.spend()
        self.el(dom).set_input_files({"name": name or Path(path).name, "mimeType": "application/pdf",
                                      "buffer": Path(path).read_bytes()})

    def read(self, field: dict):
        """What the page shows for a field now: a text box's value, a combobox's chosen option(s)."""
        if field["kind"] in ("text", "textarea", "location_text"):
            return self.el(field["dom"]).input_value()
        if field["kind"] == "suggest":
            return [self.shown(field["dom"])]
        return self.page.evaluate("""(id) => { const e = document.getElementById(id); if (!e) return null;
            const shell = e.closest('.select-shell') || e.closest('.select__container') || e.parentElement;
            return [...shell.querySelectorAll('.select__single-value, .select__multi-value__label')].map(x => x.innerText.trim()); }""",
                                  field["dom"])

    def country_shown(self, dom: str) -> dict:
        """What the phone country picker shows now (#72): its chosen value's text, which on Greenhouse's form is the
        flag emoji and "+1", and the ISO codes of any flag drawn as an element (COUNTRY_SHOWN)."""
        return self.page.evaluate(COUNTRY_SHOWN, dom) or {"text": "", "codes": []}

    def file_state(self, dom: str, name: str) -> dict:
        """What a file field holds and shows now (§2.7): whether its input is on the page, the
        input's file names, the field's text, any error under it, and whether its own controls changed the way an attach
        changes them (a Remove or Replace control; the Attach button gone). The field is found by its group's label
        (`upload-label-<name>`), so a page that swaps the input out still has it."""
        return self.page.evaluate("""([id, name]) => {
            const input = document.getElementById(id);
            const group = document.querySelector(`[aria-labelledby="upload-label-${name}"]`)
              || (input && (input.closest('.file-upload') || input.closest('.field-wrapper') || input.parentElement));
            const wrap = group ? (group.closest('.field-wrapper') || group) : null;
            const errors = wrap ? [...wrap.querySelectorAll('.helper-text--error, .error, [class*="error"], [role="alert"]')]
              .map(e => e.innerText.trim()).filter(Boolean) : [];
            const buttons = group ? [...group.querySelectorAll('button, [role="button"]')] : [];
            const said = b => `${b.innerText} ${b.getAttribute('aria-label') || ''}`.trim();
            return {input: !!input, files: input && input.files ? [...input.files].map(f => f.name) : [],
                    text: group ? group.innerText : '', error: [...new Set(errors)].join(' | '),
                    remove: buttons.some(b => /\\b(remove|replace|delete|clear)\\b/i.test(said(b))),
                    attach: buttons.some(b => /^attach$/i.test(b.innerText.trim()) && b.offsetParent !== null)}; }""", [dom, name])

    def empty_required(self) -> list[dict]:
        """Every required control on the page still empty: {id, name, label, kind}."""
        return self.page.evaluate("""(sel) => { const form = document.querySelector(sel); const out = [];
            for (const e of form.querySelectorAll('input, textarea')) {
              if (e.type === 'hidden' || e.type === 'submit' || (e.getAttribute('aria-hidden') === 'true' && e.tabIndex === -1)) continue;
              if (!(e.required || e.getAttribute('aria-required') === 'true')) continue;
              let filled = false;
              if (e.type === 'checkbox' || e.type === 'radio') filled = e.checked;
              else if (e.type === 'file') filled = e.files && e.files.length > 0;
              else if (e.getAttribute('role') === 'combobox') { const s = e.closest('.select-shell') || e.parentElement;
                filled = !!s.querySelector('.select__single-value, .select__multi-value__label'); }
              else filled = !!e.value;
              if (!filled) { const l = e.id && document.querySelector(`label[for="${e.id}"]`);
                out.push({id: e.id, name: e.name, label: (l ? l.innerText : e.getAttribute('aria-label') || '').trim(), kind: e.type}); }
            } return out; }""", gh.FORM)

    def shot(self, path: Path) -> str:
        path.parent.mkdir(parents=True, exist_ok=True)
        self.page.screenshot(path=str(path), full_page=True)
        return str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)


MENU_MS, MENU_STILL_MS = 3_000, 300                  # a menu's wait at most, and how long its options must keep still
MENU_POLL_MS = 50
SHELL = "xpath=ancestor::*[contains(@class, 'select-shell') or contains(@class, 'select__container')][1]"   # a box's own select
# A select's own control that empties it, never a button that would submit the form: one with no type does (issue 2008).
CLEAR = ":is([class*='clear-indicator'], button[aria-label^='Clear' i]):not(button:not([type=button]))"
SUGGESTIONS = 20                                      # how many suggestions are read
PLAYWRIGHT = None                                     # tests may point this at a factory; None imports Playwright's
ROUTES = None                                         # tests: a function given each new page, to route its requests


def playwright():
    if PLAYWRIGHT is not None:
        return PLAYWRIGHT()
    from playwright.sync_api import sync_playwright
    return sync_playwright()


# ------------------------------------------------------------- where the filler finds its form (#70, §2.7)

NO_FORM_FOUND = "No Greenhouse form found for this posting. Paste its application link, or send it yourself and record it."
NOT_GREENHOUSE_LINK = "That link leads to no Greenhouse form, and filling covers Greenhouse for now: send it yourself and record it."
FIND_SECONDS = 20                                     # the whole search, the page and the boards together (#70, §2.7, §5)
# A Greenhouse form or board embedded in a company's page: the job_app frame names its board (for=) and its job (token=);
# the board's script (job_board, job_board/js) names the board only, which a gh_jid= on the link completes (§2.7).
EMBED = re.compile(r"greenhouse\.io/embed/(job_app|job_board(?:/js)?)\?([^\"'\s<>]*)", re.I)
GREENHOUSE_HOSTS = ("job-boards.greenhouse.io", "boards.greenhouse.io")


def form_link(posting: dict) -> str:
    """The link the filler, the extension's plan and the form questions read: `apply_url` when it is set, else `url`."""
    return posting.get("apply_url") or posting.get("url") or ""


ASHBY_HOST = "jobs.ashbyhq.com"
FORM_SITES = {ASHBY_HOST: "ashby", **{h: "greenhouse" for h in GREENHOUSE_HOSTS}}


def page_site(url: str) -> str:
    """`ashby`, `greenhouse` or `other`, from a page's host: the sites the extension reaches with no click (§2.7)."""
    try:
        host = (urlsplit((url or "").strip()).hostname or "").lower()
    except ValueError:
        return "other"
    return FORM_SITES.get(host, "other")


def ashby_form(url: str) -> str | None:
    """An Ashby posting link's form, the same address plus `/application` (§2.7, Fill this form, #307): a job link
    (`jobs.ashbyhq.com/<board>/<id>`) gets it once, and its own `/application` link stays as it is; else None."""
    try:
        parts = urlsplit((url or "").strip())
    except ValueError:
        return None
    if (parts.hostname or "").lower() != ASHBY_HOST or parts.scheme.lower() not in ("http", "https"):
        return None
    segs = [s for s in parts.path.split("/") if s]
    if len(segs) == 3 and segs[2].lower() == "application" and segs[1].lower() != "embed":
        return urlunsplit(parts)
    if len(segs) != 2 or segs[1].lower() in ("embed", "application"):
        return None
    return urlunsplit(parts._replace(path=f"/{segs[0]}/{segs[1]}/application"))


def form_page(application: dict, posting: dict) -> dict:
    """The page the console's Fill the form opens in the user's browser (§2.7, Fill this form; §5; #307), {url, site}, with no
    model call and no fetch: the link the user chose with Use this link (`answers.form_link`, issue 452) when the user chose one; else
    the form address of this application's last fill in the user's browser (`answers.url`) when it has one; else an Ashby posting link with `/application` added (ashby_form); else the Greenhouse form (form_link, as
    `job-boards.greenhouse.io/<slug>/jobs/<id>`); else the posting's own link, None when it isn't a web link. `site` from
    the page's host (page_site); an Ashby or Greenhouse page always as https, the only scheme the extension fills on
    (issue 317)."""
    url = str(chosen_link(application.get("answers")) or (application.get("answers") or {}).get("url") or "").strip()
    if not re.match(r"https?://", url, re.I):
        own = (posting.get("url") or "").strip()
        link = form_link(posting).strip()
        board = gh.board_of(link)
        url = (ashby_form(own) or (gh.JOB_PAGE.format(slug=board[0], job_id=board[1]) if board else None)
               or embed_link(link) or own)
    if not re.match(r"https?://\S", url, re.I):
        return {"url": None, "site": "other"}            # a pasted description's posting: no page to open
    site = page_site(url)
    if site != "other":                              # the extension reaches only https Ashby and Greenhouse pages (#317)
        url = urlunsplit(urlsplit(url)._replace(scheme="https"))
    return {"url": url, "site": site}


NOT_A_LINK = "That is not a web link."               # PUT /api/applications/:id/form-link's refusal (issue 452)
EDIT_SAVED = "Your edit is saved"                     # beside a drafted answer the user edited (issue 452)
WROTE = ("text", "textarea")                          # the kinds the user's edit of a drafted answer is typed into (issue 452)


def web_link(text: str) -> str | None:
    """`text` as a web link, stripped: an http or https address naming a host, with no space in it; else None (issue 452)."""
    url = (text or "").strip()
    try:
        parts = urlsplit(url)
        host = parts.hostname
    except ValueError:
        return None
    if parts.scheme.lower() not in ("http", "https") or not host or re.search(r"\s", url):
        return None
    return url


def chosen_link(answers: dict | None) -> str | None:
    """The link the user chose as this application's form (Use this link, `answers.form_link`, issue 452), or None."""
    return ((answers or {}).get("form_link") or {}).get("url") or None


def edits(answers: dict | None) -> dict[str, str]:
    """The user's edits of drafted answers, by the question's name (`answers.edits`, issue 452): what is filled in their place."""
    return {k: e["text"] for k, e in ((answers or {}).get("edits") or {}).items() if isinstance(e, dict) and e.get("text")}


def edits_by_label(application: dict) -> dict[str, str]:
    """The user's edits by their question's label as gh.normal reads it, for a form read in the user's browser, whose handles are never
    the stored names (Fill this form, issue 452); a label two edits share is dropped, as by_label drops it."""
    labels = {f["name"]: f.get("label") for f in (application.get("form") or {}).get("fields") or []}
    return by_label(edits(application.get("answers")), labels)


def title_key(text: str | None) -> str:
    """A title as the board match compares it: calibration's one rule for matching a label's title
    (calibrate.normalized, §2.4), so Staff+ is not Staff, nor C# C (§2.7)."""
    return calibrate.normalized(text)


def left(end: float) -> float:
    """Seconds the search has left before its FIND_SECONDS run out (ats.clock, which tests replace)."""
    return end - ats.clock()


def form_page_text(client, url: str, end: float) -> str | None:
    """The link's page for the form search over plain HTTP, within ats.get's limits and what the search has left; None
    when it isn't a 200, doesn't answer or the time runs out. The form reader's own page_text (#62) has no deadline."""
    if left(end) <= 0:
        return None
    try:
        response, body = ats.get(client, url, limit=ats.PAGE_LIMIT, seconds=left(end))
    except Exception:
        return None
    return body.decode("utf-8", "replace") if response.status_code == 200 else None


def embed_link(url: str) -> str | None:
    """Greenhouse's own embed link, `job-boards.greenhouse.io/embed/job_app?for=<slug>&token=<id>`, as its form's URL."""
    parts = urlsplit(url.strip())
    if (parts.hostname or "").lower() not in GREENHOUSE_HOSTS or parts.path.rstrip("/").lower() != "/embed/job_app":
        return None
    query = parse_qs(parts.query)
    slug, token = (query.get("for") or [""])[0].strip(), (query.get("token") or [""])[0].strip()
    ok = slug and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", slug) and token.isascii() and token.isdigit()
    return gh.JOB_PAGE.format(slug=slug.lower(), job_id=token) if ok else None


def embedded(url: str, page: str) -> tuple[str, str] | None:
    """(form URL, source) from the link's page (§2.7): a `gh_jid=` on the link, its board's slug the one Greenhouse
    board the page names (an embed's `for=`, else ats.fingerprints), source `link`; else the one Greenhouse form
    embedded in the page (`embed/job_app?for=<slug>&token=<id>`), source `embed`. Two different boards or forms are none."""
    text = unquote(html.unescape(page).replace("\\/", "/"))
    frames, named = set(), []
    for m in EMBED.finditer(text):
        query = parse_qs(m[2])
        slug, token = (query.get("for") or [""])[0].strip(), (query.get("token") or [""])[0].strip()
        if slug:
            named.append(slug)
            if m[1].lower() == "job_app" and token.isascii() and token.isdigit():
                frames.add((slug.lower(), token))
    key = next(k for k, name in EMBEDS.items() if name == "greenhouse")   # the form reader's one embed rule (#62)
    jid = (parse_qs(urlsplit(url).query).get(key) or [""])[0].strip()
    if jid.isascii() and jid.isdigit():
        boards = {s.lower() for s in named} or {s.lower() for a, s in ats.fingerprints(text) if a == "greenhouse"}
        if len(boards) == 1:
            return gh.JOB_PAGE.format(slug=boards.pop(), job_id=jid), "link"
    if len(frames) == 1:
        slug, token = frames.pop()
        return gh.JOB_PAGE.format(slug=slug, job_id=token), "embed"
    return None


def link_form(client, url: str, end: float) -> tuple[str, str] | None:
    """(form URL, source) from a link alone, the one rule for a posting's link and a pasted one (§2.7): a Greenhouse
    posting link (a `gh_jid=` on a Greenhouse host included), Greenhouse's embed link, else the link's page (embedded)."""
    url = (url or "").strip()
    if board := gh.board_of(url):
        return gh.JOB_PAGE.format(slug=board[0], job_id=board[1]), "link"
    if form := embed_link(url):
        return form, "embed"
    if re.match(r"https?://", url, re.I) and (page := form_page_text(client, url, end)) is not None:
        return embedded(url, page)
    return None


def board_slugs(company: dict | None) -> list[str]:
    """The company's Greenhouse board: the slug the company table holds for it, else its name as a slug (§2.2's
    slug_candidates, in order)."""
    from jobagent.agents import discover
    if not company:
        return []
    if company.get("ats") == "greenhouse" and company.get("ats_slug"):
        return [company["ats_slug"]]
    return discover.slug_candidates(company.get("name") or "")


def board_match(posting: dict, company: dict | None, client, end: float) -> str | None:
    """The posting on its company's Greenhouse board, its jobs read as the poller reads them (ats.fetch_board), matched
    on the title by title_key: exactly one match is the form, none or several none. A slug whose board answers 404 gives
    way to the next; any other failure, running out of time included, ends the search (§2.7)."""
    want = title_key(posting.get("title"))
    if not want:
        return None
    for slug in board_slugs(company):
        if left(end) <= 0:
            return None
        try:
            jobs_listed, _ = ats.fetch_board("greenhouse", slug, client=client, seconds=left(end))
        except ats.BoardError as e:
            if e.status == 404:
                continue
            return None
        same = [j["url"] for j in jobs_listed if title_key(j["title"]) == want]
        return same[0] if len(same) == 1 else None
    return None


def find_form(posting: dict, company: dict | None) -> tuple[str, str] | None:
    """(form URL, source) for a posting whose link isn't a form the filler knows, with no model call, in order (§2.7):
    the link itself (link_form), then the company's Greenhouse board (board_match); None when neither finds it within
    FIND_SECONDS, which reads like finding nothing."""
    end = ats.clock() + FIND_SECONDS
    with ats.client() as client:
        if found := link_form(client, posting.get("url") or "", end):
            return found
        if found := board_match(posting, company, client, end):
            return found, "board"
    return None


def pasted_link(url: str) -> str | None:
    """The form a pasted link leads to, by the posting link's own rule (link_form), within FIND_SECONDS; None for none."""
    end = ats.clock() + FIND_SECONDS
    with ats.client() as client:
        found = link_form(client, url, end)
    return found[0] if found else None


# ------------------------------------------------------------- the job

def refusal(conn: sqlite3.Connection, application: dict) -> str | None:
    """Why no fill can run, checked before any browser or call (§2.7, §5): off Greenhouse, sent, or no PDF. The form is
    the posting's `apply_url` when it is set, else its `url` (form_link)."""
    posting = db.get(conn, "posting", application["posting_id"])
    if gh.board_of(form_link(posting)) is None:
        return OFF_GREENHOUSE
    if application["submitted_at"] is not None or db.sent_application(conn, posting["id"]):
        return SENT
    if not application["resume_path"] or not pdf_path(application).is_file():
        return NO_PDF
    return None


def pdf_path(application: dict) -> Path:
    p = Path(application["resume_path"] or "")
    return p if p.is_absolute() else ROOT / p


# The letters NFKD leaves whole, each spelled in ASCII before the accents are folded (issue 529): Ørsted, Straße, Łódź.
UNFOLDED = str.maketrans({"ß": "ss", "ẞ": "SS", "ø": "o", "Ø": "O", "æ": "ae", "Æ": "AE", "œ": "oe", "Œ": "OE",
                          "ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "þ": "th", "Þ": "Th"})


def file_part(text) -> str:
    """Text as a part of a file name (issue 520): UNFOLDED's letters spelled out, its accents folded to ASCII, each run of
    anything but letters and digits one underscore, none at either end."""
    folded = unicodedata.normalize("NFKD", str(text or "").translate(UNFOLDED)).encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z0-9]+", "_", folded).strip("_")


NAME_KEYS = ("identity.first_name", "identity.last_name")   # the résumé's two file names start with them (issue 2573)


class NoName(ValueError):
    """The profile lacks a key the résumé's file names are made from: the line names it (rule 6, issue 2573)."""


def named_file(kind: str) -> str:
    """A résumé's file name without its extension, <First>_<Last>_<kind> (issue 2573): "CV" where it goes out,
    "Resume" on disk (tailor.file_name). The profile's two name keys, each a file_part; one missing or blank raises
    NoName, never a default (rule 6). A name that folds to nothing is left out, as a company's is (issue 529)."""
    prof = profile()
    got = {k: str("" if (v := value_of(prof, k)) is None else v).strip() for k in NAME_KEYS}
    if missing := [k for k, v in got.items() if not v]:
        raise NoName(f"config/profile.yaml has no {' or '.join(missing)}, which names the resume's file.")
    return "_".join(x for x in (*map(file_part, got.values()), kind) if x)


def upload_name(conn: sqlite3.Connection, application: dict) -> str:
    """The résumé's name where it leaves the server, to a form and to a download (§2.7, §5; issue 520):
    <First>_<Last>_CV_<company>.pdf (named_file), and _<title> after the company when another of its postings has a
    tailored page too, the stem at most CV_STEM_CHARS, cut at an underscore. Computed each time, so a page's name gains its role the day
    a second page of its company is tailored; the file on disk keeps tailor.file_name's."""
    posting = db.get(conn, "posting", application["posting_id"])
    company = db.get(conn, "company", posting["company_id"]) if posting.get("company_id") else None
    named = file_part(company["name"] if company else "")
    his = named_file("CV")
    stem = "_".join(x for x in (his, named) if x)
    others = bool(named) and conn.execute(          # a company that folds to nothing gets no role in its place (#529)
        """SELECT 1 FROM application a JOIN posting p ON p.id = a.posting_id
           WHERE p.company_id = ? AND a.posting_id != ? AND a.resume_path IS NOT NULL LIMIT 1""",
        (company["id"], posting["id"])).fetchone() is not None
    if others and (role := file_part(posting.get("title"))):
        stem = f"{stem}_{role}"
    if len(stem) > CV_STEM_CHARS:                    # one character more, so a cut on a word's end keeps it (issue 529)
        cut = stem[:CV_STEM_CHARS + 1]
        stem = cut.rsplit("_", 1)[0] if "_" in cut[len(his):] else cut[:CV_STEM_CHARS]
    return f"{stem}.pdf"


def resume_name(application: dict) -> str:
    """The name the résumé goes out under: upload_name's, set on the application as `upload_name` by whoever holds the
    connection (fill_form, the browser plan's route), else the file's own (issue 520)."""
    return application.get("upload_name") or pdf_path(application).name


def model_fields(open_fields: list[dict], prof: dict) -> dict:
    """apply_field's prompt fields: each open field's key, label, type and options, and the profile's key names, never
    a value (§2.7, §3)."""
    import json
    listed = [{"key": f["name"], "label": f["label"], "type": f["kind"], "options": f["options"]} for f in open_fields]
    return {"profile_keys": "\n".join(key_names(prof)), "fields": json.dumps(listed, ensure_ascii=False, indent=1),
            "order": ", ".join(f["name"] for f in open_fields)}


def ask_model(conn, job_id, open_fields: list[dict], prof: dict) -> dict:
    """apply_field once for every field the table and the bank left open: {field name: profile key or ""}."""
    asked = model_fields(open_fields, prof)
    got = llm.call("apply_field", conn=conn, job_id=job_id, reply=FieldPicks, profile_keys=asked["profile_keys"],
                   fields=asked["fields"], order=asked["order"])
    return {p["key"]: p["profile_key"] for p in got.fields["fields"] if p["key"] in {f["name"] for f in open_fields}}


SHOT_STATES = ("filled", "parked", "failed", "confirmation", "closed", "timed_out")   # a fill's last page, by how it ended


def keep_shot(form, application: dict, job_id: int, state: str) -> str | None:
    """The form's last state as a full-page screenshot, out/forms/<application>/<job>-<state>.png, kept on every path
    while the user debugs the filler: best effort, since a page already gone has nothing to show. Whenever a
    page exists it is taken, over any earlier one, as park() takes its own, so a fill run again shows its newest page
    (the check of da31a48)."""
    path = SHOTS / str(application["id"]) / f"{job_id}-{state}.png"
    if form is None:
        return None
    try:
        return form.shot(path)
    except Exception:
        return None


def park(form, application: dict, job_id: int, p: Park):
    shot = keep_shot(form, application, job_id, "parked")   # best effort: a page already gone never hides the park's reason
    fields = getattr(p, "fields", None) or [asked_field(p)]
    raise NeedsInput(p.reason, field=p.field["name"], screenshot_path=shot,
                     detail={"label": p.field["label"], "kind": p.field["kind"], "options": p.options, "why": p.why,
                             "fields": fields, **({"diagnostics": p.diagnostics} if p.diagnostics else {})})


def fill_application(payload: dict, *, conn: sqlite3.Connection, job_id: int) -> dict:
    """Fill the posting's Greenhouse form and stop before Submit (§2.7). A re-run repeats nothing that landed: the
    model's picks are stored on the application and read back, and your answers come from payload.answers. A submit on
    a machine with no screen starts its live view first, before any fetch or browser, so a Done from the moment the job
    is claimed lands in this session's input file, a crashed session's folder cleared before it (fix round 2); the
    folder is deleted on every path."""
    live = None
    if payload.get("submit") is True and not SCREEN_CHECK():   # no screen: refill headless, then the live view (§2.7)
        live = Live(payload["application_id"], payload.get("viewport") or LIVE_VIEWPORT)
        live.start()
    try:
        return fill_form(payload, conn=conn, job_id=job_id, live=live)
    finally:
        if live is not None:                          # the session's frames and the user's input go on every path (§2.7)
            live.close()


def fill_form(payload: dict, *, conn: sqlite3.Connection, job_id: int, live: "Live | None") -> dict:
    """fill_application's work, given the live view's session or None."""
    application = db.get(conn, "application", payload["application_id"])
    submit = payload.get("submit") is True
    if why := refusal(conn, application) or (submit and not (application["answers"] or {}).get("fields") and NOT_FILLED):
        raise NeedsInput("refused", detail={"why": why})
    try:
        application = {**application, "upload_name": upload_name(conn, application)}   # the name its résumé goes out under (issue 520)
    except NoName as e:                              # the line naming the missing key, before any browser (issue 2573)
        raise NeedsInput("refused", detail={"why": str(e)}) from e
    slug, gh_id = gh.board_of(form_link(db.get(conn, "posting", application["posting_id"])))
    prof = profile()
    stored = dict(application["answers"] or {})
    mine = {f["name"]: f["option"] if f.get("option") is not None else f["answer"]   # your answers, kept from the fill
            for f in stored.get("fields") or [] if f["source"] == "you"} if submit else {}
    picks = dict(stored.get("picks") or {})
    drafts = (application.get("form_drafts") or {}).get("fields") or {}   # Form questions' drafts, offered on the card (#72)
    job = FETCH(slug, gh_id)
    api_fields = [f for f in gh.fields(job) if f["name"] not in gh.ABSENT_ON_LOAD and f["kind"] != "hidden"]
    jev = jev_read(conn, job_id, application, api_fields, job) if not submit else None   # beside each answer (issue 554)
    typed = {f["name"] for f in api_fields if f["kind"] in WROTE}
    added_drafts, added_edits = added_for(application, api_fields)   # the user's added questions, by their label (issue 741)
    drafts = {**added_drafts, **drafts}
    his = {k: v for k, v in {**added_edits, **edits(stored)}.items() if k in typed}   # the user's edit, as the user typed it (issue 452)
    answers = {**mine, **his, **(payload.get("answers") or {})}
    told, posting = descriptions_of(job), db.get(conn, "posting", application["posting_id"])
    plan, open_, asks = {}, [], []                   # asks: every field that needs the user, parked together (§2.7)

    def placed(f: dict) -> dict:                     # with its help text, and the form's answers before it (issue 2524)
        before = list(itertools.takewhile(lambda g: g["name"] != f["name"], api_fields))
        return in_form({**f, "description": told.get(f["name"], "")},
                       [(g, (plan.get(g["name"]) or {}).get("answer")) for g in before], posting)
    if by_jev(stored, submit):                       # policy.jev_fields decide: form_decide, no word pattern (issue 1803)
        if submit:                                   # what the fill read and typed, replayed: no call, no newer draft
            rows = stored.get("fields") or []
            reads = {t["name"]: t["jev"] for t in rows if t.get("jev")}
            drafts = {t["name"]: {"text": t["answer"], "passed": True} for t in rows if t["source"] == DRAFT}
        else:
            reads = jev["reads"] if jev is not None else {}
        settle = lambda f: decided_entry(placed(f), reads.get(f["name"]), prof, conn, answers, drafts, posting)   # noqa: E731
    else:
        settle = lambda f: resolve(placed(f) if is_legal(f) else f, prof, conn, answers, picks, drafts)   # noqa: E731
    for f in api_fields:
        if f["name"] in gh.SHOWN_AFTER:              # race: read only once it shows
            continue
        try:
            got = settle(f)
        except Park as p:
            asks.append(p)
            continue
        if got is None:
            open_.append(f)
        else:
            plan[f["name"]] = got
    if open_ and not submit:                         # a submit refills from what was stored: no model call (§2.7)
        picks.update(ask_model(conn, job_id, open_, prof))
        with db.transaction(conn):                   # stored, so a re-run never asks again (P3)
            db.update(conn, "application", application["id"], {"answers": {**stored, "picks": picks}})
    cap = llm.policy()["apply_actions"]
    warnings: list[str] = []
    session = playwright()
    pw = session.__enter__()
    form = None
    outcome = None
    try:
        form = Form.open(pw, slug, gh_id, headed=submit and SUBMIT_HEADED and live is None,
                         viewport=live.viewport if live else None)
        form.driver_pid = driver_pid(session)
        if submit and form.driver_pid is None:        # the wait goes on with its deadline checks (§2.7)
            warnings.append(NO_WATCHDOG)
        def opened():                                 # the user can see the form now: a crash from here on asks (§2.7)
            with db.transaction(conn):
                result = db.get(conn, "job", job_id)["result"] or {}
                db.update(conn, "job", job_id, {"result": {**result, "window_opened": db.now(conn),
                                                           **({"warnings": warnings} if warnings else {})}})
        if submit and live is None:                   # the user's window shows the fill itself
            opened()
        elif live is not None:                        # the live view: once its first frame is written, never before
            live.shown = opened
        if form.url is None:
            raise NeedsInput("no_form", detail={"why": "Neither the job page nor the embed page shows a Greenhouse form."})
        try:
            for f in open_:
                gather(asks, plan, f, lambda f=f: picked(f, prof, picks.get(f["name"], "")))
            page_fields = [gh.page_field(d) for d in gh.PAGE_ONLY if form.present(d)]
            for f in page_fields:
                f["required"] = form.required(f["dom"])
                if f["dom"] in gh.EDUCATION and not by_jev(stored, submit):
                    f["kind"] = "choice"             # off and report read its list opened with nothing typed, as before (issue 1806)
                gather(asks, plan, f, lambda f=f: settle(f) or {"answer": None, "source": EMPTY})
            fields = [f for f in api_fields if f["name"] not in gh.SHOWN_AFTER] + page_fields
            total = len(fields) + sum(f["name"] in gh.SHOWN_AFTER for f in api_fields)   # every row the trace will hold
            went = Went(conn, job_id, total)          # "11 of 22 fields", once the form's fields are known (issue 457)
            for f in fields:
                f["required"] = f["required"] or (form.present(f["dom"]) and form.required(f["dom"]))
                if f["name"] in plan:
                    try:
                        precheck(f, plan[f["name"]])
                    except Park as p:
                        asks.append(p)
            if asks:                                  # every field that needs the user, in one park
                raise asked(asks)
            check_challenge(form, submit)
            trace = run_fill(form, fields, plan, application, cap, went)
            for name, after in gh.SHOWN_AFTER.items():  # race, once Hispanic/Latino is answered
                late = next((f for f in api_fields if f["name"] == name), None)
                if late and form.present(late["dom"]):
                    late["required"] = late["required"] or form.required(late["dom"])
                    plan[name] = settle(late) or {"answer": None, "source": EMPTY}
                    trace += run_fill(form, [late], plan, application, cap, went)
                elif late:
                    trace.append(row(late, {"answer": None, "source": EMPTY}, None))
                    went()
            readback(form, trace, fields + [f for f in api_fields if f["name"] in gh.SHOWN_AFTER], application, prof)
            check_challenge(form, submit)
            shot = form.shot(SHOTS / str(application["id"]) / f"{job_id}-filled.png")
            if submit:                                # the user's turn: the filler never acts on the submit itself
                with db.transaction(conn):            # when the wait ends, for the live view's countdown (§5)
                    ends_at = conn.execute("SELECT strftime('%Y-%m-%dT%H:%M:%SZ', 'now', ?)",
                                           (f"+{int(SUBMIT_WAIT_MINUTES * 60)} seconds",)).fetchone()[0]
                    result = db.get(conn, "job", job_id)["result"] or {}
                    db.update(conn, "job", job_id, {"result": {**result, "ends_at": ends_at}})
                outcome = wait_for_submit(form, live)
                if outcome == "confirmed":
                    confirmed = form.shot(SHOTS / str(application["id"]) / f"{job_id}-confirmation.png")
                else:                                 # the wait's end, as the page then stands
                    keep_shot(form, application, job_id, outcome)
        except Park as p:
            park(form, application, job_id, p)
    except NeedsInput:                                # a park's page; park() keeps its own, any other here
        keep_shot(form, application, job_id, "parked")
        raise
    except Exception:                                 # a failed fill keeps the page it failed on
        keep_shot(form, application, job_id, "failed")
        raise
    finally:
        shut(form, session)
    counts = {}
    for t in trace:
        src = t["source"].split(":")[0]
        counts[src] = counts.get(src, 0) + 1
    if submit:
        done = submitted(conn, application, stored, outcome, confirmed if outcome == "confirmed" else None, form.url,
                         ask=live is None or live.counter > 0)   # no frame shown, so nothing the user could have sent
        return {**done, "warnings": warnings} if warnings else done
    if jev is not None:                              # Jev's read beside today's group, by field name (issue 554)
        trace = [{**t, "jev": {**jev["reads"][t["name"]], "group": jev["groups"][t["name"]]}} if t["name"] in jev["reads"]
                 else t for t in trace]
    with db.transaction(conn):
        kept = {k: v for k, v in (db.get(conn, "application", application["id"])["answers"] or {}).items()
                if k in ("browser", "edits", "form_link")}   # the user's session, the user's edits and the user's link outlive a fill (issue 452)
        kept.update({"jev_fields": jev["record"]} if jev is not None else {})
        db.update(conn, "application", application["id"], {"answers": {"picks": picks, "fields": trace, "url": form.url,
                                                                       "counts": counts, **kept},   # n keeps counting
                                                           "submit_mode": "parked", "screenshot_path": shot})
    return {"application_id": application["id"], "screenshot_path": shot, "counts": counts, "fields": len(trace)}


def by_jev(stored: dict, submit: bool) -> bool:
    """Whether this fill's answers are form_decide's (issue 1803): a fill's by policy.jev_fields; a submit's as the fill
    it refills was made, by its rows' `decided`, whatever the policy says now. A trace the extension left (no `dom`) is
    no server fill's, so its submit goes by the policy."""
    from jobagent import fields as field_read
    rows = stored.get("fields") or []
    if submit and any(t.get("dom") for t in rows):
        return any(t.get("decided") for t in rows)
    return field_read.mode() == "decide"


def decided_entry(field: dict, read: dict | None, prof: dict, conn, mine: dict, drafts: dict, posting: dict) -> dict:
    """One field of the server's fill under policy.jev_fields decide: form_decide.answer's as the plan holds it, {answer,
    source, decided} with its `why` and `review` (§2.7, One function that answers a field; issue 1803). A field left the user's
    parks with form_decide's line when the form requires it, when it asks for work authorization or sponsorship, when
    LEGAL_PARK finds citizenship, residence, export rules or a clearance in it, as the legal rule parks one today
    whatever Jev read but a sure written question or cover letter ("Describe a data export pipeline", issue 2060; one
    is_consent knows, read as a consent or as nothing the user's profile answers, doesn't park for it), when Jev couldn't be
    reached and is_legal matches it (issue 2094), or when an answer the user gave or a profile line has no place in it; any
    other optional one is left untouched, its line kept on its row: "If yes, which visa?" may have no answer of the user's, and
    a park takes no blank one."""
    from jobagent import fields as field_read, form_decide   # they import this module: on use
    meanings = ((read or {}).get("options") or {}).get("meanings")
    got = form_decide.answer(field, read, meanings, prof, posting, mine, conn, drafts)
    given = mine.get(field["name"]) is not None
    written = (read or {}).get("acts") in ("draft", "attach")   # sure, and no legal question by its guard (fields.rule)
    status = not written and LEGAL_PARK.search(field["label"] + " " + " ".join(field["options"]))   # it only parks: it never answers
    if status and not given and got["source"] in (EMPTY, YOURS) and field["kind"] != "hidden" and not is_consent(field):
        got = {"source": HIS, "why": field_read.LINES["legal_question"]}   # Jev read it as something else (issue 2048)
    entry = {"answer": None, "source": got["source"], "decided": True, **{k: got[k] for k in ("why", "review") if got.get(k)}}
    if got["source"] != HIS:
        if got.get("options"):
            entry["answer"] = got["options"] if field["kind"] == "multi" else got["options"][0]
        elif got.get("suggest"):                     # the profile's line: Form.suggest makes the same rules from it
            entry["answer"] = value_of(prof, got["source"].removeprefix("profile:"))
        else:
            entry["answer"] = got.get("value")
        return entry
    why, name = got["why"], field["name"]
    marked = why == OPEN_MARK_LINE
    legal_ = not given and bool(status or read is None and is_legal(field)   # with no read, the patterns park it too
                                or (read or {}).get("option") in ("work_authorization", "sponsorship")
                                and form_decide.legal(field, read, posting) is not None
                                or form_decide.beyond_us(field, read) is not None)   # issue 2524
    unplaced = not marked and (given or field["dom"] in STANDARD or (read or {}).get("acts") == "fill")
    if not (field["required"] or legal_ or unplaced):
        return entry
    p = Park("legal" if legal_ else "missing_profile_key" if why.startswith("Add ")   # ADD and missing_line open so
             else "no_option" if unplaced and field["options"] else "needs_you", field, why)
    if marked:                                       # the user's text back in the card's box, the mark the user's to fill (issue 1167)
        p.draft = mine[name] if given else (drafts.get(name) or {}).get("text")
    raise p


def nothing_answers(field: dict, got: dict) -> Park:
    """The park of a required field nothing answers, with form_decide's line when it left the field the user's."""
    return Park("needs_you", field, got["why"] if got["source"] == HIS else "The form requires it, and nothing answers it.")


def descriptions_of(job) -> dict[str, str]:
    """The form's help texts by field name; none for a reply that is no job."""
    return gh.descriptions(job) if isinstance(job, dict) else {}


def jev_read(conn, job_id: int, application: dict, api_fields: list[dict], job: dict) -> dict | None:
    """Jev's read of the form the fill reads off Greenhouse's data (fields.read, issue 554, §2.7), before anything is
    answered: {reads, groups, record} by field name, or None when nothing was read. Under policy.jev_fields report it
    reaches no answer; under decide it answers each field (decided_entry, issue 1803). A failed or refused call keeps
    nothing: under report the fill goes on as today, under decide by the exact steps alone."""
    from jobagent import fields as field_read
    told = descriptions_of(job)
    read = [{**f, "description": told.get(f["name"], "")} for f in api_fields]
    posting = db.get(conn, "posting", application["posting_id"])
    company = conn.execute("SELECT name FROM company WHERE id = ?", (posting.get("company_id"),)).fetchone()
    found = field_read.read(conn, job_id, read, company[0] if company else "")
    if found is None:
        return None
    return {"reads": {f["name"]: got for f, got in zip(read, found["reads"]) if got is not None},
            "groups": {f["name"]: form_group({**f, "us": in_us(posting)}) for f in read}, "record": field_read.record(found)}


ASKED = ("needs_you", "no_option", "several_options", "legal", "missing_profile_key")   # parks the user's answer settles


def gather(asks: list, plan: dict, field: dict, how) -> None:
    """Plan one field, or keep the park it raises for the one park that lists them all (§2.7)."""
    try:
        plan[field["name"]] = how()
    except Park as p:
        asks.append(p)


def precheck(field: dict, got: dict) -> None:
    """What the fill would park on for this field, found before anything is filled, so it joins the one park: a required
    field nothing answers, or a choice whose recorded options can't take the answer (§2.7)."""
    if got["source"] in (EMPTY, HIS) and field["required"]:
        raise nothing_answers(field, got)
    if got["source"] in (YOURS, EMPTY, "résumé") or got["answer"] is None or got.get("decided"):   # decided: its options are the form's
        return
    if got["source"] == f"profile:{PHONE_KEY}" and field["kind"] == "choice" and field["options"]:
        country_options(field, got["answer"], field["options"])   # a page's phone country picker (#312)
    elif field["kind"] in ("choice", "multi") and field["options"]:
        category = got["source"].removeprefix("profile:demographics.") if got["source"].startswith("profile:demographics.") else None
        option_for(field, got["answer"], field["options"], category)


def asked_field(p: Park) -> dict:
    """One field a park asks the user about: its label, kind, options and why, and a written question's passing draft, which
    starts in the card's box (#72); never a profile value."""
    return {"name": p.field["name"], "label": p.field["label"], "kind": p.field["kind"], "options": p.options, "why": p.why,
            "reason": p.reason, **({"draft": p.draft} if getattr(p, "draft", None) else {})}


def asked(asks: list) -> Park:
    """One park for every field that needs the user: the first as the park's field, all of them in `fields`, each with its
    label, kind, options and why, never a value (§2.7)."""
    first = asks[0]
    listed = [asked_field(p) for p in asks]
    park = Park(first.reason if len(asks) == 1 else "needs_you", first.field, first.why, first.options)
    park.fields = listed
    park.draft = getattr(first, "draft", None)
    return park


def check_challenge(form: Form, submit: bool) -> None:
    """A visible challenge frame parks a fill `captcha`; in the user's own window or the user's live view, a submit's, it is the user's to
    solve (§2.7)."""
    if not submit and form.challenge():
        raise Park("captcha", {"name": "captcha", "label": "a challenge frame", "kind": "captcha", "options": []},
                   "The page shows a CAPTCHA challenge. The filler never solves one.")


NO_WATCHDOG = "the deadline watchdog is unavailable"   # no driver PID to end: the wait's other bounds stand (the checks of ad11787)


def wait_for_submit(form: Form, live: "Live | None" = None) -> str:
    """Wait for the user to submit, up to SUBMIT_WAIT_MINUTES (§2.7): "confirmed" once the URL turns to a confirmation path or
    the form leaves the page with a thank-you message; "closed" when the window is closed, or in the live view at the user's
    end event; else "timed_out". It only watches: no click, no key of its own; in the live view it applies the user's input,
    exactly as the user made it."""
    import time
    if BEFORE_WAIT is not None:
        BEFORE_WAIT(form.page)
    import threading
    deadline = time.monotonic() + SUBMIT_WAIT_MINUTES * 60
    try:
        form.page.set_default_timeout(PAGE_MS)        # one pass never waits out Playwright's default
    except Exception:
        pass
    watchdog = threading.Timer(SUBMIT_WAIT_MINUTES * 60, kill_browser, args=(form,))   # a hung call can't hold the wait
    watchdog.daemon = True
    watchdog.start()
    try:
        return watch(form, deadline, live)
    finally:
        watchdog.cancel()


def watch(form, deadline: float, live: "Live | None" = None) -> str:
    """The wait's passes (wait_for_submit): the deadline first, outside any error handling; in the live view each pass
    also applies the user's new input, in order, and writes the page's frame, every LIVE_POLL_MS."""
    import time
    poll = LIVE_POLL_MS if live is not None else POLL_MS

    def over() -> bool:
        """The deadline, or the watchdog's kill at it: its timer's clock and time.monotonic() can disagree (issue 1439)."""
        return time.monotonic() >= deadline or getattr(form, "watchdog_fired", False)
    while True:
        if over():                                    # outside the try: a pass that keeps raising still ends (§2.7)
            return "timed_out"
        try:
            if form.page.is_closed():
                return "timed_out" if over() else "closed"   # the kill may land since the check above (issue 2008)
            if CONFIRM_URL.search(form.page.url):
                return "confirmed"
            if form.page.locator(gh.FORM).count() == 0 and THANKS.search(form.page.locator("body").inner_text(timeout=PAGE_MS)):
                return "confirmed"
            if live is not None:
                if live.apply(form.page):             # the user's end event: Done, with no confirmation found
                    return "closed"
                live.frame(form.page)
            form.page.wait_for_timeout(poll)
        except Exception:                             # closed only when the page is closed or the browser gone (§2.7)
            if over():                                # the watchdog ended a call at the deadline
                return "timed_out"
            if gone(form):
                return "closed"
            time.sleep(poll / 1000)                   # the navigation after the user's click, say: wait one poll, look again


# ------------------------------------------------------------- the live view: frames out, the user's input in (§2.7, §8)

LIVE_FIELDS = {"tap": {"type", "x", "y"}, "scroll": {"type", "dy"}, "text": {"type", "text"}, "key": {"type", "key"},
               "end": {"type"}}                     # each event's fields, exactly


def live_refusal(event, viewport: dict) -> str | None:
    """Why one live-view event can't be taken, or None (§5): one JSON object with exactly its type's fields
    (LIVE_FIELDS), a tap inside the viewport, a scroll at most a viewport's height either way, text of 1 to LIVE_TEXT_MAX
    characters, a key from LIVE_KEYS, or the end. The reason never quotes the event, so the user's text never comes back."""
    if not isinstance(event, dict):
        return "An event is one JSON object."
    kind = event.get("type")
    if not isinstance(kind, str) or kind not in LIVE_FIELDS:
        return "An event is a tap, a scroll, text, a key or the end."
    if set(event) != LIVE_FIELDS[kind]:
        return f"A {kind} takes {', '.join(sorted(LIVE_FIELDS[kind] - {'type'})) or 'nothing else'}."
    if kind == "tap":
        x, y = event.get("x"), event.get("y")
        if not all(isinstance(v, int) and not isinstance(v, bool) for v in (x, y)) \
                or not (0 <= x < viewport["width"] and 0 <= y < viewport["height"]):
            return "A tap must fall inside the page."
    elif kind == "scroll":
        dy = event.get("dy")
        if not isinstance(dy, int) or isinstance(dy, bool) or dy == 0 or abs(dy) > viewport["height"]:
            return "A scroll moves at most the page's height, up or down."
    elif kind == "text":
        text = event.get("text")
        if not isinstance(text, str) or not 1 <= len(text) <= LIVE_TEXT_MAX:
            return f"Text holds 1 to {LIVE_TEXT_MAX:,} characters."
    elif kind == "key":
        if event.get("key") not in LIVE_KEYS:
            return "That key isn't one the live view sends."
    return None


class Live:
    """One live-view session (§2.7, §8): out/live/<application>/, holding the page's latest frame (frame.jpg, beside it
    frame.json with a counter, the time and the page's host) and the user's input (input.jsonl, one event a line, appended by
    the API). Created empty when the submit starts and deleted when it ends, on every path. The user's text lives only there:
    never logged, never in a result."""

    def __init__(self, application_id: int, viewport: dict):
        self.folder = LIVE / str(application_id)
        self.viewport = {"width": int(viewport["width"]), "height": int(viewport["height"])}
        self.read = 0                                 # bytes of input.jsonl already applied
        self.counter = 0
        self.last = None                              # the last frame written, to skip an unchanged one
        self.taken = None                             # when the last frame was taken (time.monotonic)
        self.shown = None                             # called once, as the first frame is written: window_opened

    def start(self) -> None:
        import shutil
        shutil.rmtree(self.folder, ignore_errors=True)   # a session before this one left nothing to replay
        self.folder.mkdir(parents=True)
        (self.folder / "input.jsonl").write_bytes(b"")

    def close(self) -> None:
        import shutil
        shutil.rmtree(self.folder, ignore_errors=True)

    def events_from_start(self) -> list[dict]:
        """Every whole event in input.jsonl, from its first line."""
        self.read = 0
        return self.events()

    def events(self) -> list[dict]:
        """The user's new events, in order: whole lines only, so an append still being written waits for the next pass."""
        import json
        try:
            with open(self.folder / "input.jsonl", "rb") as f:
                f.seek(self.read)
                data = f.read()
        except OSError:
            return []
        end = data.rfind(b"\n")
        if end < 0:
            return []
        self.read += end + 1
        out = []
        for line in data[:end].split(b"\n"):
            try:
                event = json.loads(line)
            except ValueError:
                continue
            if isinstance(event, dict):
                out.append(event)
        return out

    def apply(self, page) -> bool:
        """Apply the user's new input to the page, exactly as the user made it and nothing else: a tap as page.mouse.click in the
        page's CSS pixels, a scroll as page.mouse.wheel, text as page.keyboard.type, a key from LIVE_KEYS. True at the user's
        end event. An event the API should have refused is skipped; one that fails is dropped, its error unrecorded,
        so the user's text never reaches a log."""
        for event in self.events():
            if live_refusal(event, self.viewport) is not None:
                continue
            kind = event["type"]
            if kind == "end":
                return True
            try:
                if kind == "tap":
                    page.mouse.click(event["x"], event["y"])
                elif kind == "scroll":
                    page.mouse.wheel(0, event["dy"])
                elif kind == "text":
                    page.keyboard.type(event["text"])
                elif kind == "key":
                    page.keyboard.press(event["key"])
            except Exception:                         # a navigation mid-tap, say: the next pass looks again
                pass
        return False

    def frame(self, page, clock=None) -> bool:
        """The viewport as a JPEG, at most LIVE_FPS a second and only when it changed: written to a temporary file and
        renamed into place, then frame.json. True when a frame was written."""
        import datetime as dt
        import json
        import time
        from urllib.parse import urlsplit
        now = (clock or time.monotonic)()
        if self.taken is not None and now - self.taken < 1 / LIVE_FPS:
            return False
        self.taken = now
        image = page.screenshot(type="jpeg", timeout=PAGE_MS)
        if image == self.last:
            return False
        self.last = image
        self.counter += 1
        put(self.folder / "frame.jpg", image)
        put(self.folder / "frame.json", json.dumps({
            "counter": self.counter, "at": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "host": urlsplit(page.url).hostname}).encode())
        if self.counter == 1 and self.shown is not None:
            self.shown()
        return True


def put(path: Path, data: bytes) -> None:
    """Write a file whole: a temporary file beside it, renamed into place, so a reader never sees half of it."""
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def live_session(application_id: int) -> dict | None:
    """The live view's frame.json for an application, or None before the first frame or after the session ended."""
    import json
    try:
        return json.loads((LIVE / str(application_id) / "frame.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def shut(form, session) -> None:
    """Close the browser and end the Playwright session on every path; one the deadline's watchdog already killed is
    gone, and closing it again never raises past here."""
    try:
        if form is not None:
            form.close()
    except Exception:
        pass
    finally:
        try:
            session.__exit__(None, None, None)
        except Exception:
            pass


def driver_pid(session) -> int | None:
    """The Playwright driver's process id, which the deadline's watchdog kills; None when it can't be read."""
    for owner in ("_connection", "_client"):         # older Playwright keeps the transport on _connection, 1.65 on _client
        try:
            return getattr(session, owner)._transport._proc.pid
        except Exception:
            pass
    real = getattr(session, "real", None)    # a test's wrapper around Playwright's own
    return driver_pid(real) if real is not None and real is not session else None


def kill_browser(form) -> None:
    """At the deadline, from the watchdog's thread: end the Playwright driver, so any call blocked on the page returns
    with an error and the wait ends timed_out; Chromium exits when its pipe closes. Playwright's sync calls can't be made
    from another thread, so this is the one thing the watchdog does (§2.7)."""
    import os
    import signal
    form.watchdog_fired = True                        # before the kill: the wait reads it as the deadline (issue 1439)
    pid = getattr(form, "driver_pid", None)
    if pid:
        try:
            os.kill(pid, signal.SIGKILL)
        except OSError:
            pass


def gone(form: Form) -> bool:
    """Is the user's window closed, or the browser disconnected? A failing check counts as gone."""
    try:
        return form.page.is_closed() or not form.browser.is_connected()
    except Exception:
        return True


def submitted(conn, application: dict, stored: dict, outcome: str, shot: str | None, url: str, text: str | None = None,
              lines: list[str] | None = None, ask: bool = True) -> dict:
    """What a submit's wait found, stored (§2.7): confirmed, the application sent now, its submit_mode kept parked and the
    posting applied, as Record as sent does; else not submitted, asked about in the console, never retried by itself.
    `ask` false (a live view the user ended before its first frame) records no question: the user never saw the form."""
    with db.transaction(conn):
        now = db.now(conn)
        if outcome == "confirmed":
            db.update(conn, "application", application["id"], {"submitted_at": now, "submit_mode": "parked",
                                                               "answers": {**stored, "confirmation": {"screenshot": shot, "at": now, "url": url,
                                                                                            **({"text": text} if text else {}),
                                                                                            **({"lines": lines} if lines is not None else {})},
                                                                           "unconfirmed": None}})
            db.update(conn, "posting", application["posting_id"], {"state": "applied"})
            return {"application_id": application["id"], "submitted": True, "screenshot_path": shot}
        if ask:
            db.update(conn, "application", application["id"], {"answers": {**stored, "unconfirmed": {"reason": outcome, "at": now}}})
    return {"application_id": application["id"], "submitted": False, "reason": outcome}


def row(field: dict, got: dict, option) -> dict:
    """One trace row (§2.7): with `dom`, the element id the fill used, so the browser's plan needs no Greenhouse fetch;
    under policy.jev_fields decide with `decided`, and form_decide's `why` and `review` where it gave them (issue 1803)."""
    return {"name": field["name"], "dom": field["dom"], "label": field["label"], "type": field["kind"], "required": field["required"],
            "answer": None if got["answer"] is None else shown(got["answer"]) if not isinstance(got["answer"], list)
            else [shown(v) for v in got["answer"]], "source": got["source"], "option": option,
            **({k: got[k] for k in ("decided", "why", "review") if got.get(k)} if got.get("decided") else {})}


class Went:
    """A fill's progress (§2.7, issue 457): the form's field count, written once its fields are known, and each field
    the fill has gone through, written as it goes into the running job's result (jobs.write_progress). Changes nothing
    the fill does."""

    def __init__(self, conn, job_id: int | None, total: int):
        self.conn, self.job_id, self.total, self.filled = conn, job_id, total, 0
        jobs.write_progress(conn, job_id, filled=0, fields=total)

    def __call__(self) -> None:
        self.filled += 1
        jobs.write_progress(self.conn, self.job_id, filled=self.filled, fields=self.total)


def run_fill(form: Form, fields: list[dict], plan: dict, application: dict, cap: int,
             went: Callable[[], None] | None = None) -> list[dict]:
    """Fill every field that has an answer; record every field (§2.7). `went`, told as each field's row is recorded."""
    trace = []
    for f in fields:
        if went is not None and trace:
            went()                                    # the field before this one is recorded
        got = plan.get(f["name"]) or {"answer": None, "source": EMPTY}
        if f["kind"] == "consent" and not form.present(f["dom"]):
            trace.append(row(f, {"answer": None, "source": YOURS}, None))
            continue
        if got["source"] in (YOURS, EMPTY) or (got["answer"] is None and got["source"] != "résumé"):
            if got["source"] in (EMPTY, HIS) and f["required"]:
                raise nothing_answers(f, got)
            trace.append(row(f, got, None))
            continue
        if form.actions >= cap:
            raise Park("action_cap", f, f"The fill reached policy.apply_actions ({cap}) actions.")
        if not form.present(f["dom"]):                # never a 30-second wait on an element that isn't there
            raise Park("not_on_page", f, "The form doesn't show this field on the page.")
        option = None
        if got["source"] == "résumé":
            form.upload(f["dom"], pdf_path(application), resume_name(application))
            got = {**got, "answer": resume_name(application), "source": "résumé"}
        elif f["kind"] in ("choice", "multi", "phone_country", "suggest"):
            category = got["source"].removeprefix("profile:demographics.") if got["source"].startswith("profile:demographics.") else None
            if got.get("decided"):                   # exact text alone: PLAIN's word table isn't read under decide
                category = None
            if f["options"]:
                option_for(f, got["answer"], f["options"], category)   # parks before the page when no option can take it
            option = form.choose(f, got["answer"], category, own=got["source"] == "you")
            option = option if f["kind"] == "multi" else option[0]
        else:
            form.fill_text(f["dom"], shown(got["answer"]))
        trace.append(row(f, got, option))
    if went is not None and trace:
        went()                                        # the last field is recorded
    return trace


# The phone country picker's shown value (#72), the same in extension/form.js's countryShown: the chosen value's text,
# and each flag element's ISO code, from its class ("flag-us", "fi-us", "iti__us") or its alt, title or aria label.
COUNTRY_SHOWN = """(id) => { const e = document.getElementById(id); if (!e) return null;
    const shell = e.closest('.select-shell') || e.closest('.select__container') || e.parentElement;
    const values = [...shell.querySelectorAll('.select__single-value')];
    const codes = [];
    for (const el of [...shell.querySelectorAll('*')].filter(x => !x.closest('[role=listbox]') && x !== e)) {
      for (const a of ['alt', 'title', 'aria-label']) { const v = (el.getAttribute(a) || '').trim();
        if (/^[A-Za-z]{2}$/.test(v)) codes.push(v.toUpperCase()); }
      const cls = typeof el.className === 'string' ? el.className : (el.getAttribute('class') || '');
      if (/flag|\\bfi\\b|iti/i.test(cls)) for (const t of cls.split(/\\s+/)) { const m = t.match(/[-_]([a-z]{2})$/i);
        if (m) codes.push(m[1].toUpperCase()); }
    }
    return {text: values.map(v => v.innerText.trim()).join(' '), codes}; }"""
REGIONAL = re.compile("[\U0001F1E6-\U0001F1FF]{2}")   # a flag emoji: two regional indicator letters


def flag_codes(text: str) -> list[str]:
    """The ISO code of each flag emoji in `text`: its two regional indicator letters (#72)."""
    return ["".join(chr(ord(c) - 0x1F1E6 + ord("A")) for c in m) for m in REGIONAL.findall(text or "")]


def country_landed(shown: dict, code, option) -> bool:
    """Does the phone country picker show the country filled (#72)? Its entry's whole text, as today; or the shown
    "+<code>" is DIAL of identity.phone_country and every flag shown, as an emoji or an element, is that country's, any
    name beside them being its own. A flag or a code for another country fails: Canada's flag with "+1" never passes
    for US."""
    text = " ".join(str((shown or {}).get("text") or "").split())
    if text and gh.normal(text) == gh.normal(option):
        return True
    iso = str(code or "").strip().upper()
    dial = DIAL.get(iso)
    flags = flag_codes(text) + [str(c).upper() for c in (shown or {}).get("codes") or []]
    dials = re.findall(r"\+\s*(\d+)", text)
    rest = gh.normal(REGIONAL.sub(" ", re.sub(r"\+\s*\d+", " ", text)))
    return (bool(dial) and bool(dials) and all(d == dial for d in dials) and all(f == iso for f in flags)
            and (not rest or rest == gh.normal(COUNTRIES.get(iso, ""))))


DIAL = {"US": "1", "CA": "1", "GB": "44", "IE": "353", "DE": "49", "FR": "33", "NL": "31", "ES": "34", "IT": "39",
        "PT": "351", "CH": "41", "AT": "43", "BE": "32", "SE": "46", "NO": "47", "DK": "45", "FI": "358", "PL": "48",
        "AU": "61", "NZ": "64", "JP": "81", "KR": "82", "CN": "86", "IN": "91", "SG": "65", "IL": "972", "AE": "971",
        "TR": "90", "IR": "98", "BR": "55", "MX": "52", "AR": "54", "ZA": "27"}
URLISH = re.compile(r"^(https?://|www\.)|\.[a-z]{2,}(/|$)", re.I)


def same_meaning(field: dict, shown_now, wanted, prof: dict) -> bool:
    """Does the page show what was filled, as the widget means it, not as it formats it (§2.7)? A
    phone compares digits, the country's dialing code allowed in front; a URL ignores its scheme, `www.` and a trailing
    slash; other text ignores leading and trailing space and case."""
    now, want = str(shown_now or ""), str(wanted or "")
    if field["dom"] == "phone" or field["kind"] == "phone":
        digits = lambda s: re.sub(r"\D", "", s)
        code = DIAL.get(str(value_of(prof, "identity.phone_country") or "").strip().upper(), "")
        a, b = digits(now), digits(want)
        return bool(a) and (a == b or (code and (a == code + b or b == code + a)))
    if URLISH.search(want.strip()):
        url = lambda s: re.sub(r"^www\.", "", re.sub(r"^https?://", "", s.strip(), flags=re.I), flags=re.I).rstrip("/").casefold()
        return url(now) == url(want)
    return now.strip().casefold() == want.strip().casefold()


RESUME_WAIT_S, RESUME_POLL_S = 10.0, 0.25           # how long the page has to show an attached résumé, and how often it's read
DIAGNOSTIC_CHARS = 300                               # the field's text a park keeps


def stem_words(text: str) -> str:
    """A file name or a field's text as compared: case, "_" and "-" against a space, and runs of space, set aside."""
    return " ".join(re.sub(r"[_\-]+", " ", str(text)).casefold().split())


def name_shown(text: str, name: str) -> bool:
    """The page shows the file's name (§2.7): whole, case and "_" against a space aside, or shortened with "…" or "..."
    keeping the extension, the part before it a start of the name (three characters or more) and the part after it its end."""
    shown, whole = stem_words(text), stem_words(name)
    if whole in shown:
        return True
    stem, dot, ext = whole.rpartition(".")
    if not dot:
        return False
    for line in shown.split("\n") if "\n" in shown else [shown]:
        for m in re.finditer(rf"(?:…|\.\.\.)\s*(\S*?)\.?{re.escape(ext)}(?!\w)", line):   # "Re...pdf": the ellipsis takes the dot
            words, tail = line[:m.start()].split(), m[1]
            heads = [" ".join(words[k:]) for k in range(len(words))]   # the shortened name may start anywhere on its line
            if stem.endswith(tail) and any(len(h) >= 3 and stem.startswith(h) for h in heads):
                return True
    return False


def resume_verdict(state: dict, name: str) -> str | None:
    """None when the page really holds the résumé, else why not (§2.7): no error under the field;
    the input's first file is the PDF; and the page shows its name, or its own controls changed as an attach changes them
    (a Remove or Replace control, the Attach button gone). An input the page swapped out needs both: the name and a Remove
    or Replace control."""
    if state.get("error"):
        return "The resume field shows an error."
    if state.get("input"):
        files = state.get("files") or []
        if not files:
            return "No file is attached to the resume field."
        if files[0] != name:
            return "A different file is attached to the resume field."
        if name_shown(state.get("text", ""), name) or (state.get("remove") and not state.get("attach")):
            return None
        return "The form doesn't show the resume attached."
    if name_shown(state.get("text", ""), name) and state.get("remove"):
        return None
    return "The resume field's input is gone and the form doesn't show the resume attached."


def resume_diagnostics(state: dict) -> dict:
    """What a résumé park keeps for the next time: the field's own text, its files' names and any error. Only the résumé
    field: never another field's value (§2.7)."""
    return {"text": " ".join(str(state.get("text", "")).split())[:DIAGNOSTIC_CHARS], "files": list(state.get("files") or []),
            "error": str(state.get("error") or "")[:DIAGNOSTIC_CHARS], "input": bool(state.get("input")),
            "remove": bool(state.get("remove")), "attach": bool(state.get("attach"))}


def resume_attached(form: Form, field: dict, name: str, *, wait_s: float = RESUME_WAIT_S, poll_s: float = RESUME_POLL_S) -> None:
    """The résumé read back (§2.7): the page has about RESUME_WAIT_S seconds to show it attached, read every poll_s; an
    error under the field parks at once. A park records the field's diagnostics."""
    import time
    deadline = time.monotonic() + wait_s
    while True:
        state = form.file_state(field["dom"], field["name"])
        why = resume_verdict(state, name)
        if why is None:
            return
        if state.get("error") or time.monotonic() >= deadline:
            raise Park("readback", field, why, diagnostics=resume_diagnostics(state))
        time.sleep(poll_s)


def readback(form: Form, trace: list[dict], fields: list[dict], application: dict, prof: dict | None = None):
    """Every field read back from the page (§2.7): a value that didn't land, or a required field still empty that isn't
    yours at submit, parks."""
    by_name = {f["name"]: f for f in fields}
    for t in trace:
        f = by_name.get(t["name"])
        if f is None or t["source"] in (YOURS, EMPTY, HIS):
            continue
        if t["source"] == "résumé":
            resume_attached(form, f, resume_name(application))
            continue
        want = t["option"] if t["option"] is not None else t["answer"]
        if f["kind"] == "phone_country":              # the flag and "+1", not the entry's name (#72)
            if not country_landed(form.country_shown(f["dom"]), t["answer"], want):
                raise Park("readback", f, "The page doesn't show the answer filled.")
            continue
        now = form.read(f)
        if isinstance(now, list):
            ok = [gh.normal(x) for x in now] == [gh.normal(x) for x in (want if isinstance(want, list) else [want])]
        else:
            ok = same_meaning(f, now, want, prof or {})
        if not ok:
            raise Park("readback", f, "The page doesn't show the answer filled.")
    mine = {t["name"] for t in trace if t["source"] == YOURS}
    doms = {f["dom"]: f for f in fields}
    for e in form.empty_required():
        f = doms.get(e["id"])
        if f is not None and f["name"] in mine:
            continue
        if f is None and (CONSENT.search(e["label"] or "") or CONSENT.search(e["name"] or "") or e["kind"] == "checkbox"):
            continue                                  # a consent the API doesn't list: yours at submit
        raise Park("needs_you", f or {"name": e["id"] or e["name"], "label": e["label"], "kind": e["kind"], "options": []},
                   "A required field is still empty after the fill.")


FROM_WORDS = {"profile": "your profile", "bank": "a saved answer", "you": "you", "résumé": "the resume", YOURS: YOURS,
              EMPTY: EMPTY, "draft": "your draft, to review", "yours to answer": "yours to answer"}   # the last two: #162


def trace_view(answers: dict) -> dict | None:
    """What a filled application's detail shows (§6): each field as question, answer and where it came from, and one
    count line, "14 from your profile, 2 saved answers, 1 from you, 1 résumé, 3 yours at submit, 2 left empty", whose
    numbers sum to the trace; None before a fill."""
    fields = (answers or {}).get("fields")
    if not fields:
        return None
    rows = []
    for f in fields:
        kind, _, key = f["source"].partition(":")
        answer = f["option"] if f.get("option") is not None else f.get("answer")
        rows.append({"question": f["label"] or f["name"], "answer": ", ".join(answer) if isinstance(answer, list) else answer,
                     "from": FROM_WORDS.get(kind, kind) + (f" ({key})" if kind == "profile" and key else "")})
    count = lambda k: sum(1 for f in fields if f["source"].split(":")[0] == k)
    parts = [(count("profile"), "from your profile"), (count("bank"), "saved answer"), (count("you"), "from you"),
             (count("résumé"), "resume"), (count(YOURS), YOURS), (count(EMPTY), EMPTY)]
    parts += [(n, words) for n, words in ((count(DRAFT), "drafts to review" if count(DRAFT) != 1 else "draft to review"),
                                         (count(HIS), HIS)) if n]   # a form answered in the user's browser (#162)
    line = ", ".join(f"{n} {'saved answers' if words == 'saved answer' and n != 1 else words}" for n, words in parts)
    return {"rows": rows, "line": line}


SUBMIT_STATES = {"queued": "Submit queued", "held": "Submit queued", "needs_input": "Submit is waiting in Needs you"}


def submit_job(conn, application_id: int) -> dict | None:
    """The application's submit still to finish (queued, running, held or parked), or None."""
    return conn.execute(f"""SELECT id, state, json_extract(result, '$.reason') AS reason,
                                   json_extract(result, '$.{jobs.PROGRESS}') AS progress FROM job WHERE kind = 'fill_application' AND state IN ({', '.join('?' * len(db.PENDING))})
                            AND json_extract(payload, '$.application_id') = ? AND json_type(payload, '$.submit') = 'true'
                            ORDER BY id DESC LIMIT 1""", (*db.PENDING, application_id)).fetchone()


def submit_jobs(conn) -> dict:
    """Every application's submit still to finish, as `submit_job` finds each, by application id, in one query for the
    Applications list and Tonight's rows, never one per row (issue 880); each with its application's `submitted_at` and
    `answers`, still JSON, which `submit_view`'s checks read (issue 1442)."""
    out = {}
    for j in conn.execute(f"""SELECT j.id, j.state, json_extract(j.result, '$.reason') AS reason,
                                     json_extract(j.result, '$.{jobs.PROGRESS}') AS progress,
                                     json_extract(j.payload, '$.application_id') AS application_id,
                                     a.submitted_at, a.answers
                              FROM job j LEFT JOIN application a ON a.id = json_extract(j.payload, '$.application_id')
                              WHERE j.kind = 'fill_application' AND j.state IN ({', '.join('?' * len(db.PENDING))})
                              AND json_type(j.payload, '$.submit') = 'true' ORDER BY j.id DESC""", db.PENDING):
        out.setdefault(j["application_id"], j)       # the newest, as submit_job's LIMIT 1
    return out


def submit_view(conn, application: dict, pending: dict | None = None) -> dict:
    """What the console shows of an application's submit (§6): `waiting`, the job only while it runs (the user's window open on
    the user's Mac, or on the server the form filling or open in the live view), and `line` saying so; `pending`, a submit
    still to finish, its `line` "Submit queued" (queued or held) or "Submit is waiting in Needs you" (parked); `ask`, why
    a window or a live view ended with no confirmation (closed, timed out, or the worker crashed mid-wait), until the user says
    whether it went through; `confirmation`, whether there is a confirmation screenshot; `left`, the questions left for
    the user; `screen`, whether this machine can show the user's window. With no screen (the server) a running submit's line is
    FILLING_LINE until the live view's first frame, then NO_DISPLAY, never WAIT_LINE (§2.7). While the submit runs and
    its form's fields are known, `filled` and `fields`: the fields its fill has gone through of the form's (issue 457).
    `pending`, a list's `submit_jobs`, read once for every row (issue 880)."""
    answers = application["answers"] or {}
    job = None if application["submitted_at"] is not None else submit_job(conn, application["id"]) if pending is None \
        else pending.get(application["id"])
    unconfirmed = answers.get("unconfirmed") or {}
    left = [f["label"] or f["name"] for f in answers.get("fields") or [] if f["source"] in (YOURS, EMPTY, HIS)]
    screen = SCREEN_CHECK()
    running = job is not None and job["state"] == "running"
    ask = unconfirmed.get("reason") if unconfirmed and not unconfirmed.get("answered") and not running else None
    line = running_line(application["id"], screen) if running \
        else SUBMIT_STATES.get(job["state"]) if job and not ask else None
    session = browser_state(conn, answers) if application["submitted_at"] is None else None
    if session == "timed_out" and not ask:           # no report for the wait: asked on read, no timer (part three)
        ask = "timed_out"
    browser = session if session in BROWSER_LINES else None
    return {"waiting": job["id"] if running else None, "pending": job["state"] if job else None,
            "line": BROWSER_LINES[browser] if browser else line, "ask": ask,
            "confirmation": bool((answers.get("confirmation") or {}).get("screenshot") or (answers.get("confirmation") or {}).get("text")),
            "confirmation_page": confirmation_page(answers), "left": left,
            "screen": screen, "browser": browser, **(fill_count(job) if running else {})}


def row_submit(conn, application_id: int | None, submits: dict) -> dict:
    """What Tonight's row says of its page's submit (§5, GET /api/tonight), from `submit_view` over `submit_jobs`' one
    read: `submit_said`, its line, None with no submit still to finish, on a sent application and while an ended window
    asks "Did it go through?"; `submit_live`, whether there is a live view to see, by the rule the workspace's bar uses
    (fill.ts's fromRead): a submit queued, held or running, never one parked in Needs you, a form filled in the user's browser,
    or one whose window is open on the user's Mac (issue 1442)."""
    job = submits.get(application_id)
    if job is None:
        return {"submit_said": None, "submit_live": False}
    view = submit_view(conn, {"id": application_id, "submitted_at": job["submitted_at"],
                              "answers": json.loads(job["answers"] or "{}")}, submits)
    if view["pending"] is None or view["ask"]:
        return {"submit_said": None, "submit_live": False}
    window = view["screen"] and view["waiting"] is not None
    return {"submit_said": view["line"],
            "submit_live": view["pending"] != "needs_input" and view["browser"] != "filled" and not window}


def fill_count(job) -> dict:
    """A running fill's {filled, fields} from its job's progress, {} before its form's fields are known (issue 457)."""
    try:
        numbers = json.loads(job["progress"] or "null")
    except (TypeError, ValueError):
        return {}
    if not isinstance(numbers, dict) or not all(type(numbers.get(k)) is int for k in ("filled", "fields")):
        return {}
    return {"filled": numbers["filled"], "fields": numbers["fields"]}


# ------------------------------------------------------------- step 9, part three: submit in the user's own browser

# on the user's laptop, in Chrome, a small extension (extension/) opens the form in a new tab of the user's browser and
# fills it from the stored trace; the user checks it, types the code Greenhouse emails, and clicks Submit themselves (§2.7).
BROWSER_LINES = {"filling": "Filling in your browser", "filled": "Filled in your browser. Check it and click Submit there."}
REFILL = "Fill it again first: it's free, the stored picks are used and no model is called."
SUBMIT_PENDING = "A submit of this application is still to finish on the server: let it finish, or settle it in Needs you."
BROWSER_OPEN = "The form is open in your browser: submit it there, or close its tab, before submitting here."
BROWSER_FILLED_HOURS = 2                             # a filled tab stays open this long from its last report (fix round 1)
ABORTED = ("not_greenhouse", "resume", "tab", "no_answer")   # why a start the extension couldn't finish ended


CONFIRMATION_LINES = 6                               # the confirmation page's first lines the Confirmation section shows


def confirmation_file(answers: dict):
    """A browser submit's confirmation text, browser-<n>-confirmation.txt, as a file under SHOTS, or None (fix round 2)."""
    return db.file_under(((answers or {}).get("confirmation") or {}).get("text"), SHOTS)


def first_lines(text: str) -> list[str]:
    """The confirmation page's first CONFIRMATION_LINES non-empty lines, stored with the confirmation when the
    `submitted` report is written (fix round 3)."""
    return [line.strip() for line in (text or "").splitlines() if line.strip()][:CONFIRMATION_LINES]


def confirmation_page(answers: dict) -> dict | None:
    """What the Confirmation section shows of a browser submit, in place of a screenshot (fix rounds 2 and 3): the page's
    URL and its first lines, as stored in answers.confirmation, never read from disk; None for a confirmation without them."""
    confirmation = (answers or {}).get("confirmation") or {}
    if "lines" not in confirmation:
        return None
    return {"url": confirmation.get("url"), "lines": confirmation["lines"]}


def browser_state(conn, answers: dict) -> str | None:
    """The browser session's state, computed when the row is read (§2.7, part three): None with no session or once it
    ended (submitted, closed, aborted, or its question answered); "timed_out" past its deadline (browser_deadline) with
    no submitted or closed report; else "filled" once the extension reported its fill, before that "filling"."""
    import datetime as dt
    b = (answers or {}).get("browser") or {}
    if not b.get("token") or b.get("ended"):
        return None
    now = dt.datetime.fromisoformat(db.now(conn).replace("Z", "+00:00"))
    if now >= dt.datetime.fromisoformat(browser_deadline(b).replace("Z", "+00:00")):
        return "timed_out"
    return "filled" if b.get("filled_at") else "filling"


def browser_deadline(b: dict) -> str:
    """When a session stops waiting, in §1's format: BROWSER_FILLED_HOURS after its last `filled` report, since the user may be
    writing answers; with no report, SUBMIT_WAIT_MINUTES after its start (fix round 1)."""
    import datetime as dt
    if b.get("filled_at"):
        since, wait = b["filled_at"], dt.timedelta(hours=BROWSER_FILLED_HOURS)
    else:
        since, wait = b["started_at"], dt.timedelta(minutes=SUBMIT_WAIT_MINUTES)
    end = dt.datetime.fromisoformat(since.replace("Z", "+00:00")) + wait
    return end.strftime("%Y-%m-%dT%H:%M:%SZ")


def written(t: dict) -> bool:
    """A written question, the user's in the browser: a textarea, or a text field whose label asks why (§2.7). Putting the
    drafts into the page is a later build."""
    return t.get("type") == "textarea" or (t.get("type") == "text" and bool(WHY.search(t.get("label") or "")))


def browser_refusal(conn, application: dict, posting: dict) -> str | None:
    """Why no browser session can start (§2.7, §5): what a fill refuses (off Greenhouse, sent, no PDF), a form not yet
    filled, a trace from before this build (no `dom`), or a submit still to finish on the server."""
    if why := refusal(conn, application):
        return why
    fields = (application["answers"] or {}).get("fields")
    if not fields:
        return NOT_FILLED
    if any(not t.get("dom") for t in fields):
        return REFILL
    if submit_job(conn, application["id"]):
        return SUBMIT_PENDING
    return None


def browser_plan(application: dict) -> dict:
    """What the extension fills, from the stored trace alone (§2.7, part three): the form's URL, the résumé's file name,
    the confirmation patterns as source text (CONFIRM_URL and THANKS, one copy), and one entry per trace row with its
    `dom`, `kind`, `label` and `required`; for a field the fill answered, the text, or the exact option(s) it picked with
    what to type to find each (a location's city, the phone country's name, else the option itself), and for the phone
    country its ISO code, dialing code and name (`iso`, `dial`, `country`), which its read back takes (#72); `yours` for yours at
    submit, left empty, left to the user or a written question, which carry no value and are left untouched, but a written question the
    fill answered with the user's edit of its draft, which carries the user's text (issue 452)."""
    answers = application["answers"] or {}
    fields = answers.get("fields") or []
    country = next((t["answer"] for t in fields if t["name"] == "country" and t.get("answer")), None)
    entries = []
    mine = edits(answers)
    for t in fields:
        edited = t["source"] == "you" and t["name"] in mine and t["answer"] == mine[t["name"]]   # the user's edit (issue 452)
        yours = t["source"] in (YOURS, EMPTY, HIS, DRAFT) or (t["source"] != "résumé" and written(t) and not edited)
        entry = {"name": t["name"], "dom": t["dom"], "kind": t["type"], "label": t["label"], "required": t["required"],
                 "yours": yours}
        if yours:
            pass
        elif t["source"] == "résumé":
            entry["resume"] = True
        elif t.get("option") is not None:
            options = t["option"] if isinstance(t["option"], list) else [t["option"]]
            entry["options"] = options
            entry["typed"] = [typed_for(t, o) for o in options]
            if t["type"] == "phone_country":          # read back by its flag and "+<code>" too (#72)
                entry["iso"] = str(t["answer"] or "").strip().upper()
                entry["dial"] = DIAL.get(entry["iso"], "")
                entry["country"] = COUNTRIES.get(entry["iso"], "")
        else:
            entry["text"] = t["answer"]
            if t["dom"] == "phone" or t["type"] == "phone":
                entry["dial"] = DIAL.get(str(country or "").strip().upper(), "")
        entries.append(entry)
    return {"url": answers.get("url"), "resume": resume_name(application),
            "confirm": {"url": CONFIRM_URL.pattern, "thanks": THANKS.pattern, "flags": "i"}, "fields": entries}


def typed_for(t: dict, option: str) -> str:
    """What the fill typed to find an option (Form.choose): a location's city, the phone country's name, else the option."""
    if t["type"] in ("location", "suggest"):          # a trace from before issue 1806 calls the location `location`
        if t["dom"] != "candidate-location":
            return option
        where = city_state(t["answer"])
        return where[0] if where else option.split(",")[0].strip() if t["source"] == "you" else option
    if t["type"] == "phone_country":
        return COUNTRIES.get(str(t["answer"]).strip().upper(), option)
    return option


# ------------------------------------------------------------- Fill this form: a form read in the user's browser (#162)

# The
# extension reads the form on the page and sends its fields; the console answers each one here, in the request, with no
# job and no model call, by resolve's strict order, or under policy.jev_fields decide by form_decide.answer from Jev's
# read (§2.7, Fill this form).
PAGE_KINDS = ("text", "textarea", "choice", "multi", "checkbox", "file", "consent", "location",
              "suggest")                              # the form reader's, and a box whose suggestions load as the user types
NO_LINE = "No profile line matches this question."
HIS = "yours to answer"                               # a field the page answers leave to the user, with its line
DRAFT = "draft"                                       # the user's passing draft from Form questions, marked for the user's review


def page_refusal(conn, application: dict) -> str | None:
    """Why no form read in the user's browser is answered (§2.7, Fill this form): an application already sent, or no PDF. Any
    site: the form is on the page the user opened."""
    if application["submitted_at"] is not None or db.sent_application(conn, application["posting_id"]):
        return SENT
    if not application["resume_path"] or not pdf_path(application).is_file():
        return NO_PDF
    return None


def by_label(named: dict, labels: dict) -> dict:
    """Values kept by field name, by their field's label as gh.normal reads it; a label two values share is dropped,
    precision first, and a name with no known label is never matched (§2.7, Fill this form)."""
    out, clash = {}, set()
    for name, value in named.items():
        label = labels.get(name)
        if not label:
            continue
        key = gh.normal(label)
        if key in out and out[key] != value:
            clash.add(key)
        out[key] = value
    return {k: v for k, v in out.items() if k not in clash}


def page_sources(conn, application: dict) -> tuple[dict, dict, dict]:
    """What resolve reads for this application, by the question's label, since a page's own handle for a field is never
    a stored name: the user's answers (the trace's `you` rows, then the user's answers to its latest fill), apply_field's stored picks,
    and the user's drafts from Form questions (§2.7, Fill this form)."""
    stored = application["answers"] or {}
    trace = stored.get("fields") or []
    labels = {f["name"]: f.get("label") for f in (application.get("form") or {}).get("fields") or []}
    labels.update({t["name"]: t.get("label") for t in trace})
    mine = {t["name"]: t["option"] if t.get("option") is not None else t["answer"] for t in trace if t["source"] == "you"}
    job = conn.execute("SELECT * FROM job WHERE kind = 'fill_application' AND json_extract(payload, '$.application_id') = ? "
                       "ORDER BY id DESC LIMIT 1", (application["id"],)).fetchone()
    given = (db.decode("job", job)["payload"] if job else {}).get("answers") or {}
    mine = by_label({**mine, **given}, labels)
    picks = by_label(stored.get("picks") or {}, labels)
    drafts = {}
    for d in ((application.get("form_drafts") or {}).get("fields") or {}).values():
        if d.get("standard"):                         # YC's standard question is copied by hand, never put in a box (issue 714)
            continue
        drafts.setdefault(gh.normal(d.get("label") or ""), []).append(d)
    return mine, picks, {k: v[0] for k, v in drafts.items() if k and len(v) == 1}


def page_field(raw: dict) -> dict:
    """A field the page sent, as resolve reads a field off Greenhouse: group `form`, so the fixed table goes by its label;
    a location is a text box, and a box that suggests stays one (`suggest`, issue 1802). Its name is the page's
    handle under a prefix, so no handle is ever taken for a stored name (the résumé's `resume` among them)."""
    return {"name": f"page:{raw['key']}", "dom": None, "label": " ".join((raw.get("label") or "").split()),
            "kind": "text" if raw["kind"] == "location" else raw["kind"], "required": bool(raw.get("required")),
            "options": list(raw.get("options") or []), "group": "form", "description": raw.get("description") or ""}


def is_resume(field: dict) -> bool:
    """A file whose label names a résumé or CV and isn't a cover letter: the résumé (form_group's rule)."""
    return field["kind"] == "file" and bool(RESUME.search(field["label"])) and not is_cover_letter(field)


def decided(field: dict, prof: dict, conn, mine: dict, drafts: dict, read: dict | None, posting: dict | None) -> dict:
    """One page field's answer under policy.jev_fields decide: form_decide.answer from Jev's read of it, None when Jev
    couldn't be reached, what its options mean, and the posting's `triage_fields` (§2.7, One function that answers a
    field). The user's answers and drafts come by the question's label, as page_sources gives them."""
    from jobagent import form_decide                 # it imports this module: on use
    label, name = gh.normal(field["label"]), field["name"]
    named = lambda by: {name: by[label]} if label in by else {}   # noqa: E731
    meanings = ((read or {}).get("options") or {}).get("meanings")
    return form_decide.answer(field, read, meanings, prof, posting, named(mine), conn, named(drafts))


def page_answer(field: dict, prof: dict, conn, mine: dict, picks: dict, drafts: dict, read: dict | None = None,
                posting: dict | None = None, *, mode: str | None = None) -> dict:
    """One page field's answer. Under policy.jev_fields decide (`mode`, absent the policy's) it is `decided`'s, from Jev's
    `read` of the field and the posting; under off and report neither is looked at, and a box that suggests is a text box.

    Then it goes in resolve's strict order with no model call (§2.7, Fill this form): {source} with
    `value` (text, or a multi's list), `options` (a choice's exact option texts) or `file` "resume"; `review` true on a
    draft; `yours` true with `why` for what is the user's. A written question or a cover letter the bank and the user's answers leave
    open takes the user's draft when it passed its checks, required or not; with none, or one that failed, a required one is the user's
    with the written lines (WRITTEN_NONE, WRITTEN_FAILED) and an optional one is left empty, as resolve has it. A legal
    name comes only from identity.legal_name; without it the field is the user's, NO_LINE (rule 2, fix round 1)."""
    from jobagent import fields as field_read
    if (mode or field_read.mode()) == "decide":
        return decided(field, prof, conn, mine, drafts, read, posting)
    if field["kind"] == "suggest":
        field = {**field, "kind": "text"}
    label = gh.normal(field["label"])
    name = field["name"]
    if is_resume(field):
        return {"source": "résumé", "file": "resume"}
    mine = {name: mine[label]} if label in mine else {}
    picks = {name: picks[label]} if label in picks else {}
    drafts = {name: drafts[label]} if label in drafts else {}
    his = lambda why: {"source": HIS, "yours": True, "why": why}   # noqa: E731
    passing = form_group(field) in ("written", "cover_letter") and field["kind"] in ("text", "textarea") \
        and bool((drafts.get(name) or {}).get("text") and (drafts.get(name) or {}).get("passed"))
    legal_name = label_key(field) == LEGAL_NAME
    try:
        got = resolve(field, prof, conn, mine, picks, drafts)
        if passing and (got is None or got["source"] == EMPTY):   # nothing of the user's or the bank's: the user's draft, to review
            raise written_park(field, drafts)
    except Park as p:
        if legal_name and p.reason == "missing_profile_key":    # no legal name entry: the user's, never first and last joined
            return his(NO_LINE)
        if p.draft:                                   # never typed with an open mark; an empty optional one goes (1167)
            value = typed_text(p.draft)
            return his(OPEN_MARK_LINE) if value is None else {"source": DRAFT, "value": value, "review": True}
        return his(p.why)
    if got is None:                                   # apply_field's to say, and this answers with no model call
        return his(NO_LINE)
    if got["source"] == YOURS:
        return {"source": YOURS, "yours": True}
    if legal_name and got["source"] == EMPTY:       # optional or not, a legal name nobody gave is the user's (rule 2)
        return his(NO_LINE)
    if got["source"] == EMPTY or got["answer"] is None:
        return {"source": EMPTY}
    if got["source"] == f"profile:{PHONE_KEY}" and field["kind"] == "choice" and field["options"]:
        try:                                          # the picker's entry for the ISO code (#312)
            return {"source": got["source"], "options": country_options(field, got["answer"], field["options"])}
        except Park as p:
            return his(p.why)
    if field["kind"] in ("choice", "multi") and field["options"]:
        category = got["source"].removeprefix("profile:demographics.") if got["source"].startswith("profile:demographics.") else None
        try:
            return {"source": got["source"], "options": option_for(field, got["answer"], field["options"], category)}
        except Park as p:
            return his(p.why)
    answer = got["answer"]
    return {"source": got["source"], "value": [shown(v) for v in answer] if isinstance(answer, list) else shown(answer)}


def page_row(field: dict, key: str, got: dict, application: dict) -> dict:
    """The record of one page field, a trace row as the server fill's (§2.7): its handle as `name`, no `dom`, so the
    extension's own plan is never built from it (REFILL); a draft keeps `review`, the user's field its `why`. A box that suggests
    records what is typed in it."""
    option = got.get("options")
    option = (option if field["kind"] == "multi" else option[0]) if option else None
    answer = resume_name(application) if got["source"] == "résumé" else option if option is not None \
        else got["suggest"]["type"] if got.get("suggest") else got.get("value")
    return {"name": key, "dom": None, "label": field["label"], "type": field["kind"], "required": field["required"],
            "answer": answer, "source": got["source"], "option": option,
            **({"review": True} if got.get("review") else {}), **({"why": got["why"]} if got.get("why") else {})}


NO_PAGE = "This posting has no tailored page yet: tailor it in the console first."   # Fill this form's match (#163)
MATCH_SENT = "This posting's application was already sent."
MATCH_IDS = 50                                         # links a match reads at most: the tab and its frames (#163)


def form_job(url: str) -> tuple[str, str] | None:
    """(ats, job id) an address names, for Fill this form's match (§2.7, #163): one of the Greenhouse or Ashby posting
    shapes (ats.recognize, `/application` and `gh_jid=` included), Greenhouse's embedded form
    (`/embed/job_app?for=<board>&token=<id>`), Ashby's (`/<board>/embed/<id>`), or a company page carrying either by its
    query (`gh_jid=`, `ashby_jid=`). A job id is the board's own, the same on every page that shows its form, so the board
    name isn't compared: a company page never names it. Lever and other sites: None (#98's second phase)."""
    try:
        parts = urlsplit((url or "").strip())
        host = (parts.hostname or "").lower()
    except ValueError:
        return None
    query = parse_qs(parts.query)
    segs = [s for s in parts.path.split("/") if s]
    if host in ("job-boards.greenhouse.io", "boards.greenhouse.io") and segs[:1] == ["embed"]:
        token = (query.get("token") or [""])[0]
        return ("greenhouse", token) if token.isascii() and token.isdigit() else None
    if host == "jobs.ashbyhq.com" and len(segs) == 3 and segs[1].lower() == "embed":
        return "ashby", segs[2].lower()
    found = ats.recognize(url or "")
    if found and found[0] in ("greenhouse", "ashby") and found[2]:
        return found[0], found[2].lower()
    for key, name in EMBEDS.items():
        job_id = (query.get(key) or [""])[0].strip()
        if job_id:
            return name, job_id.lower()
    return None


def tab_address(url: str) -> str:
    """An address as page_match compares a chosen link with a tab (issue 606): its scheme and host lowercased, the
    fragment dropped and a path's closing slash; "" for one that isn't an address."""
    try:
        parts = urlsplit((url or "").strip())
        host = (parts.hostname or "").lower()
        port = f":{parts.port}" if parts.port else ""
    except ValueError:
        return ""
    if not host:
        return ""
    return urlunsplit((parts.scheme.lower(), host + port, parts.path.rstrip("/"), parts.query, ""))


def page_match(conn, urls: list[str]) -> dict:
    """Which application a form the user opened belongs to (§2.7, Fill this form, #163): the tab's address and its frames',
    each read by form_job, matched to a posting's link or form link (form_link) by the same (ats, job id). A match is that
    posting's application, {application: {id, company, title}}, when it is unsent and has its PDF; a posting with no
    tailored page or one already sent is {line} (NO_PAGE, MATCH_SENT). No match, or matches on two postings, lists the user's
    unsent applications with a PDF, newest first, to pick from: {choices: [{id, company, title}]}. An unsent
    application whose chosen link (Use this link, `answers.form_link`) is the tab's address or a frame's, compared as
    tab_address reads them, matches its posting too, on any site (issue 606)."""
    wanted = {j for j in (form_job(u) for u in urls[:MATCH_IDS]) if j}
    found = {}
    for _, job_id in wanted:                          # a narrow scan: only postings whose links hold the id
        like = f"%{job_id}%"
        for p in conn.execute("SELECT id, url, apply_url FROM posting WHERE archived_at IS NULL AND "
                              "(lower(url) LIKE ? OR lower(coalesce(apply_url, '')) LIKE ?)", (like, like)):
            if {form_job(p["url"] or ""), form_job(p["apply_url"] or "")} & wanted:
                found[p["id"]] = p
    unsent = [a for a in db.applications(conn, listed=True) if a["submitted_at"] is None]
    tabs = {tab_address(u) for u in urls[:MATCH_IDS]} - {""}
    for a in unsent:                                  # the link the user chose, on any site (issue 606)
        if (link := chosen_link(a["answers"])) and tab_address(link) in tabs:
            found.setdefault(a["posting_id"], {"id": a["posting_id"]})
    brief = lambda a: {"id": a["id"], "company": a["company"], "title": a["title"]}   # noqa: E731
    if len(found) == 1:
        (posting_id,) = found
        mine = [a for a in db.applications(conn) if a["posting_id"] == posting_id]
        ready = [a for a in mine if a["submitted_at"] is None and a["resume_path"] and pdf_path(a).is_file()]
        if ready:
            return {"application": brief(ready[0])}
        return {"line": MATCH_SENT if mine and all(a["submitted_at"] is not None for a in mine) else NO_PAGE}
    return {"choices": [brief(a) for a in unsent if a["resume_path"] and pdf_path(a).is_file()]}


def page_answers(conn, application: dict, fields: list[dict], reads: list[dict | None] | None = None,
                 posting: dict | None = None) -> tuple[list[dict], list[dict]]:
    """Every field the page sent, answered (page_answer), and the record of each as the server fill's trace: (the reply's
    entries, each with its `key`, and the rows). A text or written field whose label is a question the user edited the draft
    of takes the user's edit, as the user's own answer, before anything else of the user's (issue 452). The résumé's row records the name it
    goes out under, upload_name's, as the reply's `resume` gives it (issue 529). `reads` is Jev's read of each field, in
    the fields' order, None when nothing was read, and `posting` the application's: page_answer uses both only under
    policy.jev_fields decide (issue 1802), read once here for the whole form."""
    from jobagent import fields as field_read
    mode = field_read.mode()
    application = {**application, "upload_name": upload_name(conn, application)}
    prof = profile()
    mine, picks, drafts = page_sources(conn, application)
    his = edits_by_label(application)
    entries, rows, earlier = [], [], []
    for raw, read in zip(fields, reads or [None] * len(fields), strict=True):
        field = in_form(page_field(raw), earlier, posting)   # the form's answers before it (issue 2524)
        label = gh.normal(field["label"])
        typed = field["kind"] in (*WROTE, "suggest")
        own = {**mine, label: his[label]} if typed and label in his else mine   # the user's edit first (issue 452)
        got = page_answer(field, prof, conn, own, picks, drafts, read, posting, mode=mode)
        entries.append({"key": raw["key"], **got})
        earlier.append((field, got.get("options") or got.get("value")))
        rows.append(page_row(field, raw["key"], got, application))
    return entries, rows


def running_line(application_id: int, screen: bool) -> str:
    """A running submit's sentence (§2.7, §6): the user's window on the user's Mac; on the server the form filling, then open in the
    live view once its first frame is written."""
    if screen:
        return WAIT_LINE
    return NO_DISPLAY if live_session(application_id) is not None else FILLING_LINE


LIVE_STATES = ("queued", "filling", "live", "ended")


def live_view(conn, application_id: int) -> dict:
    """GET /api/applications/:id/live (§5): the application's latest submit as the live view sees it. `state` queued
    (queued or held), filling (running, no frame yet), live (running, a frame written) or ended; `frame`, the latest
    frame's counter; `ends_at`, when the wait ends; `reason` once ended: confirmed, closed, timed_out, a park's reason, or
    failed, or `cancelled` (Done while queued); `viewport`, the page's size in CSS pixels, which a tap is scaled to; `ask`,
    whether "Did it go through?" is open for it, true only once the user could have seen the form."""
    found = conn.execute("""SELECT id FROM job WHERE kind = 'fill_application'
                            AND json_extract(payload, '$.application_id') = ? AND json_type(payload, '$.submit') = 'true'
                            ORDER BY id DESC LIMIT 1""", (application_id,)).fetchone()
    if found is None:
        return {"state": "ended", "frame": None, "ends_at": None, "reason": None, "viewport": None, "ask": False}
    job = db.get(conn, "job", found["id"])
    payload, result = job["payload"] or {}, job["result"] or {}
    viewport = payload.get("viewport") or LIVE_VIEWPORT
    out = {"frame": None, "ends_at": None, "reason": None, "viewport": viewport, "ask": False}
    if job["state"] in ("queued", "held"):
        return {**out, "state": "queued"}
    if job["state"] == "running":
        frame = live_session(application_id)
        if frame is None:
            return {**out, "state": "filling"}
        return {**out, "state": "live", "frame": frame.get("counter"), "ends_at": result.get("ends_at")}
    reason = ("confirmed" if result.get("submitted") else result.get("reason")) if job["state"] == "done" \
        else result.get("reason") or job["state"] if job["state"] in ("needs_input", "dismissed") else job["state"]
    return {**out, "state": "ended", "reason": reason, "ask": went_ask(conn, application_id)}


def went_ask(conn, application_id: int) -> bool:
    """Whether "Did it go through?" is open for the application: its submit ended unconfirmed after the user could see it."""
    row = db.get(conn, "application", application_id)
    unconfirmed = (row["answers"] or {}).get("unconfirmed") or {}
    return row["submitted_at"] is None and bool(unconfirmed) and not unconfirmed.get("answered")


def live_input(conn, application_id: int, event: dict) -> None:
    """POST /api/applications/:id/live/input and …/live/end (§5): append one event to the session's input.jsonl, where
    the job's next pass applies it. LiveRefused(409) unless the live view is open (for the end, filling or live) and
    the user hasn't ended it; ValueError for an event live_refusal refuses. Nothing is logged: the user's text lives only in that
    file, which the job deletes as the session ends."""
    import json
    view = live_view(conn, application_id)
    if view["state"] not in (("filling", "live") if event.get("type") == "end" else ("live",)):
        raise LiveRefused(f"The live view isn't open: it is {view['state']}.")
    if why := live_refusal(event, view["viewport"]):
        raise ValueError(why)
    path = LIVE / str(application_id) / "input.jsonl"
    try:
        if any(e.get("type") == "end" for e in Live(application_id, view["viewport"]).events_from_start()):
            raise LiveRefused("The live view was ended.")
        fd = os.open(path, os.O_WRONLY | os.O_APPEND)   # never created here: a session that ended has no file
    except FileNotFoundError:
        raise LiveRefused("The live view isn't open: it is ended.") from None
    try:
        os.write(fd, (json.dumps(event, ensure_ascii=False) + "\n").encode("utf-8"))
    finally:
        os.close(fd)


def live_end(conn, application_id: int) -> None:
    """POST /api/applications/:id/live/end (§5): Done ends the session in every state. Queued, it cancels the submit as
    Cancel does, so the worker never fills a form nobody is watching; filling or live, it appends the end event, which the
    next pass reads and returns `closed`. LiveRefused once it has ended."""
    from jobagent import jobs
    if live_view(conn, application_id)["state"] == "queued":
        try:
            jobs.cancel(conn, submit_job(conn, application_id)["id"])
            return
        except (ValueError, TypeError):              # the worker took it meanwhile: it is filling now
            pass
    live_input(conn, application_id, {"type": "end"})


class LiveRefused(Exception):
    """Live input taken only while the live view is open (§5): the API answers 409."""


FETCH = lambda slug, job_id: gh.fetch(slug, job_id)  # noqa: E731  the Job Board API; tests answer it from fixtures


# ------------------------------------------------------------- the form reader: two ways in, one field list (§2.7)

FORM_GROUPS = ("flagged", "written", "cover_letter", "yours", "yours_at_submit", "usual")   # how the form section lists them
GONE = "The form is gone: the posting is closed."
# Why a form wasn't read, each with the paste box under it (§2.7, The form reader).
NO_LINK = "This posting has no link to its form: paste its questions."
SIGN_IN = "This site asks you to sign in before its form, which is never done for you: paste its questions."
CHALLENGE = "This site showed a challenge page, which is never solved for you: paste its questions."
NO_FORM = "No application form was found on its page: paste its questions."
STEPS = "This form shows its questions only after earlier steps: paste its questions."
ANSWER_WORDS = 150                                    # a written answer with no stated limit
COVER_WORDS = (250, 350)                              # a cover letter with no stated limit: under or over fails (Nov 12, fix round 1)
WORDS_PER_SENTENCE = 25                               # a sentence limit's words: this times its count (#142)
# The topics writer's lengths when the form states none (issue 711; Fable's design of Nov 27, step 6, and of Nov 28,
# section 10.5): words at most, by what the question asks, the first kind deciding; "both" is a question
# asking company_interest and working_there; None a question that asks nothing in particular. A stated limit is held as
# stated, a ceiling and never a target. The cover letter's is a range, a starting point's three sentences too.
TOPIC_WORDS = {"company_interest": 120, "working_there": 120, "both": 140, "why_role": 120, "fit": 120,
               "proud_work": 160, "hard_problem": 160, "experience_summary": 140, "asks_ai": 140, "starting_point": 60,
               None: 120}
TOPIC_COVER_WORDS = (180, 260)
TOPIC_COVER_WORDS_PLANNED = (200, 300)                # the letter under policy.letter_plan on (Fable 4.10, Constants; issue 744)
STARTING_SENTENCES = 3


def topic_cover_words(pol: dict | None = None) -> tuple[int, int]:
    """The topics writer's cover letter with no stated limit, in words: 200 to 300 while policy.letter_plan is on, the
    writer following the plan, else 180 to 260 (Fable 4.10; issue 744)."""
    from jobagent import questions
    return TOPIC_COVER_WORDS_PLANNED if questions.letter_plan_mode(pol) == "on" else TOPIC_COVER_WORDS
LIMIT_UNITS = {"char": "characters", "character": "characters", "word": "words"}
_N = r"(?P<n>\d{1,3}(?:,\d{3})*|\d+)"
_UNIT = r"(?P<u>characters?|chars?|words?)"
RANGE = re.compile(rf"\b(?P<low>\d{{1,3}}(?:,\d{{3}})*|\d+)\s*(?:-|–|—|to)\s*{_N}\s*{_UNIT}", re.I)   # "200 to 400 words": a target
_ANSWER = r"(?:responses?|answers?|replies|reply|submissions?|essays?)"
LIMITS = (re.compile(rf"\b{_N}\s*{_UNIT}\s*(?:max(?:imum)?\b|or (?:less|fewer)\b|limit\b|at most\b)", re.I),
          re.compile(rf"\b(?:max(?:imum)?\.?(?:\s+length)?\s*:?(?:\s*of)?|limit(?:ed)?\s*(?::|of|to)?|"
                     rf"(?:please\s+)?limit\s+(?:your|the|each)\s+{_ANSWER}\s+to|"
                     rf"keep\s+(?:it|this|them|(?:your|the|each)\s+{_ANSWER})\s+(?:to|under|within|below|at)|"
                     rf"up to|no more than|not (?:to )?exceed(?:ing)?|at most|under|fewer than|less than|within)\s*{_N}\s*{_UNIT}", re.I),
          re.compile(rf"\b{_N}[\s-]*(?P<u>character|word)[\s-]*(?:limit|max(?:imum)?)\b", re.I),
          re.compile(rf"\b(?P<u>character|word)s?\s*(?:limit|count|max(?:imum)?)\s*:?\s*(?:of\s*|is\s*)?{_N}\b(?!\s*%)", re.I))
# A sentence limit (#142, fix rounds 1 and 2): a count joined to "sentence" or "sentences" after "in", a bound or a verb
# of answering, or standing alone as a clause; never one describing part of the answer (PART_BEFORE, PART_AFTER). A
# range, its dash spaced or not, is the target, its upper end the limit.
_COUNT = r"(?:\d{1,2}|one|two|three|four|five|six|seven|eight|nine|ten)"
_ADJ = r"(?:(?:short|brief|concise|full|complete|clear|single)\s+)?"
_SPAN = rf"(?:(?P<low>{_COUNT})\s*(?:-|–|—|to|or)\s*)?(?P<high>{_COUNT})\s+{_ADJ}(?:sentence\b(?!\s+or\s+two\b)|sentences\b)"
# "1-2 sentences", "3 - 4 sentences"; "or two" stops the singular only, never "3 sentences or two paragraphs" (fix round 6)
_BOUND = r"(?:up\s+to|at\s+most|no\s+more\s+than|within|maximum\s+of|max(?:imum)?\.?)"
_ANSWERING = r"(?:share|write|give|use|provide)"   # "answer in", "respond in", "describe in", "explain in", "tell us in": "in"
_ALONE_BEFORE = r"(?:^|(?<=[(\[])|(?<=[.;:,!?])\s+|\s[-–—]\s)\s*"                            # the label's or a clause's start
_ALONE_AFTER = r"(?=\s*(?:$|[)\]]|[.;:,!?](?:\s|$)))"                                       # and its end
COUNT_WORDS = {w: i for i, w in enumerate(("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten"), 1)}
SENTENCE_LIMITS = (
    (re.compile(rf"\bin\s+(?P<at>an?)\s+{_ADJ}sentence\b(?!\s+or\s+two\b)", re.I), (None, 1)),   # "in a sentence": judged
    # at "a"; never "in a sentence or two", which "a sentence or two" reads (fix round 5)
    (re.compile(rf"\b(?:{_ANSWERING}(?:\s+(?:with\s+)?(?:us|me))?|in|{_BOUND})\s+(?:{_BOUND}\s+)?{_SPAN}", re.I), None),
    # "share 3-4 sentences", "give us 2 sentences", "share with us 3-4 sentences" (fix round 3), "in up to 3 sentences"
    (re.compile(rf"\b{_SPAN}\s+or\s+(?:fewer|less)\b", re.I), None),                         # "3 sentences or fewer"
    (re.compile(rf"\b(?:a|one|1)\s+{_ADJ}sentence\s+or\s+two\b", re.I), (1, 2)),   # "one sentence or two" too (fix round 5)
    (re.compile(rf"\ba\s+couple(?:\s+of)?\s+{_ADJ}sentences\b", re.I), (None, 2)),
    (re.compile(rf"\ba\s+few\s+{_ADJ}sentences\b", re.I), (None, 3)),
    (re.compile(rf"{_ALONE_BEFORE}{_SPAN}{_ALONE_AFTER}", re.I), None))                      # "Why us? (2 sentences)"
# A count describing part of the answer is no limit (fix rounds 2 and 3): "start with", "begin with" or "end with" right
# before the count, or "first" or "last" directly modifying it ("the first two sentences"), never "first" or "last" as a
# list marker ("First, tell us…") or a word elsewhere in the clause ("your last project"); or a count followed within a
# few words by "per", "each", "every" or "for each". "On" and "about" alone never stop it.
PART_BEFORE = re.compile(r"\b(?:(?:start(?:ing)?|begin(?:ning)?|end(?:ing)?)\s+with|first|last)\s+$", re.I)
PART_AFTER = re.compile(r"^(?:\s+\S+){0,3}?\s+(?:per|each|every)\b", re.I)
RANGE_BEFORE = re.compile(rf"\b{_COUNT}\s*[-–—]\s*$", re.I)    # the 4 of "3 - 4 sentences" is never a clause's own count


def count_of(word: str) -> int:
    return COUNT_WORDS.get(word.lower()) or int(word)


def sentence_limit(text: str) -> dict | None:
    """A sentence limit stated in one text, {max} or {min, max} for a range, else None (#142): only from a phrase that
    limits the length, as SENTENCE_LIMITS lists them, never a count describing part of the answer (fix rounds 2 and 3:
    PART_BEFORE, PART_AFTER)."""
    text = text or ""
    for pattern, fixed in SENTENCE_LIMITS:
        for m in pattern.finditer(text):
            count = next((m.start(g) for g in ("low", "high", "at") if m.groupdict().get(g)), m.start())   # where the count is
            if PART_BEFORE.search(text[:count]) or PART_AFTER.search(text[m.end():]):
                continue                              # a count describing part of the answer (fix round 2)
            if "high" in m.re.groupindex and not m["low"] and RANGE_BEFORE.search(text[:m.start("high")]):
                continue                              # the 4 of "3 - 4 sentences", never a count of its own
            low, high = fixed or (m.groupdict().get("low"), m["high"])
            low, high = (count_of(low) if isinstance(low, str) else low), (count_of(high) if isinstance(high, str) else high)
            if not 1 <= high <= 10 or (low is not None and not 1 <= low < high):
                continue
            return {"min": low, "max": high} if low else {"max": high}
    return None


def a_count(text: str, m: re.Match, group: str) -> int | None:
    """A matched number as a limit (fix round 1): never one a "/" or "%" follows ("Character count: 0 / 500", "0/300"), a
    live counter or a share, and never under 1."""
    if re.match(r"\s*[/%]", text[m.end(group):]):
        return None
    n = int(m[group].replace(",", ""))
    return n if n >= 1 else None


def word_limit(text: str) -> dict | None:
    """A word or character limit stated in one text, {max, unit} or a range's {min, max, unit}, else None."""
    text = text or ""
    for m in RANGE.finditer(text):
        low, high = a_count(text, m, "low"), a_count(text, m, "n")
        if low is not None and high is not None and low < high:
            return {"min": low, "max": high, "unit": LIMIT_UNITS.get(m["u"].lower().rstrip("s"), "characters")}
    for pattern in LIMITS:
        for m in pattern.finditer(text):
            if (n := a_count(text, m, "n")) is not None:
                return {"max": n, "unit": LIMIT_UNITS.get(m["u"].lower().rstrip("s"), "characters")}
    return None


def stated_limit(*texts: str) -> dict | None:
    """Every limit the question states in its label or description, at once (#142): a word or character limit, {max, unit}
    ("500 characters max", "in 150 words or less", "Character limit: 500", "Please limit your response to 200 words"),
    a range ("200 to 400 words", "great answers are often 200-400 words") being the target, {min, max, unit}, its upper
    end the limit; and a sentence limit, `sentences` {max} or {min, max} ("in one sentence",
    "(1-2 sentences)", "3 sentences or fewer", "up to 3 sentences", "a sentence or two", "a couple of sentences", "a few
    sentences", "share 3-4 sentences", "give us 2 sentences"). None when none is stated. Precision first: only a number
    pair or a bound joined to "words" or "characters", never a live counter ("Word count: 0/300"), and a count joined to
    "sentence" or "sentences" only in a phrase that limits the length, never one describing part of the answer, as
    sentence_limit reads it (#142, fix rounds 1 to 3)."""
    words = next((got for text in texts if (got := word_limit(text))), None)
    sentences = next((got for text in texts if (got := sentence_limit(text))), None)
    if not words and not sentences:
        return None
    return {**(words or {}), **({"sentences": sentences} if sentences else {})}


def is_cover_letter(field: dict) -> bool:
    """A file or text field named as a cover letter, or whose label or description asks for one ("Additional
    Information: add a cover letter or anything else")."""
    if field["name"] in ("cover_letter", "cover_letter_text"):
        return True
    for text in (field["label"] or "", field.get("description") or ""):   # each on its own: a label's negation never reaches it
        for m in COVER_LETTER.finditer(text):
            clause = CLAUSE.split(text[:m.start()])[-1]   # back only to the clause's start (fix round 3)
            if not NEGATED.search(" ".join(clause.split()[-NEGATION_WORDS:])):
                return True
    return False


def form_group(field: dict) -> str:
    """Where the form section lists a field, by the filler's own rules in the filler's order (resolve), so the reader and
    the filler always agree, with FACTS added: usual (the résumé, a field the fixed table answers, a sponsorship or
    authorization question the legal rule answers), flagged (a LEGAL_PARK question: a flag, never a rejection), yours at
    submit (a consent), cover_letter, yours (a fact only the user gives, a question aimed at AI tools, or anything else) and
    written (a textarea, or a label asking why), §2.7. `us` says whether the posting is in the US; a field read with no
    posting known leaves it out, and is then taken as in the US."""
    if field["name"] == "resume" or (field["group"] == "form" and field["kind"] == "file" and RESUME.search(field["label"])
                                     and not is_cover_letter(field)):
        return "usual"
    if is_consent(field):
        return "yours_at_submit"
    if is_legal(field):
        if LEGAL_PARK.search(field["label"] + " " + " ".join(field["options"])):
            return "flagged"
        if elsewhere({**field, "us": field.get("us", True)}):   # the legal rule leaves it the user's (issue 2524)
            return "yours"
        return "usual" if len([k for k, pat in LEGAL_KEYS.items() if pat.search(field["label"])]) == 1 else "yours"
    if is_cover_letter(field):
        return "cover_letter"
    if field["kind"] == "file":
        return "yours"
    if table_key(field):
        return "usual"
    if FACTS.search(field["label"]) or ai_aimed(field):
        return "yours"                                # a fact only the user gives, or a question aimed at AI tools (#72)
    if field["kind"] == "textarea" or WHY.search(field["label"]):
        return "written"
    return "yours"


def form_field(field: dict, description: str = "") -> dict:
    """One field as application.form stores it: name, label, kind, required, options, its description, its stated limit
    (None when none is stated) and its group (§1)."""
    return {"name": field["name"], "label": field["label"], "kind": field["kind"], "required": field["required"],
            "options": field["options"], "description": description, "limit": stated_limit(field["label"], description),
            "group": form_group({**field, "description": description})}


def decided_group(field: dict, read: dict | None, posting: dict, greenhouse: bool) -> str:
    """Where the form section lists a stored field under policy.jev_fields decide, as the fill answers it (issue 1803):
    form_decide's exact steps first, a consent or a choice of one option yours at submit and Greenhouse's own field ids
    usual, then form_decide.group_of Jev's read. A cover letter stays a cover letter when the form takes it as a file,
    so it can still be drafted when the user asks, and a legal line the legal rule leaves to the user, by the posting's location or
    the country it asks about, is the user's."""
    from jobagent import form_decide                 # it imports this module: on use
    if field["kind"] == "consent" or (field["kind"] in ("choice", "multi") and len(field["options"]) == 1):
        return "yours_at_submit"
    if greenhouse and (field["name"] == "resume" or gh.ALIASES.get(field["name"], field["name"]) in STANDARD):
        return "usual"
    if read and read["option"] == "cover_letter" and read["acts"] in ("attach", "draft"):
        return "cover_letter"
    if read and read["option"] in form_decide.LEGAL and read["acts"] == "fill" and form_decide.legal(field, read, posting):
        return "yours"
    return form_decide.group_of(read)


def decided_groups(form: dict, posting: dict) -> dict:
    """The form with each field's group from the read it keeps (decided_group), and its counts."""
    rows = [{**f, "group": decided_group(f, f.get("jev"), posting, form.get("source") == "greenhouse")} for f in form["fields"]]
    return {**form, "fields": rows, "counts": form_counts(rows)}


def unread_fields(form: dict) -> set[str]:
    """The names of the fields only Jev could have listed that no read of Jev's covers, now or before: what a draft the user
    asked for can't be written from when Jev can't be reached (issue 1803, fix round 1)."""
    return {f["name"] for f in form["fields"] if f["group"] == "yours" and not f.get("jev") and f["kind"] != "hidden"}


def with_earlier_reads(form: dict, before: dict) -> dict:
    """The form with the reads stored before for the fields that haven't changed (name, label, kind and options), when
    Jev couldn't be reached under decide: a failed read never wipes a good one (issue 1803)."""
    same = lambda f: (f["name"], f["label"], f["kind"], tuple(f["options"]))   # noqa: E731
    had = {same(f): f["jev"] for f in before.get("fields") or [] if f.get("jev")}
    rows = [{**f, "jev": had[same(f)]} if same(f) in had else f for f in form["fields"]]
    if not any(f.get("jev") for f in rows):
        return form
    return {**form, "fields": rows, **({"jev_fields": before["jev_fields"]} if before.get("jev_fields") else {})}


def form_counts(fields: list[dict]) -> dict:
    return {g: sum(1 for f in fields if f["group"] == g) for g in FORM_GROUPS}


READ_SOURCES = ("greenhouse", "ashby", "page")       # a form read from a site, by its data or its page
API_SOURCES = ("greenhouse", "ashby")                 # read from the site's data: no paste replaces it (fix round 1)


def read_form(posting: dict, stored: dict | None = None) -> dict:
    """The posting's form as form_as_read gives it, each work authorization or sponsorship question listed with the
    posting's location known: one about the job's country is the user's unless the posting is in the US (issue 2524)."""
    form = form_as_read(posting, stored)
    if form.get("kept"):                              # the stored form, whose groups stand until a site's next read
        return form
    us = in_us(posting)
    return {**form, "fields": [{**f, "group": form_group({**f, "us": us})} if f["group"] in ("usual", "yours") and is_legal(f)
                               else f for f in form["fields"]]}


def form_as_read(posting: dict, stored: dict | None = None) -> dict:
    """The posting's form as application.form stores it, with no model (§2.7, The form reader). A site that offers its
    form as data is read from it, with no browser: Greenhouse's Job Board API, and the call Ashby's own page makes. Every
    other site, Lever included (its postings data holds no questions), and either of those two whose data call fails or
    holds no form, is read from its application page in headless Chromium (read_page). Both ways give one field list,
    sorted by the same rules. A closed posting (Greenhouse's 404, Ashby's empty reply) is `not_read`, `gone`, never
    retried; a form neither way can read is `not_read` with why, and the paste box stays. When Greenhouse's API or Ashby's call
    fails and `stored`, the form stored before, was read from it, that read comes back marked `kept` (`api_failed`), never
    the browser's; so does a stored API read when a company page carrying a board's form names no board this time
    (`page_fetch_failed`; fix rounds 1 to 3)."""
    url = form_link(posting).strip()                  # its found or pasted Greenhouse form when it has one (#70)
    if not re.match(r"https?://", url, re.I):
        return not_read(NO_LINK)
    where = form_source(url)
    if where is None and (stored or {}).get("source") in API_SOURCES and set(parse_qs(urlsplit(url).query)) & set(EMBEDS):
        return {**stored, "kept": "page_fetch_failed"}   # a company page naming no board now keeps its API read (fix round 3)
    page_url = url
    if where is not None:
        name, slug, job_id, direct = where
        if name == "ycombinator":                     # applied through a YC sign-in, by hand: never read (issue 180)
            return not_read(SIGN_IN)
        if name == "greenhouse":
            try:
                job = FETCH(slug, job_id)
            except Exception as e:
                if direct and getattr(getattr(e, "response", None), "status_code", None) == 404:
                    return {**not_read(GONE), "gone": True}
                if (stored or {}).get("source") == "greenhouse":   # a good read stays over the browser's guess (fix round 1)
                    return {**stored, "kept": "api_failed"}
                job = None                            # the data call failed: the browser reads the page instead
            if isinstance(job, dict) and isinstance(job.get("questions"), list):
                told = gh.descriptions(job)
                quiet = {d.get("type", "consent") for d in job.get("data_compliance") or [] if not gh.asks_consent(d)}
                fields = [form_field(f, told.get(f["name"], "")) for f in gh.fields(job)
                          if f["name"] not in gh.ABSENT_ON_LOAD and f["kind"] != "hidden"
                          and not (f["group"] == "data_compliance" and f["name"] in quiet)]   # nothing to tick (#72)
                return {"source": "greenhouse", "fields": fields}
            page_url = gh.JOB_PAGE.format(slug=slug, job_id=job_id)
        elif name == "ashby":
            try:
                found = ASHBY_FETCH(slug, job_id)
            except Exception:
                if (stored or {}).get("source") == "ashby":   # a good read stays over the browser's guess (fix round 2)
                    return {**stored, "kept": "api_failed"}
                found = False                         # the data call failed: the browser reads the page instead
            if found is None and direct:
                return {**not_read(GONE), "gone": True}
            raw = ashby.form_fields(found) if found else None
            if raw is not None:
                return {"source": "ashby", "fields": [page_form_field(f) for f in raw]}
            page_url = ashby.application_url(slug, job_id)
        elif name == "lever":
            page_url = lever.apply_url(slug, job_id)
    return READ_PAGE(page_url)


def not_read(why: str) -> dict:
    return {"source": "not_read", "why": why, "fields": []}


# YC's standard question (issue 714; Fable's design of Nov 28, section 10.2): every
# YC posting's form asks it, and the form is never read, so the form job adds it, under policy.answer_writer topics only.
YC_QUESTION = "Why are you interested in {company}?"   # the user's wording, the company's name filled in
YC_KEY, YC_STANDARD = "yc_interest", "ycombinator"   # the field's name, and its `standard`: not read from a form
YC_WORDS = 50                                         # policy.yc_interest_words absent (jev-additions 7: shorter than 80)


def yc_interest_words(pol: dict | None = None) -> int:
    """policy.yc_interest_words: the YC answer's word limit, an int, 1 or more; absent 50. Any other value is refused,
    in the start check's words, before anything is paid (§7)."""
    pol = llm.policy() if pol is None else pol
    if errors := yc_interest_words_errors(pol):
        raise ValueError(errors[0])
    return pol.get("yc_interest_words", YC_WORDS)


def yc_interest_words_errors(pol: dict) -> list[str]:
    """policy.yc_interest_words's error in the start check's words, [] when absent or an int of 1 or more."""
    value = pol.get("yc_interest_words")
    if value is None or (type(value) is int and value >= 1):
        return []
    return [f"yc_interest_words ({value!r}, not a word or more)"]


def is_yc(posting: dict) -> bool:
    """Whether the posting's form is a YC job's, applied through YC's sign-in and never read (read_form, issue 180)."""
    found = ats.recognize(form_link(posting).strip())
    return bool(found and found[0] == YC_STANDARD and found[2])


def standard_fields(posting: dict, company: str, pol: dict | None = None) -> list[dict]:
    """The questions a posting's form asks that no read finds (§2.6, YC's standard question): for a YC posting, one
    optional written question, YC_QUESTION with the company's name, held to policy.yc_interest_words words, its class
    fixed to company_interest so the classifier is never asked; [] for every other posting."""
    if not is_yc(posting):
        return []
    label = YC_QUESTION.format(company=(company or "").strip() or "the company")
    return [{"name": YC_KEY, "label": label, "kind": "textarea", "required": False, "options": [], "description": "",
             "group": "written", "standard": YC_STANDARD,
             "limit": {"max": yc_interest_words(pol), "unit": "words"}}]


EMBEDS = {"ashby_jid": "ashby", "gh_jid": "greenhouse"}   # a company page carrying an ATS's form, by its query


def form_source(url: str) -> tuple[str, str, str, bool] | None:
    """(ats, slug, job id, direct) for a posting whose form an ATS offers: one of the three posting shapes (direct), or a
    company page that embeds Ashby's or Greenhouse's form (`ashby_jid=`, `gh_jid=`), its slug read from the page itself
    over plain HTTP (ats.fingerprints); None for anything else, which the browser reads (§2.7)."""
    found = ats.recognize(url)
    if found and found[2]:
        return found[0], found[1], found[2], True
    if found:                                         # a board, not a posting: no form to read
        return None
    query = parse_qs(urlsplit(url).query)
    for key, name in EMBEDS.items():
        job_id = (query.get(key) or [""])[0].strip()
        if job_id:
            slug = next((s for a, s in ats.fingerprints(PAGE_FETCH(url) or "") if a == name), None)
            return (name, slug, job_id, False) if slug else None
    return None


def page_text(url: str) -> str | None:
    """A company page's HTML over plain HTTP (ats.get's limits), or None when it doesn't answer 200."""
    try:
        with ats.client() as c:
            response, body = ats.get(c, url, limit=ats.PAGE_LIMIT)
    except Exception:
        return None
    return body.decode("utf-8", "replace") if response.status_code == 200 else None


ASHBY_FETCH = lambda slug, job_id: ashby.form_fetch(slug, job_id)   # noqa: E731  Ashby's data call; tests answer it
PAGE_FETCH = page_text                                # a company page's HTML; tests answer it


def page_form_field(raw: dict) -> dict:
    """A field read off Greenhouse, from Ashby's data or from the page, as application.form stores it: group `form`, so
    the fixed table reads its label (label_key); a `maxlength` is its limit in characters when the label and its
    description state none, and held beside a limit they state as `maxlength`, each checked (§2.7, #142)."""
    field = form_field({"name": raw["name"], "dom": raw["name"], "label": raw["label"], "kind": raw["kind"],
                        "required": raw["required"], "options": raw["options"], "group": "form"}, raw.get("description") or "")
    if raw.get("maxlength"):
        if field["limit"] is None:
            field["limit"] = {"max": int(raw["maxlength"]), "unit": "characters"}
        else:                                         # a stated limit and the form's own: both hold (#142)
            field["limit"] = {**field["limit"], "maxlength": int(raw["maxlength"])}
    return field


def pasted_form(questions: list[str], cover_letter: bool) -> dict:
    """Questions the user pasted, one per line, as the form's fields (source `pasted`), each a written field sorted by the same
    rules, so a pasted salary question is still the user's and a pasted consent still yours at submit; the tick adds an optional
    cover letter (§2.7)."""
    fields = []
    for i, line in enumerate(q for q in (" ".join(x.split()) for x in questions) if q):
        fields.append(form_field({"name": f"pasted_{i + 1}", "label": line, "kind": "textarea", "required": False,
                                  "options": [], "group": "pasted", "dom": f"pasted_{i + 1}"}))
    if cover_letter:
        fields.append(form_field({"name": "cover_letter", "label": "Cover Letter", "kind": "file", "required": False,
                                  "options": [], "group": "pasted", "dom": "cover_letter"}))
    return {"source": "pasted", "fields": fields}


ADDED = "his"                                         # a field's `source` when the user added it to the form (issue 741)


def same_label(label: str) -> str:
    """A question's label with spaces and case aside: how an added question meets one already on the form (issue 741)."""
    return " ".join(str(label or "").split()).casefold()


def is_added(field: dict) -> bool:
    """Whether the form's field is a question the user added (source `his`, issue 741)."""
    return field.get("source") == ADDED


def added_fields(questions: list[str], fields: list[dict]) -> tuple[list[dict], list[str]]:
    """The user's questions, one a line, as fields to append to the form's `fields` (§2.6, The form questions: the user's own questions;
    issue 741): each a textarea sorted by the same rules as a pasted one, source `his`, named `his_<n>` past every name the
    form holds; a question already on the form, or twice in the user's lines, by its label with spaces and case aside, is not
    added. (the new fields, the labels not added)."""
    seen = {same_label(f.get("label")) for f in fields}
    taken = {f["name"] for f in fields}
    n = max([int(m[1]) for f in fields if (m := re.fullmatch(r"his_(\d+)", f["name"]))] or [0])
    out, skipped = [], []
    for line in (" ".join(x.split()) for x in questions):
        if not line:
            continue
        if same_label(line) in seen:
            skipped.append(line)
            continue
        seen.add(same_label(line))
        n += 1
        while f"his_{n}" in taken:
            n += 1
        field = form_field({"name": f"his_{n}", "label": line, "kind": "textarea", "required": False, "options": [],
                            "group": "pasted", "dom": f"his_{n}"})
        out.append({**field, "source": ADDED})
    return out, skipped


def with_added(form: dict, added: list[dict]) -> dict:
    """The form with the user's added questions after its own, none twice, the counts following (issue 741): what a re-read keeps.
    An added question whose label, by same_label, is now one of the form's own questions, or an earlier added one's, is
    left out, so no question is on the form twice or drafted twice (issue 1187, from #773's review)."""
    if not added:
        return form
    own = [f for f in form.get("fields") or [] if not is_added(f)]
    seen = {same_label(f.get("label")) for f in own}
    kept = []
    for f in added:
        if (label := same_label(f.get("label"))) not in seen:
            seen.add(label)
            kept.append(f)
    fields_ = [*own, *kept]
    return {**form, "fields": fields_, "counts": form_counts(fields_)}


def added_for(application: dict, fields: list[dict]) -> tuple[dict, dict]:
    """The user's added questions' drafts and edits, keyed by the name of the read field whose label is the question's, gh.normal
    aside, for each field with no draft or edit of its own: so the server's fill fills an added question as any written
    one (§2.7, issue 741). (drafts, edits)."""
    added = {f["name"]: gh.normal(f["label"]) for f in (application.get("form") or {}).get("fields") or [] if is_added(f)}
    if not added:
        return {}, {}
    drafts = (application.get("form_drafts") or {}).get("fields") or {}
    mine = edits(application.get("answers"))
    by_text = {}
    for f in fields:
        by_text.setdefault(gh.normal(f.get("label") or ""), []).append(f["name"])
    out_drafts, out_edits = {}, {}
    for key, label in added.items():
        names = by_text.get(label) or []
        if len(names) != 1:                           # a label two fields share is never guessed between
            continue
        if key in drafts and names[0] not in drafts:
            out_drafts[names[0]] = drafts[key]
        if key in mine and names[0] not in mine:
            out_edits[names[0]] = mine[key]
    return out_drafts, out_edits


# ------------------------------------------------------------- the browser reader: any site's page, read only (§2.7)

FORM_WAIT_S = 10                                      # how long a page may take to show its form, then once more after Apply
APPLY = re.compile(r"^(apply|apply now|apply here|apply (for|to) this (job|role|position)|application|start (your )?application)$",
                   re.I)                              # the one control it may click: an Apply button or an Application tab
SIGN_IN_HOSTS = re.compile(r"(^|\.)(myworkdayjobs\.com|myworkdaysite\.com|icims\.com|taleo\.net|successfactors\.(com|eu)|"
                           r"oraclecloud\.com|brassring\.com)$", re.I)   # sites whose forms sit behind an account
CHALLENGE_TEXT = re.compile(r"verify (that )?you are (a )?human|checking (if the site connection is secure|your browser)|"
                            r"are you a robot|just a moment\.\.\.|attention required", re.I)
CHALLENGE_FRAMES = ("iframe[src*='recaptcha/api2/bframe'], iframe[src*='recaptcha/enterprise/bframe'], "
                    "iframe[src*='hcaptcha.com'], iframe[src*='challenges.cloudflare.com']")

# Finds the form in one frame and reads every field: its label, kind, required, options, description and maxlength. It
# reads only: it sets no value, clicks nothing and submits nothing. A combobox comes back as `combobox`, for read_page to
# open and close. `path` is a selector for the field's first control, so read_page can find a combobox again.
READ_JS = r"""() => {
  const CONTROL = 'input, textarea, select, [role=combobox], button[aria-pressed]';
  const clean = s => (s || '').replace(/\s+/g, ' ').trim();
  const shown = e => !!e && e.getClientRects().length > 0;
  const skip = e => (e.tagName === 'INPUT' && ['hidden', 'submit', 'button', 'reset', 'image'].includes((e.type || '').toLowerCase()))
    || (e.getAttribute('aria-hidden') === 'true' && e.tabIndex === -1 && e.type !== 'file');
  const controls = root => [...root.querySelectorAll(CONTROL)].filter(e => !skip(e));
  const pseudo = e => ['::before', '::after'].map(p => getComputedStyle(e, p).content).filter(c => c && c !== 'none' && c !== 'normal')
    .map(c => c.replace(/^["']|["']$/g, '')).join('');
  const strip = s => clean(clean(s).replace(/\(required\)/ig, '').replace(/[\s*✱]+$/, ''));
  const marked = e => /[*✱]\s*$/.test(clean(e.innerText) + pseudo(e)) || [...e.querySelectorAll('*')].some(c => /[*✱]/.test(pseudo(c)))
    || /\(required\)/i.test(e.innerText);
  const path = e => { const out = []; for (let n = e; n && n.nodeType === 1 && n !== document.documentElement; n = n.parentElement) {
      let i = 1; for (let s = n.previousElementSibling; s; s = s.previousElementSibling) i++; out.unshift(`${n.tagName.toLowerCase()}:nth-child(${i})`); }
    return 'html > ' + out.join(' > '); };

  // The form: the page's own <form>, or a container named as the application form, holding the most fields; it must
  // hold a file input or at least three fields. Failing that, the whole page when it holds both. Whether it is the
  // application form, not a search or filter form, page_form decides (is_application).
  const named = '[id*="application-form" i], [id*="application_form" i], [class*="application-form" i], [class*="application_form" i]';
  // One holding a file input or a textarea comes first, so a search form never outranks the application form.
  let best = null, most = 0;
  for (const c of document.querySelectorAll(`form, [role=form], ${named}`)) {
    const n = controls(c).length, file = c.querySelector('input[type=file]'), rank = n + (c.querySelector('input[type=file], textarea') ? 1e6 : 0);
    if (shown(c) && (file || n >= 3) && rank > most) { best = c; most = rank; }
  }
  if (!best && document.body && document.body.querySelector('input[type=file]') && controls(document.body).length >= 3) best = document.body;
  if (!best) return null;
  const root = best;

  // Fields: radios by name; checkboxes by their fieldset or group, else by name; toggle buttons and the checkbox beside them
  // by their parent; every other control on its own.
  const BESIDE = 'label, legend, [class*="label" i], [class*="question" i], [class*="title" i], h1, h2, h3, h4, h5, h6';
  const precedes = (a, b) => a !== b && !a.contains(b) && !!(a.compareDocumentPosition(b) & Node.DOCUMENT_POSITION_FOLLOWING);
  const keyOf = new Map(), order = [];
  const put = (e, key) => { keyOf.set(e, key); if (!order.includes(key)) order.push(key); };
  // A lone checkbox with no name is the page's own switch (Lever's "Custom" pronoun), never a question: a form sends no value for it.
  const all = controls(root).filter(e => !(e.type === 'checkbox' && !e.name && !e.closest('fieldset, [role=group]')));
  for (const e of all) {
    const type = (e.type || '').toLowerCase();
    const toggles = e.parentElement && e.parentElement.querySelector(':scope > button[aria-pressed]');
    if (e.matches('button[aria-pressed]') || (type === 'checkbox' && toggles)) put(e, e.parentElement);
    else if (type === 'radio') put(e, 'radio:' + (e.name || path(e)));
    else if (type === 'checkbox') {
      const box = e.closest('fieldset, [role=group]');
      const named_ = e.name && all.filter(x => x.type === 'checkbox' && x.name === e.name).length > 1;
      put(e, box && root.contains(box) && box !== root ? box : named_ ? 'checkbox:' + e.name : e);
    } else put(e, e);
  }
  const members = key => all.filter(e => keyOf.get(e) === key);
  const isOption = e => ['radio', 'checkbox'].includes((e.type || '').toLowerCase());
  const optionText = e => {
    const l = (e.id && document.querySelector(`label[for="${CSS.escape(e.id)}"]`)) || e.closest('label');
    return clean(l ? l.innerText : e.value);
  };
  const labelled = e => { const ids = (e.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean);
    return clean(ids.map(i => document.getElementById(i)).filter(Boolean).map(x => x.innerText).join(' ')); };
  // A label tied to a radio or a checkbox, by `for` or by wrapping one: an option's label, never a question's (#312).
  const optionLabel = x => { const l = x.closest('label'); if (!l) return false;
    const to = l.htmlFor && document.getElementById(l.htmlFor);
    return !!((to && ['radio', 'checkbox'].includes((to.type || '').toLowerCase())) || l.querySelector('input[type=radio], input[type=checkbox]')); };
  // A group's question with no fieldset, legend or ARIA name (#312): the nearest text before its first option inside the
  // group's own container (its fieldset or group, else the element holding all its options), else that container's
  // previous sibling; never an option's label, nor anything holding a control.
  const groupQuestion = (mine, box) => {
    const first = mine[0];
    let box_ = box;
    if (!box_) { box_ = first.parentElement; while (box_ && !mine.every(m => box_.contains(m))) box_ = box_.parentElement; }
    if (!box_) return null;
    const plain = x => !x.querySelector(CONTROL) && !optionLabel(x) && !x.matches(CONTROL) && clean(x.innerText);
    const inside = [...box_.querySelectorAll('*')].filter(x => (x.compareDocumentPosition(first) & Node.DOCUMENT_POSITION_FOLLOWING)
      && !x.contains(first) && plain(x) && (x.parentElement === box_ || x.parentElement.querySelector(CONTROL))).pop();
    if (inside) return inside;
    const before = box_.previousElementSibling;
    return before && plain(before) ? before : null;
  };

  const fields = [];
  for (const key of order) {
    const mine = members(key), first = mine[0];
    const group = mine.length > 1 || isOption(first) && key !== first || first.matches('button[aria-pressed]');
    // The field's own entry: the highest element above it holding no other field's control.
    let entry = first;
    while (entry.parentElement && entry !== root && controls(entry.parentElement).every(c => keyOf.get(c) === key)) entry = entry.parentElement;
    if (!shown(entry) && !shown(first)) continue;
    const optionLabels = new Set(mine.filter(isOption).map(e => (e.id && document.querySelector(`label[for="${CSS.escape(e.id)}"]`)) || e.closest('label')));
    // The label: label[for], aria-labelledby, aria-label, a wrapping label, or the text set beside it in its entry; a
    // group's question by the text before it, a box's placeholder, a combobox's own aria-label (#312).
    let text = '', from = null;
    const box = group ? first.closest('fieldset, [role=group], [role=radiogroup]') : null;
    if (box && root.contains(box)) {
      const legend = box.querySelector(':scope > legend');
      if (legend) { text = legend.innerText; from = legend; }
      else if (labelled(box)) { text = labelled(box); from = box; }
      else if (box.getAttribute('aria-label')) text = box.getAttribute('aria-label');
    }
    if (!clean(text) && !group) {
      const forLabel = first.id && document.querySelector(`label[for="${CSS.escape(first.id)}"]`);
      const wrap = first.closest('label');
      if (forLabel && clean(forLabel.innerText)) { text = forLabel.innerText; from = forLabel; }
      else if (labelled(first)) { text = labelled(first); from = first; }
      else if (first.getAttribute('aria-label') && first.getAttribute('role') !== 'combobox') text = first.getAttribute('aria-label');
      else if (first.closest('[role=group]') && labelled(first.closest('[role=group]'))
               && controls(first.closest('[role=group]')).every(c => keyOf.get(c) === key)) {
        from = first.closest('[role=group]'); text = labelled(from); }
      else if (wrap && root.contains(wrap)) {
        const inner = [...wrap.querySelectorAll('[class*="label" i]')].find(x => !x.querySelector(CONTROL) && clean(x.innerText));
        if (inner) { text = inner.innerText; from = inner; }
        else { const copy = wrap.cloneNode(true); copy.querySelectorAll('input, select, textarea, option, button, script, style').forEach(x => x.remove());
               text = copy.textContent; from = wrap; }
      }
    }
    if (!clean(text)) {                             // the text set beside it: the last label-like text before it, after the field before
      const at = all.indexOf(first);
      const prev = all.slice(0, at).reverse().find(c => keyOf.get(c) !== key);
      const beside = [...root.querySelectorAll(BESIDE)].filter(x => precedes(x, first) && (!prev || precedes(prev, x))
          && !x.querySelector(CONTROL) && !(x.closest('label') && x.closest('label').querySelector(CONTROL))
          && ![...optionLabels].some(l => l && (l === x || l.contains(x))) && !optionLabel(x)
          && !/description|helper|hint/i.test(x.className || '') && clean(x.innerText)).pop();
      if (beside) { text = beside.innerText; from = beside; }
    }
    if (!clean(text) && group && mine.some(isOption)) {   // a group's question, by the text before it (#312)
      const q = groupQuestion(mine.filter(isOption), box && root.contains(box) ? box : null);
      if (q) { text = q.innerText; from = q; }
    }
    let starred = false;                            // a box nothing names: its placeholder, its * required (#312)
    if (!clean(text) && !group && first.matches('input, textarea, select') && first.getAttribute('role') !== 'combobox'
        && !['radio', 'checkbox', 'file'].includes((first.type || '').toLowerCase()) && clean(first.getAttribute('placeholder'))) {
      text = first.getAttribute('placeholder'); starred = /[*✱]\s*$/.test(clean(text));
    }
    if (!clean(text) && first.getAttribute('role') === 'combobox' && first.getAttribute('aria-label'))
      text = first.getAttribute('aria-label');      // a combobox nothing else names: its own ARIA name (#312)
    const label = strip(text);
    if (!label) continue;
    // The description: aria-describedby, else the entry's own description or help text.
    const described = (first.getAttribute('aria-describedby') || '').split(/\s+/).filter(Boolean).map(i => document.getElementById(i)).filter(Boolean);
    const help = described.length ? described : [[...entry.querySelectorAll('[class*="description" i], [class*="helper" i], [class*="hint" i]')]
      .find(x => !x.querySelector(CONTROL) && x !== from && !(from && from.contains(x)) && clean(x.innerText))].filter(Boolean);
    const description = clean(help.map(x => x.innerText).join(' '));
    const required = mine.some(e => e.required || e.getAttribute('aria-required') === 'true')
      || !!(box && box.getAttribute('aria-required') === 'true') || !!(from && from.nodeType === 1 && marked(from)) || starred;
    let kind = 'text', options = [];
    const type = (first.type || '').toLowerCase();
    if (first.matches('button[aria-pressed]') || mine.some(e => e.matches('button[aria-pressed]'))) {
      kind = 'choice'; options = mine.filter(e => e.matches('button[aria-pressed]')).map(e => clean(e.innerText));
    } else if (type === 'radio') { kind = 'choice'; options = mine.map(optionText); }
    else if (type === 'checkbox') { kind = group ? 'multi' : 'checkbox'; options = group ? mine.map(optionText) : []; }
    else if (first.tagName === 'SELECT') {
      kind = first.multiple ? 'multi' : 'choice';
      options = [...first.options].filter(o => o.value !== '' && !o.disabled).map(o => clean(o.text));
    } else if (first.tagName === 'TEXTAREA') kind = 'textarea';
    else if (type === 'file') kind = 'file';
    else if (first.getAttribute('role') === 'combobox' || first.getAttribute('aria-haspopup') === 'listbox') kind = 'combobox';
    const max = first.maxLength > 0 && ['text', 'textarea'].includes(kind) ? first.maxLength : null;
    fields.push({name: first.name || first.id || '', label, kind, required, options: options.filter(Boolean), description,
                 maxlength: max, path: path(first)});
  }
  const buttons = [...root.querySelectorAll('button, input[type=submit], [role=button]')].filter(shown).map(b => clean(b.innerText || b.value));
  const steps = buttons.some(t => /^(next|continue|next step|save (and|&) continue)$/i.test(t)) && !buttons.some(t => /submit|send|apply/i.test(t));
  const password = [...root.querySelectorAll('input[type=password]')].some(shown);   // a sign in form (fix round 3)
  return {fields, steps, password};
}"""

# The menu a combobox shows once opened: its own listbox (aria-controls, aria-owns), else a listbox that opening it showed;
# never one that was on the page before (a phone field's country list, say). With `before` null, the listboxes shown now.
MENU_JS = r"""([sel, before]) => {
  const path = e => { const out = []; for (let n = e; n && n.nodeType === 1 && n !== document.documentElement; n = n.parentElement) {
      let i = 1; for (let s = n.previousElementSibling; s; s = s.previousElementSibling) i++; out.unshift(`${n.tagName.toLowerCase()}:nth-child(${i})`); }
    return 'html > ' + out.join(' > '); };
  const shownBoxes = [...document.querySelectorAll('[role=listbox]')].filter(b => b.getClientRects().length);
  if (before === null) return shownBoxes.map(path);
  const e = document.querySelector(sel); if (!e) return [];
  const ids = [e.getAttribute('aria-controls'), e.getAttribute('aria-owns')].filter(Boolean).join(' ').split(/\s+/).filter(Boolean);
  let boxes = ids.map(i => document.getElementById(i)).filter(Boolean);
  if (!boxes.length) boxes = shownBoxes.filter(b => !before.includes(path(b)));
  return [...new Set(boxes.flatMap(b => [...b.querySelectorAll('[role=option]')]).map(o => (o.innerText || '').replace(/\s+/g, ' ').trim()).filter(Boolean))]; }"""

# The first Apply button or Application tab shown on the page, by its whole text.
APPLY_FIND_JS = r"""(pattern) => { const rx = new RegExp(pattern, 'i');
  return [...document.querySelectorAll('a, button, [role=button], [role=tab]')]
    .find(e => e.getClientRects().length && rx.test((e.innerText || e.getAttribute('aria-label') || '').replace(/\s+/g, ' ').trim())) || null; }"""

# The one Apply button or Application tab on a page with no form, by its whole text: its selector, and its link if it has one.
APPLY_JS = r"""(pattern) => {
  const path = e => { const out = []; for (let n = e; n && n.nodeType === 1 && n !== document.documentElement; n = n.parentElement) {
      let i = 1; for (let s = n.previousElementSibling; s; s = s.previousElementSibling) i++; out.unshift(`${n.tagName.toLowerCase()}:nth-child(${i})`); }
    return 'html > ' + out.join(' > '); };
  const hit = (""" + APPLY_FIND_JS + r""")(pattern);
  return hit ? {path: path(hit), href: hit.tagName === 'A' && /^https?:/i.test(hit.href) ? hit.href : null} : null; }"""

# What click_apply holds: the button at the path, and whether a click has reached the button it holds. Then the button to
# click: the one held while it is on the page, else the Apply button there now.
APPLY_HELD_JS = r"""path => { const held = {button: document.querySelector(path), clicked: false};
  window.addEventListener('click', e => { if (held.button && e.composedPath().includes(held.button)) held.clicked = true; }, true);
  return held; }"""
APPLY_HOLD_JS = r"""(held, pattern) => {
  if (!held.button || !held.button.isConnected) held.button = (""" + APPLY_FIND_JS + r""")(pattern);
  return held.button; }"""


def read_page(url: str) -> dict:
    """A form read from its page in headless Chromium, launched for the job and closed after it on every path (§2.7, The
    form reader): the page's own form or the one in an embedded frame, behind at most one click on its Apply button or
    Application tab. Every field's label, kind, required-ness, options (a combobox's menu opened, read and closed, with
    nothing picked) and stated limit. It never signs in, never solves a challenge, never types into the form and never
    submits; a sign in wall, a challenge, no form, or a form that shows its questions only after earlier steps is
    `not_read` with its line, and the paste box stays."""
    with playwright() as pw:
        browser = pw.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            if ROUTES is not None:                    # tests answer every request from recorded pages
                ROUTES(page)
            page.goto(url, wait_until="domcontentloaded", timeout=45_000)
            return page_form(page)
        finally:
            browser.close()


def page_form(page) -> dict:
    """What read_page finds on a loaded page, in order: a challenge; a sign in wall (a site whose forms sit behind an
    account, or a visible password box), checked before each look and again when no form is found; the application form
    (else one Apply click, click_apply, and a second look; a search, filter or sign in form is never it, is_application); the earlier
    steps; then the fields, each sorted by the same rules as a form read as data."""
    if challenged(page):
        return not_read(CHALLENGE)
    if signed_in_only(page):                          # a sign in form is never the application form (fix rounds 1, 2)
        return not_read(SIGN_IN)
    found = look(page)
    if found is None:
        target = page.main_frame.evaluate(APPLY_JS, APPLY.pattern)
        if target:                                    # the one click it may make: Apply, or the Application tab
            if target["href"]:
                page.goto(target["href"], wait_until="domcontentloaded", timeout=45_000)
            else:
                click_apply(page, target["path"])
            if challenged(page):
                return not_read(CHALLENGE)
            if signed_in_only(page):                  # Apply led to a sign in: still never read as the form (fix round 2)
                return not_read(SIGN_IN)
            found = look(page)
    if found is None:
        return not_read(SIGN_IN if signed_in_only(page) else NO_FORM)
    frame, read = found
    if read["steps"]:
        return not_read(STEPS)
    fields, names = [], set()
    for raw in read["fields"]:
        if raw["kind"] == "combobox":
            options = menu_options(frame, raw["path"])
            raw = {**raw, "kind": "choice" if options else "text", "options": options}
        name = raw["name"] or f"field_{len(fields) + 1}"
        while name in names:                          # every stored field has its own name, as the drafts are keyed by it
            name += "_"
        names.add(name)
        fields.append(page_form_field({**raw, "name": name}))
    return {"source": "page", "fields": fields} if fields else not_read(NO_FORM)


def click_apply(page, path: str) -> None:
    """The one click on Apply (§2.7, The form reader). A page that replaces its button has the new one looked up and clicked
    instead (issue 2445). One that can't land in PAGE_MS, a pop-up lying over the button, is made once in the page itself, by
    the button's own click(), so nothing on the pop-up is closed, accepted or answered. One that landed before Playwright's
    time ran out is never made again, and a button that is gone gets none; the look goes on either way (issue 2334)."""
    import time
    deadline = time.monotonic() + PAGE_MS / 1000
    try:
        held = page.main_frame.evaluate_handle(APPLY_HELD_JS, path)
        while (left := (deadline - time.monotonic()) * 1000) > 0:
            button = held.evaluate_handle(APPLY_HOLD_JS, APPLY.pattern).as_element()
            if button is None:                        # gone, or between two copies of it
                page.wait_for_timeout(min(50, left))
                continue
            try:
                button.click(timeout=max(1, left))
                return                                # made, whether or not the page let the listener see it (issue 2452)
            except Exception:                         # covered, or replaced while the click waited
                pass
            if held.evaluate("held => held.clicked"):     # it landed, then ran out of time
                return
        if held.evaluate("(held, pattern) => { const e = (" + APPLY_HOLD_JS + ")(held, pattern); if (e) e.click(); return !!e; }",
                         APPLY.pattern):
            page.wait_for_timeout(300)                # a click made in the page waits for no page it opens, as Playwright's does
            page.wait_for_load_state("domcontentloaded", timeout=PAGE_MS)
    except Exception:                                 # the page is already on its way to another
        pass


def is_application(read: dict) -> bool:
    """Whether a form READ_JS found is an application form (fix rounds 1, 2): it holds a file input or a textarea, a field
    whose label names a résumé (RESUME), or an identity field (name, email, phone) or profile link the fixed table answers
    by label (APPLICATION_KEYS). A location, or a demographic choice, doesn't count, so a job search or filter form
    (Keywords, Location, Department) is none of these and the reader follows Apply instead. A form holding a visible
    password box is a sign in form, never the application form, however late it is drawn (fix round 3)."""
    if read.get("password"):
        return False
    for f in read["fields"]:
        kind = "text" if f["kind"] == "combobox" else f["kind"]
        if kind in ("file", "textarea") or RESUME.search(f["label"]) or label_key({**f, "kind": kind}) in APPLICATION_KEYS:
            return True
    return False


APPLICATION_KEYS = {"identity.first_name+identity.last_name", LEGAL_NAME, "identity.first_name", "identity.last_name", "identity.email",
                    "identity.phone", "identity.linkedin", "identity.github", "identity.website"}   # never the location


def look(page, wait_s: float | None = None):
    """(frame, what READ_JS read) for the first frame holding an application form (is_application), the page's own
    first; polled until one shows or FORM_WAIT_S runs out, since a form is often drawn by script after the page loads."""
    import time
    deadline = time.monotonic() + (FORM_WAIT_S if wait_s is None else wait_s)
    while True:
        for frame in page.frames:
            try:
                read = frame.evaluate(READ_JS)
            except Exception:                         # a frame gone or navigating: the next pass looks again
                continue
            if read and is_application(read):
                return frame, read
        if time.monotonic() >= deadline:
            return None
        page.wait_for_timeout(250)


def menu_options(frame, path: str) -> list[str]:
    """A combobox's options: its menu opened with a click, read, and closed again with nothing picked (§2.7)."""
    box = frame.locator(path).first
    try:
        before = frame.evaluate(MENU_JS, [path, None])
        box.click(timeout=PAGE_MS)
        frame.wait_for_timeout(300)
        return frame.evaluate(MENU_JS, [path, before])
    except Exception:
        return []
    finally:
        try:
            box.blur(timeout=PAGE_MS)
        except Exception:
            pass


def challenged(page) -> bool:
    """A challenge page or a visible challenge frame: reCAPTCHA's challenge, hCaptcha, Turnstile, or a "verify you are human"
    page. Never solved (§2.7)."""
    try:
        text = page.title() + "\n" + page.main_frame.evaluate("() => document.body ? document.body.innerText.slice(0, 3000) : ''")
    except Exception:
        text = ""
    if CHALLENGE_TEXT.search(text):
        return True
    frames = page.locator(CHALLENGE_FRAMES)
    for i in range(frames.count()):
        box = frames.nth(i).bounding_box()
        if frames.nth(i).is_visible() and box and box["width"] > 1 and box["height"] > 1:
            return True
    return False


def signed_in_only(page) -> bool:
    """A sign in wall: a site whose forms sit behind an account (Workday, iCIMS and the like), or a visible password box."""
    if SIGN_IN_HOSTS.search(urlsplit(page.url).hostname or ""):
        return True
    for frame in page.frames:
        try:
            if frame.evaluate("() => [...document.querySelectorAll('input[type=password]')].some(e => e.getClientRects().length)"):
                return True
        except Exception:
            continue
    return False


READ_PAGE = read_page                                 # the browser reader; tests point the browser at recorded pages
