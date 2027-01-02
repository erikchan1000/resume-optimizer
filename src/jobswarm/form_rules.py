"""Deterministic ATS form-safety, option-matching, and confirmation rules.

Every rule in this module fails closed rather than guessing:
- Sponsorship / visa / immigration intent is checked BEFORE generic work authorization.
- Text-based location prompts are separated from boolean location questions.
- Multi-select job location options are intersected against the job's actual locations.
- Unprofiled EEO questions only accept explicit decline options.
- Null profile fields and high-stakes legal disclosures return explicit blocker reasons.
- Ashby submission confirmation requires a dedicated confirmation container/heading
  with no active spinner, no validation errors, and no active form+submit button.
"""

from __future__ import annotations

import re
from typing import Any, Literal, TypedDict

WorkAuthKind = Literal[
    "sponsorship",
    "work_authorization",
    "combined_auth_and_sponsorship",
    "us_citizenship",
    "sanctioned_country_citizenship",
    "other",
]
TextLocationKind = Literal[
    "city_state",
    "city",
    "state",
    "country",
    "postal_code",
    "none",
]
EeoFieldKind = Literal[
    "gender",
    "race_ethnicity",
    "veteran_status",
    "disability_status",
    "unprofiled",
]


class AshbyDomState(TypedDict):
    """Structured DOM snapshot inspected after clicking Submit on Ashby."""

    url: str
    has_active_spinner: bool
    has_submit_button_visible: bool
    form_still_present: bool
    validation_errors: list[str]
    confirmation_container_text: str
    heading_texts: list[str]


_VALID_EEO_KINDS: frozenset[str] = frozenset(
    {
        "gender",
        "race_ethnicity",
        "veteran_status",
        "disability_status",
        "unprofiled",
    }
)

_WHITESPACE_RE = re.compile(r"\s+")
_PUNCT_STRIP_CHARS = " \t\n\r*.:;,!?()[]\"'"

_SPONSORSHIP_EXPLICIT_RE = re.compile(
    r"(?:"
    r"\bsponso?r"
    r"|\bsponorship\b"
    r")",
    re.IGNORECASE,
)

_VISA_IMMIGRATION_RE = re.compile(
    r"(?:"
    r"\bvisa\b"
    r"|\bimmigration\b"
    r"|\bh-?1b\b"
    r"|\bwork\s+permit\b"
    r"|\bopt\s+or\s+h-?4\b"
    r"|\bstem\s+opt\b"
    r"|\bf-?1\s+(?:visa|opt|status|cpt)\b"
    r"|\boptional\s+practical\s+training\b"
    r")",
    re.IGNORECASE,
)

_SPONSORSHIP_NEED_VERB_RE = re.compile(
    r"\b(?:require\w*|need\w*|petition\w*|file\b|filing\b|transfer\b|support\w*|obtain\w*|apply\s+for)\b",
    re.IGNORECASE,
)

_WORK_AUTH_INTENT_RE = re.compile(
    r"(?:"
    r"\bwork\s+authori[sz]ation\b"
    r"|\bwork\s+authori[sz]ed\b"
    r"|\bauthori[sz]ed\b(?:\s+[\w.'-]+){0,6}\s+to\s+work\b"
    r"|\bauthori[sz]ed\s+(?:for|to)\s+employment\b"
    r"|\bemployment\s+eligibility\b"
    r"|\beligible\s+to\s+work\b"
    r"|\bright\s+to\s+work\b"
    r"|\bworking\s+status\b"
    r")",
    re.IGNORECASE,
)

_SANCTIONED_COUNTRY_RE = re.compile(
    r"(?:"
    r"\bofac\b"
    r"|\b(?:cuba|iran|north\s+korea|dprk|syria|crimea)\b"
    r"|\bembargoed\s+countr"
    r"|\bsanctioned\s+countr"
    r")",
    re.IGNORECASE,
)

_DEEMED_EXPORT_AFFECT_RE = re.compile(
    r"\bdeemed\s+export\s+rule\s+affect\b",
    re.IGNORECASE,
)

_US_CITIZENSHIP_INTENT_RE = re.compile(
    r"(?:"
    r"\bu\.?s\.?\s+citizen(?:ship|s)?\b"
    r"|\bunited\s+states\s+citizen(?:ship|s)?\b"
    r"|\bu\.?s\.?\s+person(?:hood|s)?\b"
    r"|\bprotected\s+individual\b"
    r"|\b1324b\b"
    r"|\bimmigration\s+and\s+nationality\s+act\b"
    r"|\bexport\s+(?:control|compliance)\b"
    r"|\bitar\b"
    r"|\bexport\s+administration\s+regulations\b"
    r"|\bfedramp\b"
    r"|\bcjis\b"
    r"|^\s*citizenship\s+status\s*\*?\s*$"
    r"|^\s*nationality\s*\*?\s*$"
    r")",
    re.IGNORECASE,
)

_INA_ACT_RE = re.compile(
    r"\bimmigration\s+and\s+(?:nationality|naturalization)\s+act\b",
    re.IGNORECASE,
)
_REQUIRE_WORK_AUTH_RE = re.compile(
    r"\b(?:do|will|would)\s+you\b(?:\s+[\w.'-]+){0,6}\s+\brequire\w*\b(?:\s+[\w.'-]+){0,4}\s+\bwork\s+authori[sz]ation\b",
    re.IGNORECASE,
)
_AUTHORIZED_TO_WORK_RE = re.compile(
    r"\bauthori[sz]ed\b(?:\s+[\w.'-]+){0,6}\s+to\s+work\b",
    re.IGNORECASE,
)
_EMPLOYER_NEED_SPONSOR_RE = re.compile(
    r"(?:\bwould\s+an\s+employer\s+need\s+to\b|\bemployer\s+need\s+to\s+do\b)",
    re.IGNORECASE,
)
_NEED_TO_FILE_RE = re.compile(r"\bneed\s+to\s+file\b", re.IGNORECASE)

_COMBINED_WITHOUT_SPONSORSHIP_RE = re.compile(
    r"(?:"
    r"\bwithout\s+(?:[\w'-]+\s+){0,10}(?:[\w'-]*sponso?r\w*|sponorship|visa\w*|immigration\w*|work\s+permit)\b"
    r"|\band\s+(?:do|will)\s+not\s+(?:now\s+or\s+in\s+the\s+future\s+)?(?:require|need)\s+"
    r"(?:[\w'-]+\s+){0,10}(?:[\w'-]*sponso?r\w*|sponorship|visa\w*|immigration\w*|work\s+permit)\b"
    r")",
    re.IGNORECASE,
)

_PAREN_EXAMPLE_RE = re.compile(
    r"\(\s*(?:e\.?\s*g\.?|for\s+example|i\.?\s*e\.?)\b[^)]*\)",
    re.IGNORECASE,
)
_TRAILING_NOTE_RE = re.compile(
    r"(?:\(\s*)?(?:please\s+note|note\s*:|\*\*if\s+you\s+are\s+currently\b)[\s\S]*$",
    re.IGNORECASE,
)

_SPONSORSHIP_AFFIRMATIVE_START_RE = re.compile(
    r"^(?:yes\b|y$|true\b)",
    re.IGNORECASE,
)
_SPONSORSHIP_NEGATIVE_START_RE = re.compile(
    r"^(?:no\b|n$|false\b|never\b|none\b|without\b|not\s+require\b|not\s+needed\b)",
    re.IGNORECASE,
)
_NEGATED_REQUIRE_SUFFIX_RE = re.compile(
    r"(?:\b(?:do\s+not|don['’]?t|will\s+not|won['’]?t|would\s+not|wouldn['’]?t|never|no\s+need\s+to|no|not|without)\s+"
    r"(?:(?:now|currently|ever|in\s+the\s+future|at\s+any\s+point|also|company|employer|visa|immigration|work|future|current)\s+){0,4})$",
    re.IGNORECASE,
)
_POSITIVE_REQUIRE_SPONSORSHIP_RE = re.compile(
    r"(?:"
    r"\b(?:requires?|requiring|needs?|needing)\b(?:(?![.,;!?]|\bbut\b|\bhowever\b).){0,40}?\b(?:sponso?r\w*|sponorship|visa|immigration|work\s+permit|support|transfer|eor)\b"
    r"|\b(?:sponso?r\w*|sponorship|visa|immigration|work\s+permit)\s+(?:is\s+|will\s+be\s+)?(?:required|needed)\b"
    r"|\bwith\s+(?:(?!no\b|not\b)\w+\s+){0,2}(?:sponso?r\w*|sponorship|visa|immigration)\b"
    r")",
    re.IGNORECASE,
)
_NEGATIVE_SPONSORSHIP_PHRASE_RE = re.compile(
    r"(?:"
    r"\bi\s+(?:do\s+not|don['’]?t|will\s+not|won['’]?t)\s+(?:now\s+|currently\s+)?(?:require|need)\b"
    r"|\b(?:do\s+not|don['’]?t|will\s+not|won['’]?t|does\s+not|doesn['’]?t)\s+(?:now\s+|currently\s+)?(?:require|need)\b"
    r"|\bnot\s+require\s+(?:\w+\s+){0,3}(?:sponso?r\w*|sponorship|visa|immigration)\b"
    r"|\bno\s+(?:visa\s+|immigration\s+|company\s+|employer\s+)?(?:sponso?r\w*|sponorship|visa\s+required)\b"
    r"|\bno\s+visa\s+required\b"
    r"|\bwithout\s+(?:\w+\s+){0,3}(?:sponso?r\w*|sponorship|visa|immigration)\b"
    r")",
    re.IGNORECASE,
)

_AUTH_NEGATIVE_START_RE = re.compile(
    r"^(?:no\b|n$|false\b|i\s+am\s+not\b|not\s+authori[sz]ed\b|not\s+eligible\b|not\s+a\s+u\.?s\.?\b)",
    re.IGNORECASE,
)
_AUTH_POSITIVE_WORD_RE = re.compile(
    r"(?:\bauthori[sz]ed\b|\beligible\s+to\s+work\b|\bwithout\s+sponso?r\w*|\bno\s+restriction\w*|\bunrestricted\b|\bcan\s+work\s+for\s+any\s+employer\b|\bany\s+employer\b|\bu\.?s\.?\s+citizen\b|\bunited\s+states\s+citizen\b|\bcitizen\s*/\s*permanent\s+resident\b)",
    re.IGNORECASE,
)
_AUTH_NEGATIVE_PHRASE_RE = re.compile(
    r"(?:\bnot\s+authori[sz]ed\b|\bnot\s+eligible\b|\bi\s+am\s+not\s+authori[sz]ed\b|\bdo\s+not\s+have\s+work\s+authori[sz]ation\b|\bnot\s+a\s+u\.?s\.?\s+(?:citizen|person)\b)",
    re.IGNORECASE,
)

_CITIZEN_EXACT_POSITIVE_RE = re.compile(
    r"(?:"
    r"\bu\.?s\.?\s+citizen\b"
    r"|\bunited\s+states\s+citizen\b"
    r"|\bcitizen\s+of\s+the\s+(?:u\.?s\.?|united\s+states)(?!\w)"
    r")",
    re.IGNORECASE,
)
_CITIZEN_BROAD_POSITIVE_RE = re.compile(
    r"(?:"
    r"\bu\.?s\.?\s+person\b"
    r"|\bcitizen\s*/\s*permanent\s+resident\b"
    r"|\bcitizen\s+or\s+(?:lawful\s+)?permanent\s+resident\b"
    r"|\bcitizen\s+or\s+national\b"
    r")",
    re.IGNORECASE,
)
_CITIZEN_NEGATIVE_PHRASE_RE = re.compile(
    r"(?:"
    r"\bnot\s+(?:a\s+)?(?:u\.?s\.?|united\s+states)\s+(?:citizen|person|national)\b"
    r"|\bnot\s+(?:a\s+)?citizen\s+of\s+the\s+(?:u\.?s\.?|united\s+states)(?!\w)"
    r"|\bi\s+am\s+not\s+(?:a\s+)?(?:u\.?s\.?|united\s+states)\s+(?:citizen|person)\b"
    r"|\bnon[\s-]?u\.?s\.?\s+(?:citizen|person)\b"
    r"|\bforeign\s+(?:national|person)\b"
    r"|\bdo\s+not\s+meet\b"
    r")",
    re.IGNORECASE,
)

_POSTAL_CODE_RE = re.compile(
    r"\b(?:postal\s*code|zip\s*code|zip\s*/\s*postal|zip)\b",
    re.IGNORECASE,
)
_CITY_STATE_PHRASE_RE = re.compile(
    r"(?:"
    r"\bwhere\s+(?:do\s+)?you\s+(?:currently\s+)?(?:reside|live)\b"
    r"|\bwhere\s+are\s+you\s+(?:currently\s+)?(?:located|based|living|residing)\b"
    r"|\bcurrent\s+(?:home\s+)?location\b"
    r"|\bpreferred\s+(?:office\s+)?location\b"
    r"|\b(?:street|home|mailing|residential)\s+address\b"
    r"|\baddress\s+line\b"
    r")",
    re.IGNORECASE,
)
_CITY_WORD_RE = re.compile(r"\bcit(?:y|ies)\b", re.IGNORECASE)
_STATE_WORD_RE = re.compile(r"\bstate\b", re.IGNORECASE)
_STATE_PROMPT_RE = re.compile(
    r"(?:"
    r"\b(?:what|which)\s+(?:u\.?s\.?\s+)?state\b"
    r"|\b(?:your|current|home|residence)\s+state\b"
    r"|\bstate\s*(?:/|or|&)\s*province\b"
    r"|\bprovince\b"
    r"|^\s*(?:current\s+|home\s+)?state\b"
    r")",
    re.IGNORECASE,
)
_COUNTRY_PROMPT_RE = re.compile(
    r"(?:"
    r"\b(?:in\s+)?(?:what|which)\s+country\b"
    r"|\bcountry\s+of\s+residence\b"
    r"|\bcountry\s+where\s+you\s+(?:currently\s+)?(?:reside|live|are\s+located|are\s+based)\b"
    r"|^\s*(?:current\s+|home\s+)?country\b"
    r")",
    re.IGNORECASE,
)
_PASSPORT_OR_CITIZENSHIP_RE = re.compile(
    r"(?:"
    r"\bpassport\s+country\b"
    r"|\bcountry\s+of\s+passport\b"
    r"|\bcountry\s+issued\s+(?:your\s+)?passport\b"
    r"|\bcountry\s+of\s+citizenship\b"
    r"|\bcitizenship\b"
    r")",
    re.IGNORECASE,
)
_LOCATION_TEXT_EXTRA_RE = re.compile(
    r"(?:"
    r"\bcity\s+and\s+state\b"
    r"|\bcity\s*[,/&]\s*state\b"
    r"|\bstreet\s+address\b"
    r"|\bhome\s+address\b"
    r"|\bmailing\s+address\b"
    r"|\baddress\s+line\b"
    r")",
    re.IGNORECASE,
)

# Canonical city/region hub aliases. Specific Bay Area cities stay distinct so a
# San Francisco-only role matches SF (not Menlo Park); "bay_area" expands only when
# the job location literally states "Bay Area".
_HUB_ALIASES: dict[str, tuple[str, ...]] = {
    "remote": ("remote", "anywhere", "work from home", "wfh"),
    "san_francisco": ("san francisco", "sf", "sfo"),
    "san_jose": ("san jose",),
    "menlo_park": ("menlo park",),
    "mountain_view": ("mountain view",),
    "palo_alto": ("palo alto",),
    "san_mateo": ("san mateo",),
    "oakland": ("oakland",),
    "fremont": ("fremont",),
    "sunnyvale": ("sunnyvale",),
    "santa_clara": ("santa clara",),
    "redwood_city": ("redwood city",),
    "san_bruno": ("san bruno",),
    "san_carlos": ("san carlos",),
    "campbell": ("campbell",),
    "cupertino": ("cupertino",),
    "foster_city": ("foster city",),
    "berkeley": ("berkeley",),
    "south_san_francisco": ("south san francisco",),
    "new_york": ("new york", "new york city", "nyc"),
    "seattle": ("seattle", "sea"),
    "los_angeles": ("los angeles", "la"),
    "washington_dc": (
        "washington, dc",
        "washington dc",
        "washington, d.c.",
        "washington, d.c",
        "washington d.c.",
        "washington d.c",
        "d.c.",
        "d.c",
        "dc",
    ),
    "boston": ("boston",),
    "austin": ("austin",),
    "chicago": ("chicago",),
}
_BAY_AREA_HUBS: frozenset[str] = frozenset(
    {
        "san_francisco",
        "san_jose",
        "menlo_park",
        "mountain_view",
        "palo_alto",
        "san_mateo",
        "oakland",
        "fremont",
        "sunnyvale",
        "santa_clara",
        "redwood_city",
        "san_bruno",
        "san_carlos",
        "campbell",
        "cupertino",
        "foster_city",
        "berkeley",
        "south_san_francisco",
    }
)
_LOCAL_PREFERRED_HUBS: frozenset[str] = _BAY_AREA_HUBS | {"remote"}
_BAY_AREA_PHRASE_RE = re.compile(r"\b(?:sf\s+)?bay\s+area\b", re.IGNORECASE)
_MULTI_LOC_SPLIT_RE = re.compile(r"[;|\n•]+")
_PAREN_GROUP_RE = re.compile(r"\(([^()]*)\)")
_INNER_CITY_SPLIT_RE = re.compile(r"[,;|\n•()]|\bor\b", re.IGNORECASE)
_LEADING_MODE_PREFIX_RE = re.compile(
    r"^(?:(?:hybrid|onsite|on-site|in-person|in-office|remote|any\s+office)\s*[-–—:/]?\s*)+",
    re.IGNORECASE,
)
_NOISE_CITY_TOKENS: frozenset[str] = frozenset(
    {
        "usa",
        "us",
        "u.s",
        "u.s.a",
        "united states",
        "canada",
        "ca",
        "uk",
        "united kingdom",
        "hybrid",
        "onsite",
        "on-site",
        "in-office",
        "in-person",
        "office",
        "any office",
        "global",
        "hq",
    }
)
_US_STATE_NAMES: frozenset[str] = frozenset(
    {
        "alabama",
        "alaska",
        "arizona",
        "arkansas",
        "california",
        "colorado",
        "connecticut",
        "delaware",
        "district of columbia",
        "florida",
        "georgia",
        "hawaii",
        "idaho",
        "illinois",
        "indiana",
        "iowa",
        "kansas",
        "kentucky",
        "louisiana",
        "maine",
        "maryland",
        "massachusetts",
        "michigan",
        "minnesota",
        "mississippi",
        "missouri",
        "montana",
        "nebraska",
        "nevada",
        "new hampshire",
        "new jersey",
        "new mexico",
        "new york state",
        "north carolina",
        "north dakota",
        "ohio",
        "oklahoma",
        "oregon",
        "pennsylvania",
        "rhode island",
        "south carolina",
        "south dakota",
        "tennessee",
        "texas",
        "utah",
        "vermont",
        "virginia",
        "washington state",
        "west virginia",
        "wisconsin",
        "wyoming",
    }
)

_DECLINE_PHRASE_RE = re.compile(
    r"(?:"
    r"\bdon['’]?t\s+wish\b"
    r"|\bdo\s+not\s+wish\b"
    r"|\bwish\s+not\s+to\b"
    r"|\bnot\s+wish\s+to\b"
    r"|\bprefer\s+not\b"
    r"|\bdecline\b"
    r"|\bchoose\s+not\b"
    r"|\brather\s+not\b"
    r")",
    re.IGNORECASE,
)

_HISTORY_DATE_PART_RE = re.compile(
    r"^\s*(?:start|end)\s+date\s+(?:month|year)\s*\*?\s*$",
    re.IGNORECASE,
)

_RELOCATION_START_DATE_CONTEXT_RE = re.compile(
    r"\b(?:relocat\w*|based\s+in|on[\s-]?site|hybrid|commut\w*|willing\s+to\s+move|before\s+your\s+start\s+date)\b",
    re.IGNORECASE,
)

_START_DATE_RE = re.compile(
    r"(?:"
    r"\bearliest\s+start\s+date\b"
    r"|\bwhen\s+can\s+you\s+start\b"
    r"|\bavailable\s+start\s+date\b"
    r"|\bprojected\s+start\s+date\b"
    r"|\banticipated\s+start\s+date\b"
    r"|\bdesired\s+start\s+date\b"
    r"|\bstart\s+date\b"
    r")",
    re.IGNORECASE,
)

_LEGAL_BLOCKERS: tuple[tuple[re.Pattern[str], str, str], ...] = (
    (
        re.compile(
            r"(?:\bfinra\b|\bbroker[\s-]?dealer\b|\boutside\s+business\s+activit|\boba\b|\bown,?\s+operate,?\s+or\s+provide\s+services\s+to\s+any\s+other\s+business\b)",
            re.IGNORECASE,
        ),
        "finra_oba",
        "legal_disclosure: FINRA / broker-dealer / outside business activities requires explicit candidate review",
    ),
    (
        re.compile(
            r"(?:\bbinding\s+arbitration\b|\barbitration\s+agreement\b|\bmutual\s+arbitration\b)",
            re.IGNORECASE,
        ),
        "arbitration_agreement",
        "legal_disclosure: arbitration agreement requires explicit candidate review",
    ),
    (
        re.compile(
            r"(?:\bnon[\s-]?compete\b|\bnon[\s-]?competition\b)",
            re.IGNORECASE,
        ),
        "non_compete",
        "legal_disclosure: non-compete disclosure requires explicit candidate review",
    ),
    (
        re.compile(
            r"(?:\bgovernment\s+official\b|\bpublic\s+official\b)",
            re.IGNORECASE,
        ),
        "government_official",
        "legal_disclosure: government/public official disclosure requires explicit candidate review",
    ),
)

_CONFIRMATION_PHRASES: tuple[str, ...] = (
    "application submitted",
    "application has been submitted",
    "application has been successfully submitted",
    "application was successfully submitted",
    "thank you for applying",
    "thank you for submitting your application",
    "we have received your application",
    "we've received your application",
    "your application has been received",
    "thanks for applying",
    "application received",
)


def _norm(text: str) -> str:
    return _WHITESPACE_RE.sub(" ", text).strip().lower()


def _strip_edge(text: str) -> str:
    return _norm(text).strip(_PUNCT_STRIP_CHARS)


def _token_re(alias: str) -> re.Pattern[str]:
    return re.compile(rf"(?<!\w){re.escape(alias)}(?!\w)", re.IGNORECASE)


_HUB_REGEXES: dict[str, tuple[re.Pattern[str], ...]] = {
    hub: tuple(_token_re(alias) for alias in aliases)
    for hub, aliases in _HUB_ALIASES.items()
}


_WORK_AUTH_ATTESTATION_RE = re.compile(
    r"(?:relies\s+on\s+my\s+answers|if\s+any\s+answer\s+is\s+inaccurate|certify\s+that\s+my\s+answers)",
    re.IGNORECASE,
)


def _strip_explanatory_notes(text: str) -> str:
    """Strip trailing 'Please note:' helper notes and parenthetical '(e.g., ...)' lists."""
    note_match = _TRAILING_NOTE_RE.search(text)
    if note_match is not None and note_match.start() >= 20:
        text = text[: note_match.start()].strip()
    return _PAREN_EXAMPLE_RE.sub(" ", text).strip()


def classify_work_auth_question(label: str) -> WorkAuthKind:
    """Classify a work-authorization / sponsorship / U.S. citizenship question safely.

    - OFAC / sanctioned-country citizenship questions are isolated first so they
      never invert to ``us_citizenship``.
    - Trailing helper notes ('Please note: ...') and parenthetical '(e.g. ...)'
      lists are stripped before intent detection so incidental words like 'visa'
      or 'immigration' never invert U.S. Person or work-authorization prompts.
    - Explicit sponsorship intent is evaluated before generic work authorization
      so prompts like 'require sponsorship for work authorization?' stay
      ``sponsorship``.
    """
    text = _norm(label)
    if not text:
        return "other"
    if _WORK_AUTH_ATTESTATION_RE.search(text) is not None:
        return "other"
    if _DEEMED_EXPORT_AFFECT_RE.search(text) is not None:
        return "other"
    if _SANCTIONED_COUNTRY_RE.search(text) is not None:
        return "sanctioned_country_citizenship"

    primary = _strip_explanatory_notes(text)
    primary_no_ina = _INA_ACT_RE.sub(" ", primary)
    has_auth = _WORK_AUTH_INTENT_RE.search(primary) is not None
    has_explicit_sponsorship = _SPONSORSHIP_EXPLICIT_RE.search(primary) is not None
    has_visa_or_immig = _VISA_IMMIGRATION_RE.search(primary_no_ina) is not None
    has_us_citizenship = _US_CITIZENSHIP_INTENT_RE.search(primary) is not None
    has_require_work_auth = (
        _REQUIRE_WORK_AUTH_RE.search(primary) is not None
        and _AUTHORIZED_TO_WORK_RE.search(primary) is None
    )
    has_employer_need = _EMPLOYER_NEED_SPONSOR_RE.search(primary) is not None or (
        _NEED_TO_FILE_RE.search(primary) is not None
        and (has_auth or has_visa_or_immig or "employer" in primary)
    )
    has_sponsorship = (
        has_explicit_sponsorship
        or has_require_work_auth
        or has_employer_need
        or (
            has_visa_or_immig
            and not has_us_citizenship
            and (not has_auth or _SPONSORSHIP_NEED_VERB_RE.search(primary) is not None)
        )
    )

    if has_auth and _COMBINED_WITHOUT_SPONSORSHIP_RE.search(primary) is not None:
        return "combined_auth_and_sponsorship"
    if has_explicit_sponsorship:
        return "sponsorship"
    if has_us_citizenship and not has_auth:
        return "us_citizenship"
    if has_sponsorship:
        return "sponsorship"
    if has_auth:
        return "work_authorization"
    return "other"


def _is_affirming_sponsorship(opt_norm: str) -> bool:
    for match in _POSITIVE_REQUIRE_SPONSORSHIP_RE.finditer(opt_norm):
        prefix = opt_norm[max(0, match.start() - 48) : match.start()]
        if _NEGATED_REQUIRE_SUFFIX_RE.search(prefix) is None:
            return True
    return False


def pick_sponsorship_option(options: list[str], requires_sponsorship: bool) -> str | None:
    """Select the unambiguous option matching ``requires_sponsorship``.

    When ``requires_sponsorship`` is ``False``, options starting with or affirming
    ``yes`` / requiring sponsorship are rejected unconditionally.
    """
    cleaned = [(opt, _norm(opt)) for opt in options if opt.strip()]
    if not cleaned:
        return None

    if not requires_sponsorship:
        safe = [
            (opt, norm)
            for opt, norm in cleaned
            if not _SPONSORSHIP_AFFIRMATIVE_START_RE.search(norm)
            and not _is_affirming_sponsorship(norm)
        ]
        for opt, norm in safe:
            if _strip_edge(norm) == "no":
                return opt
        for opt, norm in safe:
            if _NEGATIVE_SPONSORSHIP_PHRASE_RE.search(norm) is not None:
                return opt
        for opt, norm in safe:
            if re.match(r"^no,\s+nothing\b", norm) is not None:
                return opt
        for opt, norm in safe:
            if re.match(r"^no(?:\s*[,.\-:—]|\s|$)", norm) is not None:
                return opt
        for opt, norm in safe:
            if (
                _CITIZEN_EXACT_POSITIVE_RE.search(norm) is not None
                and "permanent resident" not in norm
                and "green card" not in norm
            ):
                return opt
        for opt, norm in safe:
            if _CITIZEN_EXACT_POSITIVE_RE.search(norm) is not None:
                return opt
        for opt, norm in safe:
            if _strip_edge(norm) in {"not applicable", "n/a"}:
                return opt
        return None

    safe_yes = [
        (opt, norm)
        for opt, norm in cleaned
        if not _SPONSORSHIP_NEGATIVE_START_RE.search(norm)
        and _NEGATIVE_SPONSORSHIP_PHRASE_RE.search(norm) is None
    ]
    for opt, norm in safe_yes:
        if _strip_edge(norm) == "yes":
            return opt
    for opt, norm in safe_yes:
        if _is_affirming_sponsorship(norm):
            return opt
    for opt, norm in safe_yes:
        if re.match(r"^yes(?:\s*[,.\-:—]|\s|$)", norm) is not None:
            return opt
    return None


def pick_work_auth_option(options: list[str], authorized_in_us: bool) -> str | None:
    """Select the unambiguous work-authorization option matching ``authorized_in_us``.

    When ``authorized_in_us`` is ``True``, any option asserting that sponsorship
    is required or starting with ``No`` is rejected.
    """
    cleaned = [(opt, _norm(opt)) for opt in options if opt.strip()]
    if not cleaned:
        return None

    if authorized_in_us:
        safe = [
            (opt, norm)
            for opt, norm in cleaned
            if not _AUTH_NEGATIVE_START_RE.search(norm)
            and _AUTH_NEGATIVE_PHRASE_RE.search(norm) is None
            and not _is_affirming_sponsorship(norm)
        ]
        for opt, norm in safe:
            if _strip_edge(norm) == "yes":
                return opt
        for opt, norm in safe:
            if re.search(
                r"\bwithout\s+(?:\w+\s+){0,3}(?:sponso?r\w*|sponorship|visa|immigration)\b",
                norm,
            ) is not None:
                return opt
        for opt, norm in safe:
            if re.match(r"^yes(?:\s*[,.\-:—]|\s|$)", norm) is not None:
                return opt
        for opt, norm in safe:
            if _CITIZEN_EXACT_POSITIVE_RE.search(norm) is not None:
                return opt
        for opt, norm in safe:
            if _AUTH_POSITIVE_WORD_RE.search(norm) is not None:
                return opt
        neg_spon_matches = [
            (opt, norm)
            for opt, norm in safe
            if _NEGATIVE_SPONSORSHIP_PHRASE_RE.search(norm) is not None
        ]
        if neg_spon_matches:
            if len(neg_spon_matches) == 1:
                return neg_spon_matches[0][0]
            local_pos = [
                opt
                for opt, norm in neg_spon_matches
                if bool(_extract_hubs(norm, expand_bay_area=False) & _LOCAL_PREFERRED_HUBS)
                and re.search(
                    r"\bnot\s+(?:currently\s+)?(?:in|based\s+in|located\s+in)\b",
                    norm,
                )
                is None
            ]
            if local_pos:
                return local_pos[0]
            return neg_spon_matches[0][0]
        if any(_is_affirming_sponsorship(norm) for _, norm in cleaned):
            delegated = pick_sponsorship_option(options, requires_sponsorship=False)
            if delegated is not None:
                delegated_norm = _norm(delegated)
                if (
                    _AUTH_NEGATIVE_PHRASE_RE.search(delegated_norm) is None
                    and _NEGATIVE_SPONSORSHIP_PHRASE_RE.search(delegated_norm) is not None
                ):
                    return delegated
        return None

    if (
        any(_is_affirming_sponsorship(norm) for _, norm in cleaned)
        and all(
            _is_affirming_sponsorship(norm)
            or _NEGATIVE_SPONSORSHIP_PHRASE_RE.search(norm) is not None
            for _, norm in cleaned
        )
    ):
        return pick_sponsorship_option(options, requires_sponsorship=True)

    safe_no = [
        (opt, norm)
        for opt, norm in cleaned
        if not _SPONSORSHIP_AFFIRMATIVE_START_RE.search(norm)
        and "without sponsorship" not in norm
    ]
    for opt, norm in safe_no:
        if _strip_edge(norm) == "no":
            return opt
    for opt, norm in safe_no:
        if _AUTH_NEGATIVE_PHRASE_RE.search(norm) is not None:
            return opt
    for opt, norm in safe_no:
        if re.match(r"^no(?:\s*[,.\-:—]|\s|$)", norm) is not None:
            return opt
    return None


def pick_us_citizen_option(options: list[str], us_citizen: bool) -> str | None:
    """Select the unambiguous U.S. Citizen / U.S. Person option matching ``us_citizen``.

    When ``us_citizen`` is ``True``, prefers explicit U.S. Citizen options over
    broader U.S. Person / LPR options, and rejects any negated option (e.g.
    'No, I am not a US person') or sponsorship-requiring option.
    """
    cleaned = [(opt, _norm(opt)) for opt in options if opt.strip()]
    if not cleaned:
        return None

    if us_citizen:
        safe = [
            (opt, norm)
            for opt, norm in cleaned
            if not _AUTH_NEGATIVE_START_RE.search(norm)
            and _CITIZEN_NEGATIVE_PHRASE_RE.search(norm) is None
            and not _is_affirming_sponsorship(norm)
        ]
        for opt, norm in safe:
            if _CITIZEN_EXACT_POSITIVE_RE.search(norm) is not None and "permanent resident" not in norm and "green card" not in norm:
                return opt
        for opt, norm in safe:
            if _CITIZEN_EXACT_POSITIVE_RE.search(norm) is not None:
                return opt
        for opt, norm in safe:
            if _CITIZEN_BROAD_POSITIVE_RE.search(norm) is not None:
                return opt
        for opt, norm in safe:
            if _strip_edge(norm) == "yes":
                return opt
        for opt, norm in safe:
            if re.match(r"^yes(?:\s*[,.\-:—]|\s|$)", norm) is not None:
                return opt
        return None

    safe_no = [
        (opt, norm)
        for opt, norm in cleaned
        if not _SPONSORSHIP_AFFIRMATIVE_START_RE.search(norm)
        and (
            _CITIZEN_NEGATIVE_PHRASE_RE.search(norm) is not None
            or _strip_edge(norm) == "no"
            or re.match(r"^no(?:\s*[,.\-:—]|\s|$)", norm) is not None
        )
    ]
    for opt, norm in safe_no:
        if _strip_edge(norm) == "no":
            return opt
    for opt, norm in safe_no:
        if _CITIZEN_NEGATIVE_PHRASE_RE.search(norm) is not None:
            return opt
    for opt, norm in safe_no:
        if re.match(r"^no(?:\s*[,.\-:—]|\s|$)", norm) is not None:
            return opt
    return None


def classify_text_location_question(label: str) -> TextLocationKind:
    """Classify a non-boolean location input prompt by expected value type."""
    text = _norm(label)
    if not text:
        return "none"
    if classify_work_auth_question(text) != "other":
        return "none"
    if _PASSPORT_OR_CITIZENSHIP_RE.search(text) is not None:
        return "none"
    if _POSTAL_CODE_RE.search(text) is not None:
        return "postal_code"

    has_city = _CITY_WORD_RE.search(text) is not None
    has_state = _STATE_WORD_RE.search(text) is not None and "united states" not in text
    if has_city and has_state:
        return "city_state"
    if (
        not has_city
        and _COUNTRY_PROMPT_RE.search(text) is not None
        and "country code" not in text
        and re.search(r"\bcountry\s+where\s+(?:the|this)\s+job\b", text) is None
    ):
        return "country"
    if _CITY_STATE_PHRASE_RE.search(text) is not None:
        return "city_state"
    if has_city:
        return "city"
    if _STATE_PROMPT_RE.search(text) is not None and "united states" not in text:
        return "state"
    return "none"


def is_location_text_prompt(label: str) -> bool:
    """Return True when ``label`` asks for a location value rather than Yes/No."""
    if classify_text_location_question(label) != "none":
        return True
    return _LOCATION_TEXT_EXTRA_RE.search(_norm(label)) is not None


def _extract_hubs(text: str, *, expand_bay_area: bool) -> set[str]:
    hubs: set[str] = set()
    for hub, patterns in _HUB_REGEXES.items():
        if any(p.search(text) is not None for p in patterns):
            hubs.add(hub)
    if expand_bay_area and _BAY_AREA_PHRASE_RE.search(text) is not None:
        hubs.update(_BAY_AREA_HUBS)
    return hubs


def _clean_city_token(raw: str, *, exclude_states: bool = False) -> str | None:
    token = _LEADING_MODE_PREFIX_RE.sub("", raw.strip().lower()).strip()
    token = token.strip(_PUNCT_STRIP_CHARS)
    if not token or token in _NOISE_CITY_TOKENS or token == "remote":
        return None
    if exclude_states and token in _US_STATE_NAMES:
        return None
    if len(token) >= 3:
        return token
    return None


def _extract_segment_cities(job_location: str) -> set[str]:
    cities: set[str] = set()
    for seg in _MULTI_LOC_SPLIT_RE.split(job_location):
        for inner in _PAREN_GROUP_RE.findall(seg):
            for piece in _INNER_CITY_SPLIT_RE.split(inner):
                cleaned = _clean_city_token(piece, exclude_states=True)
                if cleaned is not None:
                    cities.add(cleaned)
        outer = _PAREN_GROUP_RE.sub(" ", seg)
        for alt in re.split(r"\bor\b", outer, flags=re.IGNORECASE):
            cleaned = _clean_city_token(alt.split(",")[0])
            if cleaned is not None:
                cities.add(cleaned)
    return cities


def select_job_locations(
    options: list[str],
    job_location: str,
    candidate_city: str = "San Jose",
    willing_to_relocate: bool = True,
) -> list[str]:
    """Intersect ATS location options with the job's actual open locations.

    Prefers the candidate's own city, then Bay Area / Remote when open on the
    job; only falls back to non-local job hubs when ``willing_to_relocate`` is
    ``True``. Returns ``[]`` if no option matches or ``job_location`` is empty.
    """
    loc_text = job_location.strip()
    if not loc_text or not options:
        return []

    job_hubs = _extract_hubs(loc_text, expand_bay_area=True)
    job_cities = _extract_segment_cities(loc_text)
    candidate_hubs = _extract_hubs(candidate_city, expand_bay_area=False)
    candidate_city_norm = _norm(candidate_city)

    candidate_matches: list[str] = []
    local_matches: list[str] = []
    relocate_matches: list[str] = []

    for opt in options:
        opt_clean = opt.strip()
        if not opt_clean:
            continue
        opt_hubs = _extract_hubs(opt_clean, expand_bay_area=False)
        opt_norm = _norm(opt_clean)

        matched_hubs = opt_hubs & job_hubs
        matched_city = any(_token_re(city).search(opt_clean) is not None for city in job_cities)
        if not matched_hubs and not matched_city:
            continue

        is_candidate_city = bool(matched_hubs & candidate_hubs) or (
            bool(candidate_city_norm)
            and _token_re(candidate_city_norm).search(opt_norm) is not None
        )
        is_local = is_candidate_city or bool(matched_hubs & _LOCAL_PREFERRED_HUBS)

        if is_candidate_city:
            candidate_matches.append(opt)
        elif is_local:
            local_matches.append(opt)
        else:
            relocate_matches.append(opt)

    preferred = candidate_matches + local_matches
    if preferred:
        return preferred
    if willing_to_relocate:
        return relocate_matches
    return []


def _pick_decline_option(options: list[str]) -> str | None:
    for opt in options:
        if _DECLINE_PHRASE_RE.search(_norm(opt)) is not None:
            return opt
    return None


def _pick_gender_option(options: list[str], pref: str) -> str | None:
    if not pref:
        return _pick_decline_option(options)
    pref_l = _norm(pref)
    for opt in options:
        if _strip_edge(opt) == pref_l:
            return opt

    alias_map: dict[str, tuple[str, ...]] = {
        "male": ("male", "man"),
        "female": ("female", "woman"),
        "non-binary": ("non-binary", "nonbinary"),
        "nonbinary": ("non-binary", "nonbinary"),
    }
    aliases = alias_map.get(pref_l, (pref_l,))
    for alias in aliases:
        pat = _token_re(alias)
        for opt in options:
            opt_n = _norm(opt)
            if pat.search(opt_n) is not None:
                if alias == "male" and "female" in opt_n:
                    continue
                if alias == "man" and "woman" in opt_n:
                    continue
                return opt
    return _pick_decline_option(options)


def _pick_race_option(options: list[str], pref: str) -> str | None:
    if not pref:
        return _pick_decline_option(options)
    pref_l = _norm(pref)
    for opt in options:
        if _strip_edge(opt) == pref_l:
            return opt

    prefix_re = re.compile(rf"^{re.escape(pref_l)}(?:\s*[:(/\-]|\s|$)", re.IGNORECASE)
    for opt in options:
        opt_n = _norm(opt)
        if prefix_re.search(opt_n) is not None and f"not {pref_l}" not in opt_n and f"non-{pref_l}" not in opt_n:
            return opt

    word_re = _token_re(pref_l)
    for opt in options:
        opt_n = _norm(opt)
        if (
            word_re.search(opt_n) is not None
            and f"not {pref_l}" not in opt_n
            and f"non-{pref_l}" not in opt_n
        ):
            return opt
    return _pick_decline_option(options)


def _pick_veteran_option(options: list[str], pref: str) -> str | None:
    if not pref:
        return _pick_decline_option(options)
    pref_l = _norm(pref)
    for opt in options:
        if _strip_edge(opt) == pref_l:
            return opt

    wants_not_protected = "not a protected veteran" in pref_l or pref_l == "no"
    if wants_not_protected:
        for opt in options:
            opt_n = _norm(opt)
            if (
                "not a protected veteran" in opt_n
                and "non-protected" not in opt_n
                and "identify as" not in opt_n
            ):
                return opt
        for opt in options:
            if _strip_edge(opt) == "no":
                return opt
        return _pick_decline_option(options)

    return _pick_decline_option(options)


def _pick_disability_option(options: list[str], pref: str) -> str | None:
    if not pref:
        return _pick_decline_option(options)
    pref_l = _norm(pref)
    for opt in options:
        if _strip_edge(opt) == pref_l:
            return opt

    wants_no = (
        pref_l == "no"
        or pref_l.startswith("no,")
        or "do not have a disability" in pref_l
        or "don't have a disability" in pref_l
        or "don’t have a disability" in pref_l
    )
    if wants_no:
        for opt in options:
            opt_n = _norm(opt)
            if (
                "do not have a disability" in opt_n
                or "don't have a disability" in opt_n
                or "don’t have a disability" in opt_n
                or "no disability" in opt_n
                or "not have a disability" in opt_n
            ):
                return opt
        for opt in options:
            if _strip_edge(opt) == "no":
                return opt
        return _pick_decline_option(options)

    return _pick_decline_option(options)


def pick_eeo_option(
    field_kind: EeoFieldKind,
    options: list[str],
    eeo_profile: dict[str, Any],
) -> str | None:
    """Select an EEO option strictly grounded in ``eeo_profile`` or decline.

    Raises ``ValueError`` for an unrecognized ``field_kind``.
    """
    if field_kind not in _VALID_EEO_KINDS:
        raise ValueError(f"unexpected EEO field_kind: {field_kind!r}")
    if not options:
        return None
    if field_kind == "unprofiled":
        return _pick_decline_option(options)

    raw_pref = eeo_profile.get(field_kind)
    pref = raw_pref.strip() if isinstance(raw_pref, str) else ""

    if field_kind == "gender":
        return _pick_gender_option(options, pref)
    if field_kind == "race_ethnicity":
        return _pick_race_option(options, pref)
    if field_kind == "veteran_status":
        return _pick_veteran_option(options, pref)
    if field_kind == "disability_status":
        return _pick_disability_option(options, pref)
    raise ValueError(f"unexpected EEO field_kind: {field_kind!r}")


def _lookup_nonempty(answers: dict[str, Any], section: str, key: str) -> str | None:
    sec = answers.get(section)
    if not isinstance(sec, dict):
        return None
    val = sec.get(key)
    if isinstance(val, str) and val.strip():
        return val.strip()
    if val is not None and not isinstance(val, str):
        return str(val)
    return None


def detect_unprofiled_or_legal_blocker(
    label: str,
    required: bool,
    answers: dict[str, Any],
) -> str | None:
    """Return an explicit blocker reason when a field must never be guessed.

    Normal privacy-policy / GDPR acknowledgements return ``None``.
    """
    text = _norm(label)
    if not text:
        return None

    for pattern, config_key, reason in _LEGAL_BLOCKERS:
        if pattern.search(text) is not None:
            configured = _lookup_nonempty(answers, "legal", config_key) or _lookup_nonempty(
                answers, "disclosures", config_key
            )
            if configured is None:
                return reason

    if _PASSPORT_OR_CITIZENSHIP_RE.search(text) is not None:
        has_citizenship = any(
            _lookup_nonempty(answers, sec, key) is not None
            for sec, key in (
                ("identity", "passport_country"),
                ("identity", "citizenship"),
                ("work_authorization", "us_citizen"),
                ("work_authorization", "passport_country"),
                ("work_authorization", "citizenship"),
            )
        )
        if not has_citizenship:
            return "missing_profile_field: passport_country / citizenship is not configured in profile/application_answers.yaml"

    if (
        classify_work_auth_question(text) == "other"
        and _HISTORY_DATE_PART_RE.match(text) is None
        and _RELOCATION_START_DATE_CONTEXT_RE.search(text) is None
        and _START_DATE_RE.search(text) is not None
    ):
        if _lookup_nonempty(answers, "employment", "earliest_start_date") is None:
            return "missing_profile_field: earliest_start_date is null in profile/application_answers.yaml"

    if required and _POSTAL_CODE_RE.search(text) is not None:
        if _lookup_nonempty(answers, "identity", "postal_code") is None:
            return "missing_profile_field: postal_code is null in profile/application_answers.yaml"

    return None


def verify_ashby_confirmation(dom_state: AshbyDomState | dict[str, Any]) -> tuple[bool, str]:
    """Confirm an Ashby submission strictly from dedicated confirmation DOM nodes.

    Rejects submissions if a spinner is active, validation errors exist, or
    both the application form and submit button remain visible. Never inspects
    arbitrary body/JD text.
    """
    has_active_spinner = bool(dom_state["has_active_spinner"])
    has_submit_button_visible = bool(dom_state["has_submit_button_visible"])
    form_still_present = bool(dom_state["form_still_present"])
    raw_errors = dom_state["validation_errors"]
    confirmation_container_text = str(dom_state["confirmation_container_text"])
    heading_texts = [str(h) for h in dom_state["heading_texts"]]

    if has_active_spinner:
        return (False, "submit spinner is still active")

    non_empty_errors = [str(err).strip() for err in raw_errors if str(err).strip()]
    if non_empty_errors:
        return (False, f"validation errors present: {'; '.join(non_empty_errors)}")

    if form_still_present and has_submit_button_visible:
        return (False, "application form and submit button are still visible")

    candidates = [confirmation_container_text, *heading_texts]
    for candidate in candidates:
        norm_candidate = _norm(candidate)
        if not norm_candidate:
            continue
        for phrase in _CONFIRMATION_PHRASES:
            if phrase in norm_candidate:
                return (True, candidate.strip())

    # Dedicated Ashby green Success confirmation banner (custom per-company copy)
    # ONLY accepted when spinner is gone, no validation errors, AND both form & submit button are gone.
    if not form_still_present and not has_submit_button_visible:
        norm_container = _norm(confirmation_container_text)
        has_success_heading = any(_strip_edge(h) == "success" for h in heading_texts)
        if norm_container and (
            norm_container.startswith("success ")
            or norm_container == "success"
            or has_success_heading
        ):
            return (True, confirmation_container_text.strip())

    return (False, "no dedicated confirmation container or heading matched")
