"""Deterministic Resume Auto-Distiller and Custom Job Board HTML Extractor.

Analyzes a candidate's canonical `ExperienceBank` (plus an optional seed job
title/description) to produce strict `DistilledFilters` aligned with the
PostgreSQL `targeting_filters` schema, and extracts job listings from arbitrary
non-standard company career pages via JSON-LD `JobPosting` or semantic career
anchor heuristics.
"""

from __future__ import annotations

from datetime import date
import json
import re
from typing import Any, Literal
from urllib.parse import parse_qs, urljoin, urlparse

from bs4 import BeautifulSoup, Tag
from pydantic import Field

from jobswarm.models import ExperienceBank, StrictModel, TargetingPolicy

SeniorityLevel = Literal["entry", "mid", "senior", "staff"]
FilterSource = Literal["manual", "yaml_seed", "resume_auto"]


class DistilledFilters(StrictModel):
    """Strict distilled targeting profile aligned with Postgres `targeting_filters`."""

    include_titles: list[str]
    exclude_titles: list[str]
    preferred_locations: list[str]
    exclude_locations: list[str]
    allow_remote: bool
    company_blocklist: list[str]
    priority_companies: list[str]
    must_have_keywords: list[str]
    nice_to_have_keywords: list[str]
    min_triage_score: float = Field(ge=0.0, le=10.0)
    rationale: str
    inferred_seniority: SeniorityLevel
    core_domains: list[str]

    def to_filter_payload(
        self,
        *,
        name: str = "default",
        source: FilterSource = "resume_auto",
        seed_role_text: str | None = None,
        current_policy: TargetingPolicy | None = None,
    ) -> dict[str, Any]:
        """Build a full payload matching the Postgres `targeting_filters` columns."""
        thresholds = current_policy.thresholds if current_policy is not None else None
        submit_mode = (
            current_policy.submit_policy.default_mode
            if current_policy is not None
            else "stage"
        )
        return {
            "name": name,
            "is_active": True,
            "include_titles": list(self.include_titles),
            "exclude_titles": list(self.exclude_titles),
            "preferred_locations": list(self.preferred_locations),
            "exclude_locations": list(self.exclude_locations),
            "allow_remote": self.allow_remote,
            "company_blocklist": list(self.company_blocklist),
            "priority_companies": list(self.priority_companies),
            "must_have_keywords": list(self.must_have_keywords),
            "nice_to_have_keywords": list(self.nice_to_have_keywords),
            "min_triage_score": self.min_triage_score,
            "reapply_cooldown_days": thresholds.reapply_cooldown_days if thresholds else 90,
            "max_applications_per_company": thresholds.max_applications_per_company if thresholds else 3,
            "min_host_delay_seconds": thresholds.min_host_delay_seconds if thresholds else 1.5,
            "submit_default_mode": submit_mode,
            "source": source,
            "seed_role_text": seed_role_text,
        }


_MONTHS: dict[str, int] = {
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3,
    "apr": 4, "april": 4, "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7,
    "aug": 8, "august": 8, "sep": 9, "sept": 9, "september": 9,
    "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
}

_DATE_TOKEN_RE = re.compile(
    r"(?P<month>[A-Za-z]{3,9})?\s*(?P<year>(?:19|20)\d{2})|(?P<present>present|current|now)",
    re.IGNORECASE,
)


def _dedupe_preserve(items: list[str], *, lower_key: bool = True) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for raw in items:
        clean = raw.strip()
        if not clean:
            continue
        key = clean.lower() if lower_key else clean
        if key not in seen:
            seen.add(key)
            out.append(clean)
    return out


def _contains_token(text: str, token: str) -> bool:
    clean = token.strip()
    if not clean:
        return False
    return re.search(rf"(?<!\w){re.escape(clean)}(?!\w)", text, re.IGNORECASE) is not None


def _parse_date_range(dates_str: str) -> tuple[int | None, int | None, bool]:
    """Parse a resume date range into (start_ym, end_ym, is_present) as year*12 + month."""
    matches = list(_DATE_TOKEN_RE.finditer(dates_str))
    if not matches:
        return None, None, False

    parsed: list[tuple[int | None, bool]] = []
    for m in matches:
        if m.group("present"):
            parsed.append((None, True))
        else:
            year = int(m.group("year"))
            month_raw = (m.group("month") or "").lower()
            month = _MONTHS.get(month_raw, 6)
            parsed.append((year * 12 + month, False))

    start_ym = parsed[0][0]
    if len(parsed) == 1:
        return start_ym, start_ym, parsed[0][1]
    end_ym, is_present = parsed[-1]
    return start_ym, end_ym, is_present


def _compute_experience_months_and_blocklist(
    bank: ExperienceBank,
) -> tuple[float, list[str]]:
    """Compute merged YoE (in years) and automatically blocklist current/recent employers."""
    today_ym = date.today().year * 12 + date.today().month
    parsed_roles: list[tuple[str, int | None, int | None, bool]] = []
    max_explicit_ym = today_ym

    for exp in bank.experience:
        start_ym, end_ym, is_present = _parse_date_range(exp.dates)
        for ym in (start_ym, end_ym):
            if ym is not None and ym > max_explicit_ym:
                max_explicit_ym = ym
        parsed_roles.append((exp.company.strip().lower(), start_ym, end_ym, is_present))

    reference_now_ym = max(today_ym, max_explicit_ym)

    intervals: list[tuple[int, int]] = []
    active_starts: list[int] = []
    blocklist: list[str] = []

    for company_l, start_ym, end_ym, is_present in parsed_roles:
        if is_present:
            blocklist.append(company_l)
            if start_ym is not None:
                active_starts.append(start_ym)
                intervals.append((start_ym, max(start_ym + 1, reference_now_ym)))
        elif start_ym is not None and end_ym is not None:
            intervals.append((start_ym, max(start_ym + 1, end_ym)))

    # Also blocklist any immediately prior employer that ended within 6 months
    # of a current role's start date (or within 6 months of reference_now_ym).
    recent_anchor = min(active_starts) if active_starts else reference_now_ym
    for company_l, _start_ym, end_ym, is_present in parsed_roles:
        if not is_present and end_ym is not None:
            months_before_anchor = recent_anchor - end_ym
            if -6 <= months_before_anchor <= 6:
                blocklist.append(company_l)

    if not intervals:
        return 0.0, _dedupe_preserve(blocklist)

    intervals.sort()
    merged: list[tuple[int, int]] = [intervals[0]]
    for start, end in intervals[1:]:
        prev_s, prev_e = merged[-1]
        if start <= prev_e:
            merged[-1] = (prev_s, max(prev_e, end))
        else:
            merged.append((start, end))

    total_months = sum(end - start for start, end in merged)
    return round(total_months / 12.0, 2), _dedupe_preserve(blocklist)


_DOMAIN_RULES: dict[str, tuple[str, ...]] = {
    "distributed-systems": (
        "distributed", "distributed-systems", "microservices", "grpc", "protobuf",
        "outbox", "circuit-breakers", "circuit breakers", "concurrency", "high-volume",
        "throughput", "pub/sub", "kafka", "data-consistency", "reliability",
    ),
    "workflow-orchestration": (
        "temporal", "workflow-orchestration", "orchestration", "workflows", "xstate",
        "state-machine", "scheduling", "durable execution", "replay gates",
    ),
    "multi-tenant-postgres": (
        "postgresql", "postgres", "rls", "multi-tenancy", "multi-tenant",
        "bitemporal", "kms", "cmek", "row-level security",
    ),
    "ai-llm-evals": (
        "llm evals", "llm-evals", "ci-evals", "evals", "ai-systems", "ml-pipeline",
        "clinical decision-model", "vertex ai", "mcp", "pytorch", "tensorflow",
        "wav2vec", "bert", "nlp", "llm", "ai agents",
    ),
    "full-stack-systems": (
        "full stack", "full-stack", "next.js", "nextjs", "react", "typescript",
        "node.js", "fastify", "graphql", "component-library", "rest apis",
    ),
    "browser-automation": (
        "playwright", "browser-automation", "browser automation", "chrome",
        "crawlers", "scraping", "headless",
    ),
    "billing-fintech": (
        "billing", "checkout", "payments", "banking", "fintech",
        "cel", "rulegraph", "fca", "ledger", "ecommerce",
    ),
    "healthcare-ehr": (
        "hipaa", "ehr", "clinical", "phi", "healthcare", "biotech", "de-id", "fhir",
    ),
    "cloud-infra": (
        "gcp", "aws", "terraform", "kubernetes", "docker", "gke", "cloud run", "lambda", "infrastructure",
    ),
    "mobile-native": (
        "swift", "swiftui", "uikit", "jetpack compose", "ios app", "android app", "xcode",
    ),
    "embedded-hardware": (
        "firmware", "fpga", "asic", "verilog", "rtos", "embedded c", "pcb",
    ),
}

_CANONICAL_TECH_VOCAB: dict[str, str] = {
    "typescript": "TypeScript", "go": "Go", "golang": "Go", "python": "Python",
    "rust": "Rust", "sql": "SQL", "javascript": "JavaScript", "java": "Java",
    "c#": "C#", "c++": "C++", "kotlin": "Kotlin", "postgresql": "PostgreSQL",
    "postgres": "PostgreSQL", "rls": "PostgreSQL RLS", "temporal": "Temporal",
    "grpc": "gRPC", "protobuf": "Protobuf",
    "distributed systems": "Distributed Systems", "distributed-systems": "Distributed Systems",
    "microservices": "Microservices",
    "workflow orchestration": "Workflow Orchestration", "workflow-orchestration": "Workflow Orchestration",
    "durable execution": "Durable Execution", "event-driven": "Event-Driven Architecture",
    "outbox": "Transactional Outbox", "circuit breaker": "Circuit Breakers",
    "circuit breakers": "Circuit Breakers", "circuit-breakers": "Circuit Breakers",
    "multi-tenancy": "Multi-Tenancy", "multi-tenant": "Multi-Tenancy",
    "bitemporal": "Bitemporal Data Modeling", "gcp": "GCP", "aws": "AWS",
    "terraform": "Terraform", "kubernetes": "Kubernetes", "k8s": "Kubernetes",
    "docker": "Docker", "redis": "Redis", "kafka": "Kafka", "pub/sub": "Pub/Sub",
    "cloud kms": "Cloud KMS", "cmek": "CMEK", "cloud run": "Cloud Run", "gke": "GKE",
    "lambda": "AWS Lambda", "dynamodb": "DynamoDB", "redshift": "Redshift",
    "node.js": "Node.js", "fastify": "Fastify", "next.js": "Next.js", "nextjs": "Next.js",
    "react": "React", "react native": "React Native", "graphql": "GraphQL",
    "rest apis": "REST APIs", "playwright": "Playwright", "xstate": "XState",
    "browser automation": "Browser Automation", "browser-automation": "Browser Automation",
    "llm evals": "LLM Evals", "llm-evals": "LLM Evals",
    "ci evals": "CI Evals", "ci-evals": "CI Evals", "evals": "AI Evals",
    "vertex ai": "Vertex AI", "mcp": "MCP", "pytorch": "PyTorch",
    "tensorflow": "TensorFlow", "nlp": "NLP", "rag": "RAG", "ai agents": "AI Agents",
    "llm": "LLMs", "hipaa": "HIPAA", "ehr": "EHR Integrations", "fhir": "FHIR",
    "billing": "Billing Systems", "payments": "Payments", "fintech": "Fintech",
    "cel": "CEL", "observability": "Observability", "opentelemetry": "OpenTelemetry",
    "prometheus": "Prometheus", "clickhouse": "ClickHouse", "snowflake": "Snowflake",
    "spark": "Spark",
}

_METRO_CLUSTERS: dict[str, list[str]] = {
    "bay_area": [
        "san jose", "san francisco", "sf", "bay area", "mountain view",
        "palo alto", "sunnyvale", "menlo park", "santa clara", "redwood city", "california",
    ],
    "seattle": ["seattle", "sea", "bellevue"], "los_angeles": ["los angeles"],
    "new_york": ["new york", "nyc"], "austin": ["austin"],
    "boston": ["boston"], "chicago": ["chicago"], "denver": ["denver"],
}

_CITY_TO_METRO: dict[str, str] = {
    "san jose": "bay_area", "san francisco": "bay_area", "sf": "bay_area",
    "bay area": "bay_area", "mountain view": "bay_area", "palo alto": "bay_area",
    "sunnyvale": "bay_area", "menlo park": "bay_area", "santa clara": "bay_area",
    "redwood city": "bay_area", "oakland": "bay_area", "berkeley": "bay_area",
    "seattle": "seattle", "bellevue": "seattle", "redmond": "seattle",
    "los angeles": "los_angeles", "rowland heights": "los_angeles",
    "santa monica": "los_angeles", "culver city": "los_angeles",
    "new york": "new_york", "nyc": "new_york", "manhattan": "new_york", "brooklyn": "new_york",
    "austin": "austin", "boston": "boston", "cambridge": "boston",
    "chicago": "chicago", "denver": "denver",
}

_US_STATE_CODES = {
    "al", "ak", "az", "ar", "ca", "co", "ct", "de", "fl", "ga",
    "hi", "id", "il", "in", "ia", "ks", "ky", "la", "me", "md",
    "ma", "mi", "mn", "ms", "mo", "mt", "ne", "nv", "nh", "nj",
    "nm", "ny", "nc", "nd", "oh", "ok", "or", "pa", "ri", "sc",
    "sd", "tn", "tx", "ut", "vt", "va", "wa", "wv", "wi", "wy", "dc",
}

_DEFAULT_US_EXCLUDE_LOCATIONS = [
    "uk only", "eu only", "europe only", "india only", "canada only", "emea", "apac",
    "europe", "brazil", "poland", "spain", "greece", "canada", "uk", "india",
    "germany", "france", "australia", "japan", "singapore", "denmark",
    "london", "dublin", "berlin", "toronto", "bangalore", "sydney", "tokyo",
]

_DOMAIN_PRIORITY_COMPANIES: dict[str, list[str]] = {
    "distributed-systems": ["cloudflare", "databricks", "stripe", "coinbase", "discord"],
    "workflow-orchestration": ["temporal", "stripe", "airbnb", "databricks"],
    "ai-llm-evals": ["anthropic", "openai", "scale ai", "perplexity"],
    "full-stack-systems": ["figma", "linear", "vercel", "notion"],
    "billing-fintech": ["stripe", "plaid", "ramp", "kalshi", "coinbase"],
    "healthcare-ehr": ["commure", "headway", "ambience healthcare", "hinge health"],
}


def _expand_skill_tokens(raw_skill: str) -> list[str]:
    """Split composite skills like 'GCP (GKE, Cloud Run, Cloud KMS)' into tokens."""
    tokens: list[str] = []
    outer = re.sub(r"\([^)]*\)", "", raw_skill).strip()
    if outer:
        for part in re.split(r"[/,]+", outer):
            p = part.strip()
            if p:
                tokens.append(p)
    for inner in re.findall(r"\(([^)]+)\)", raw_skill):
        for part in re.split(r"[/,]+", inner):
            p = part.strip()
            if p:
                tokens.append(p)
    return tokens


def _canonicalize_keyword(raw: str) -> str:
    clean = raw.strip()
    if not clean:
        return ""
    return _CANONICAL_TECH_VOCAB.get(clean.lower(), clean)


def _infer_seniority(bank: ExperienceBank, yoe: float) -> tuple[SeniorityLevel, bool]:
    """Return (inferred_seniority, include_staff_titles)."""
    roles_lower = [exp.role.lower() for exp in bank.experience]
    has_staff_or_principal = any(
        _contains_token(r, kw) for r in roles_lower for kw in ("staff", "principal", "distinguished")
    )
    has_cto_or_founding = any(
        _contains_token(r, kw)
        for r in roles_lower
        for kw in ("cto", "co-founder", "founder", "founding", "chief technology")
    )
    has_senior_or_lead = any(
        _contains_token(r, kw) for r in roles_lower for kw in ("senior", "sr", "lead")
    )

    if has_staff_or_principal or yoe >= 7.0:
        return "staff", False
    if has_cto_or_founding or has_senior_or_lead or yoe >= 3.0:
        return "senior", False
    if yoe >= 1.5:
        return "mid", False
    return "entry", False


def _detect_core_domains(
    bank: ExperienceBank,
    seed_corpus: str,
) -> list[str]:
    """Detect and rank core engineering domains grounded in experience bullets & tech stacks."""
    exp_texts: list[str] = []
    for exp in bank.experience:
        exp_texts.append(exp.role)
        exp_texts.extend(exp.tech_stack)
        for b in exp.bullets:
            exp_texts.append(b.text)
            exp_texts.extend(b.tags)
    for proj in bank.projects:
        exp_texts.append(proj.title)
        exp_texts.extend(proj.tech_stack)
        for b in proj.bullets:
            exp_texts.append(b.text)
            exp_texts.extend(b.tags)

    exp_corpus = "\n".join(exp_texts)
    scores: list[tuple[int, int, str]] = []

    for idx, (domain, patterns) in enumerate(_DOMAIN_RULES.items()):
        exp_hits = sum(1 for pat in patterns if _contains_token(exp_corpus, pat))
        if exp_hits == 0:
            continue
        seed_hits = sum(1 for pat in patterns if seed_corpus and _contains_token(seed_corpus, pat))
        total_score = exp_hits + (seed_hits * 3)
        scores.append((total_score, -idx, domain))

    scores.sort(reverse=True)
    return [domain for _score, _neg_idx, domain in scores]


def _extract_bank_keywords(bank: ExperienceBank) -> tuple[dict[str, float], set[str]]:
    """Score verified technical keywords from experience_bank.yaml.

    Returns (keyword_display -> score, set_of_lowercase_verified_tokens).
    """
    scores: dict[str, float] = {}
    verified_lower: set[str] = set()

    def bump(raw_token: str, weight: float) -> None:
        canon = _canonicalize_keyword(raw_token)
        if not canon or len(canon) < 2:
            return
        if canon.lower() in {"git"}:
            return
        scores[canon] = scores.get(canon, 0.0) + weight
        verified_lower.add(canon.lower())
        verified_lower.add(raw_token.strip().lower())

    for idx, exp in enumerate(bank.experience):
        recency = 3.0 if idx == 0 else (2.0 if idx == 1 else 1.2)
        for tech in exp.tech_stack:
            for tok in _expand_skill_tokens(tech):
                bump(tok, recency * 2.0)

        exp_blob = "\n".join(
            [exp.role] + [b.text for b in exp.bullets] + [t for b in exp.bullets for t in b.tags]
        )
        for vocab_key, canon in _CANONICAL_TECH_VOCAB.items():
            if _contains_token(exp_blob, vocab_key):
                bump(canon, recency * 1.5)

    for proj in bank.projects:
        for tech in proj.tech_stack:
            for tok in _expand_skill_tokens(tech):
                bump(tok, 1.5)

    for _cat, skill_list in bank.skills.items():
        for skill in skill_list:
            for tok in _expand_skill_tokens(skill):
                bump(tok, 1.0)

    return scores, verified_lower


def _extract_seed_title(seed_title: str | None, seed_job_text: str | None) -> str | None:
    if seed_title and seed_title.strip():
        return _clean_title(seed_title)
    if not seed_job_text:
        return None
    for line in seed_job_text.splitlines()[:8]:
        stripped = line.strip()
        if not stripped:
            continue
        m = re.match(r"^(?:job\s+)?(?:title|role|position)\s*:\s*(.+)$", stripped, re.IGNORECASE)
        if m:
            return _clean_title(m.group(1))
        if 2 <= len(stripped.split()) <= 9 and any(
            _contains_token(stripped, kw)
            for kw in ("engineer", "developer", "architect", "scientist", "lead", "manager")
        ):
            return _clean_title(stripped)
    return None


def _clean_title(raw_title: str) -> str:
    # Strip trailing parenthetical location tags like "(San Francisco / Remote)"
    cleaned = re.sub(r"\s*\([^)]*(?:remote|us|usa|sf|nyc|ca|ny|wa|hybrid)[^)]*\)\s*$", "", raw_title, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*[-|–—]\s*(?:remote|san francisco|new york|seattle|united states|us).*$", "", cleaned, flags=re.IGNORECASE)
    return re.sub(r"\s+", " ", cleaned).strip()


def _seed_title_variants(title: str) -> list[str]:
    low = title.lower().strip()
    variants = [low]
    stripped_level = re.sub(
        r"^(?:senior|sr\.?|staff|principal|lead|founding)\s+",
        "",
        low,
    ).strip()
    if stripped_level and stripped_level != low:
        variants.append(f"senior {stripped_level}")
        if _contains_token(low, "staff"):
            variants.append(f"staff {stripped_level}")
        variants.append(stripped_level)
    elif low and not low.startswith(("senior ", "staff ")):
        variants.append(f"senior {low}")
    return _dedupe_preserve(variants)


def _extract_seed_keywords(seed_text: str) -> list[str]:
    """Extract high-signal technical & domain keywords from a seed job description."""
    found: list[str] = []
    for vocab_key, canon in _CANONICAL_TECH_VOCAB.items():
        if _contains_token(seed_text, vocab_key):
            found.append(canon)
    return _dedupe_preserve(found)


def _build_locations(
    bank: ExperienceBank,
    *,
    seed_corpus: str,
    current_policy: TargetingPolicy | None,
) -> tuple[list[str], list[str], bool]:
    preferred: list[str] = []
    us_detected = False

    candidate_locs = [bank.contact.location] + [exp.location for exp in bank.experience]
    for loc in candidate_locs:
        low = loc.lower()
        for city, metro in _CITY_TO_METRO.items():
            if _contains_token(low, city):
                preferred.extend(_METRO_CLUSTERS[metro])
                us_detected = True
        state_match = re.search(r",\s*([A-Za-z]{2})\b", loc)
        if state_match and state_match.group(1).lower() in _US_STATE_CODES:
            us_detected = True
        if _contains_token(low, "united states") or _contains_token(low, "usa"):
            us_detected = True

    # Include any US metro explicitly mentioned in the seed job text
    if seed_corpus:
        for city, metro in _CITY_TO_METRO.items():
            if _contains_token(seed_corpus, city):
                preferred.extend(_METRO_CLUSTERS[metro])
                us_detected = True

    if current_policy is not None:
        preferred.extend(current_policy.locations.preferred_cities)

    allow_remote = True
    if current_policy is not None and not current_policy.locations.allow_remote:
        allow_remote = bool(seed_corpus and _contains_token(seed_corpus, "remote"))

    if us_detected:
        if allow_remote:
            preferred.append("remote")
        preferred.extend(["united states", "us", "usa"])
        exclude_locations = list(_DEFAULT_US_EXCLUDE_LOCATIONS)
        if current_policy is not None:
            exclude_locations.extend(current_policy.locations.exclude_locations)
    else:
        raw_city = bank.contact.location.split(",")[0].strip().lower()
        if raw_city:
            preferred.append(raw_city)
        if allow_remote:
            preferred.append("remote")
        exclude_locations = (
            list(current_policy.locations.exclude_locations)
            if current_policy is not None
            else []
        )

    return (
        _dedupe_preserve([p.lower() for p in preferred]),
        _dedupe_preserve([e.lower() for e in exclude_locations]),
        allow_remote,
    )


def distill_filters_from_resume(
    bank: ExperienceBank,
    *,
    seed_job_text: str | None = None,
    seed_title: str | None = None,
    current_policy: TargetingPolicy | None = None,
) -> DistilledFilters:
    """Deterministically distill Postgres targeting filters from `ExperienceBank` (+ optional seed role)."""
    yoe, auto_blocklist = _compute_experience_months_and_blocklist(bank)
    seniority, _include_staff = _infer_seniority(bank, yoe)

    resolved_seed_title = _extract_seed_title(seed_title, seed_job_text)
    seed_corpus = "\n".join(p for p in (resolved_seed_title, seed_job_text) if p).strip()
    seed_requests_staff = bool(
        resolved_seed_title and _contains_token(resolved_seed_title, "staff")
    )

    core_domains = _detect_core_domains(bank, seed_corpus)
    domain_set = set(core_domains)

    # 1. Titles (include & exclude)
    include_titles: list[str] = []
    if resolved_seed_title:
        include_titles.extend(_seed_title_variants(resolved_seed_title))

    if seniority in ("senior", "staff"):
        include_titles.append("senior software engineer")
        if seed_requests_staff:
            include_titles.append("staff software engineer")
        if domain_set & {"distributed-systems", "workflow-orchestration", "multi-tenant-postgres"}:
            include_titles.extend([
                "senior engineer, backend", "senior backend", "senior distributed",
                "senior systems engineer", "backend engineer", "backend/api", "systems engineer",
            ])
        if "full-stack-systems" in domain_set:
            include_titles.extend([
                "senior full stack", "senior full-stack", "senior product engineer",
                "full stack engineer", "full-stack engineer", "fullstack", "product engineer",
            ])
        if domain_set & {"cloud-infra", "distributed-systems", "workflow-orchestration"}:
            include_titles.extend([
                "senior infrastructure", "senior platform", "infrastructure engineer", "platform engineer",
            ])
        if "ai-llm-evals" in domain_set:
            include_titles.extend([
                "senior ai engineer", "senior ml engineer", "ai engineer", "research engineer",
            ])
        include_titles.append("software engineer")
    elif seniority == "mid":
        include_titles.extend([
            "software engineer", "backend engineer", "full stack engineer",
            "full-stack engineer", "product engineer", "platform engineer",
        ])
    else:
        include_titles.extend([
            "software engineer", "junior software engineer",
            "new grad software engineer", "associate software engineer",
        ])

    exclude_titles: list[str] = [
        "sales", "recruiter", "marketing", "account executive", "customer success",
        "solutions architect", "field engineer", "forward deployed", "security analyst",
        "help desk", "qa manual", "test engineer", "business systems", "design systems",
    ]
    if seniority in ("mid", "senior", "staff"):
        exclude_titles.extend([
            "intern", "internship", "new grad", "university grad", "early career",
            "manager", "engineering manager", "director", "vp of", "vice president",
            "staff", "principal", "distinguished", "fellow", "senior staff", "sr. staff",
        ])
    if "mobile-native" not in domain_set:
        exclude_titles.extend(["ios", "android", "ios engineer", "android engineer"])
    if "embedded-hardware" not in domain_set:
        exclude_titles.extend(["embedded", "firmware", "hardware"])

    # Never exclude a title pattern explicitly requested by the user's seed role!
    if resolved_seed_title:
        exclude_titles = [
            ex for ex in exclude_titles if not _contains_token(resolved_seed_title, ex)
        ]

    include_titles = _dedupe_preserve([t.lower() for t in include_titles])
    exclude_titles = _dedupe_preserve([t.lower() for t in exclude_titles])

    # 2. Locations
    preferred_locations, exclude_locations, allow_remote = _build_locations(
        bank,
        seed_corpus=seed_corpus,
        current_policy=current_policy,
    )

    # 3. Companies (auto-block current/recent employers + merge existing policy)
    blocklist = list(auto_blocklist)
    if current_policy is not None:
        blocklist.extend(c.lower() for c in current_policy.companies.blocklist)
    company_blocklist = _dedupe_preserve([c.lower() for c in blocklist])
    blocked_set = set(company_blocklist)

    priority_raw: list[str] = []
    if current_policy is not None:
        priority_raw.extend(c.lower() for c in current_policy.companies.priority)
    else:
        for dom in core_domains:
            priority_raw.extend(_DOMAIN_PRIORITY_COMPANIES.get(dom, []))
    priority_companies = [
        c for c in _dedupe_preserve([p.lower() for p in priority_raw]) if c not in blocked_set
    ]

    # 4. Keywords (resume-ranked + seed intersection sharpening)
    kw_scores, verified_lower = _extract_bank_keywords(bank)
    ranked_resume_kws = [
        kw for kw, _score in sorted(kw_scores.items(), key=lambda kv: (-kv[1], kv[0].lower()))
    ]

    seed_kws = _extract_seed_keywords(seed_corpus) if seed_corpus else []
    intersection_kws = [k for k in seed_kws if k.lower() in verified_lower]
    seed_only_kws = [k for k in seed_kws if k.lower() not in verified_lower]

    must_have_raw = intersection_kws + ranked_resume_kws
    must_have_keywords = _dedupe_preserve(must_have_raw)[:12]
    must_have_lower = {k.lower() for k in must_have_keywords}

    nice_to_have_raw = [
        k for k in (seed_only_kws + ranked_resume_kws) if k.lower() not in must_have_lower
    ]
    nice_to_have_keywords = _dedupe_preserve(nice_to_have_raw)[:16]

    min_triage_score = (
        current_policy.thresholds.min_triage_score if current_policy is not None else 7.0
    )

    # 5. Concise rationale
    top_domains_str = ", ".join(core_domains[:5]) if core_domains else "general software engineering"
    blocked_str = ", ".join(company_blocklist) if company_blocklist else "none"
    rationale_parts = [
        f"Inferred {seniority}-level IC profile (~{yoe:.1f} YoE) anchored in {top_domains_str}.",
        f"Auto-blocklisted current/recent employers ({blocked_str}) and scoped locations around "
        f"{bank.contact.location}{' + US Remote' if allow_remote else ''}.",
    ]
    if resolved_seed_title or seed_job_text:
        seed_label = resolved_seed_title or "provided sample JD"
        if intersection_kws:
            rationale_parts.append(
                f"Sharpened titles and must-have keywords around '{seed_label}' "
                f"(resume intersection: {', '.join(intersection_kws[:6])})."
            )
        else:
            rationale_parts.append(f"Sharpened title filters around '{seed_label}'.")

    return DistilledFilters(
        include_titles=include_titles,
        exclude_titles=exclude_titles,
        preferred_locations=preferred_locations,
        exclude_locations=exclude_locations,
        allow_remote=allow_remote,
        company_blocklist=company_blocklist,
        priority_companies=priority_companies,
        must_have_keywords=must_have_keywords,
        nice_to_have_keywords=nice_to_have_keywords,
        min_triage_score=min_triage_score,
        rationale=" ".join(rationale_parts),
        inferred_seniority=seniority,
        core_domains=core_domains,
    )


_IGNORED_ANCHOR_TEXTS = {
    "careers", "jobs", "open roles", "open positions", "all jobs", "view all",
    "view all jobs", "see all jobs", "see open roles", "apply", "apply now",
    "learn more", "read more", "home", "about", "about us", "blog", "contact",
    "contact us", "privacy", "privacy policy", "terms", "terms of service",
    "cookies", "login", "log in", "sign in", "sign up", "back", "next", "previous",
}

_SOCIAL_HOSTS = {
    "twitter.com", "x.com", "facebook.com", "instagram.com",
    "youtube.com", "tiktok.com", "github.com", "linkedin.com",
}

_JOB_DETAIL_URL_RE = re.compile(
    r"(?:"
    r"/(?:jobs?|careers?|positions?|openings?|roles?|vacancies|opportunities|apply)/[^/?#]{2,}"
    r"|(?:greenhouse\.io|lever\.co|ashbyhq\.com|workable\.com|rippling\.com|smartrecruiters\.com|myworkdayjobs\.com)/.+/.+"
    r")",
    re.IGNORECASE,
)

_JOB_QUERY_KEYS = {"gh_jid", "jobid", "job_id", "posting_id", "req", "reqid"}

_ROLE_HINT_RE = re.compile(
    r"\b(?:engineer|developer|scientist|designer|manager|architect|analyst|lead|director|"
    r"specialist|researcher|devops|sre|product|security|data|staff|senior|founding|"
    r"frontend|backend|fullstack|full[- ]stack|infrastructure|platform|ml|ai)\b",
    re.IGNORECASE,
)

_CONTAINER_JOB_RE = re.compile(
    r"(?:job|posting|position|opening|role|vacancy|career-item|listing)",
    re.IGNORECASE,
)

_LOCATION_HINT_RE = re.compile(
    r"\b(?:remote|hybrid|on-?site|san francisco|san jose|new york|seattle|austin|boston|"
    r"chicago|los angeles|denver|london|berlin|toronto|united states|usa|us|california|"
    r"washington|texas|massachusetts|ny|ca|wa|tx|ma)\b",
    re.IGNORECASE,
)


def _format_jsonld_location(item: dict[str, Any]) -> str:
    parts: list[str] = []
    raw_locs = item.get("jobLocation")
    loc_items = raw_locs if isinstance(raw_locs, list) else ([raw_locs] if raw_locs else [])

    for loc in loc_items:
        if isinstance(loc, str) and loc.strip():
            parts.append(loc.strip())
        elif isinstance(loc, dict):
            addr = loc.get("address")
            if isinstance(addr, dict):
                city = str(addr.get("addressLocality") or "").strip()
                region = str(addr.get("addressRegion") or "").strip()
                country = addr.get("addressCountry")
                if isinstance(country, dict):
                    country_str = str(country.get("name") or "").strip()
                else:
                    country_str = str(country or "").strip()
                joined = ", ".join(p for p in (city, region, country_str) if p)
                if joined:
                    parts.append(joined)
                    continue
            elif isinstance(addr, str) and addr.strip():
                parts.append(addr.strip())
                continue
            name = str(loc.get("name") or "").strip()
            if name:
                parts.append(name)

    loc_type = str(item.get("jobLocationType") or "").strip().upper()
    if loc_type == "TELECOMMUTE" and not any("remote" in p.lower() for p in parts):
        parts.append("Remote")

    return "; ".join(_dedupe_preserve(parts))


def _walk_jsonld_job_postings(node: Any) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    if isinstance(node, list):
        for child in node:
            found.extend(_walk_jsonld_job_postings(child))
    elif isinstance(node, dict):
        raw_type = node.get("@type")
        types = raw_type if isinstance(raw_type, list) else [raw_type]
        if any(isinstance(t, str) and t.lower() == "jobposting" for t in types):
            found.append(node)
        if "@graph" in node:
            found.extend(_walk_jsonld_job_postings(node["@graph"]))
        for key in ("itemListElement", "mainEntity", "item"):
            if key in node:
                found.extend(_walk_jsonld_job_postings(node[key]))
    return found


def _extract_jsonld_jobs(soup: BeautifulSoup, board_url: str) -> list[dict[str, str]]:
    jobs: list[dict[str, str]] = []
    seen_keys: set[tuple[str, str]] = set()

    for script in soup.find_all("script", attrs={"type": re.compile(r"ld\+json", re.IGNORECASE)}):
        raw_text = script.string or script.get_text()
        if not raw_text or not raw_text.strip():
            continue
        try:
            payload = json.loads(raw_text)
        except json.JSONDecodeError:
            continue

        for posting in _walk_jsonld_job_postings(payload):
            title = str(posting.get("title") or posting.get("name") or "").strip()
            if not title:
                continue
            raw_url = str(posting.get("url") or posting.get("sameAs") or "").strip()
            resolved_url = urljoin(board_url, raw_url) if raw_url else board_url
            location = _format_jsonld_location(posting)
            key = (resolved_url.lower(), title.lower())
            if key not in seen_keys:
                seen_keys.add(key)
                jobs.append({"title": title, "url": resolved_url, "location": location})

    return jobs


def _is_in_job_container(tag: Tag) -> bool:
    for parent in [tag, *list(tag.parents)[:4]]:
        if not isinstance(parent, Tag):
            continue
        classes = " ".join(parent.get("class") or [])
        elem_id = str(parent.get("id") or "")
        data_attrs = " ".join(f"{k}={v}" for k, v in parent.attrs.items() if k.startswith("data-"))
        blob = f"{classes} {elem_id} {data_attrs}"
        if _CONTAINER_JOB_RE.search(blob):
            return True
    return False


def _extract_anchor_title_and_location(anchor: Tag) -> tuple[str, str]:
    location = str(anchor.get("data-location") or "").strip()
    loc_child = anchor.find(attrs={"class": re.compile(r"loc|city|office|region|place", re.IGNORECASE)})
    title_child = anchor.find(attrs={"class": re.compile(r"title|role|name|heading", re.IGNORECASE)})
    if loc_child and not location:
        location = " ".join(loc_child.get_text(" ", strip=True).split())
    if title_child:
        title = " ".join(title_child.get_text(" ", strip=True).split())
    else:
        raw_segments = [" ".join(s.split()) for s in anchor.stripped_strings if " ".join(s.split())]
        if loc_child and location and len(raw_segments) >= 2:
            raw_segments = [s for s in raw_segments if s != location]
        if len(raw_segments) >= 2 and not location and _LOCATION_HINT_RE.search(raw_segments[-1]):
            location, title = raw_segments[-1], raw_segments[0]
        else:
            title = " ".join(raw_segments)

    # Check immediate row container (li / tr / article / div) for sibling location
    if not location:
        row = anchor.find_parent(["li", "tr", "article", "div"])
        if row is not None:
            row_loc = row.find(attrs={"class": re.compile(r"loc|city|office|region|place", re.IGNORECASE)})
            if row_loc is not None and row_loc is not anchor:
                location = " ".join(row_loc.get_text(" ", strip=True).split())
            elif row.get("data-location"):
                location = str(row.get("data-location")).strip()
            else:
                for sib in row.find_all(["span", "small", "p", "td"], limit=6):
                    if sib is anchor or anchor in sib.parents or sib in anchor.parents:
                        continue
                    cand = " ".join(sib.get_text(" ", strip=True).split())
                    if cand and cand != title and len(cand) <= 80 and _LOCATION_HINT_RE.search(cand):
                        location = cand
                        break

    return title.strip(), location.strip()


def extract_custom_board_jobs(
    board_url: str,
    html_text: str,
    company: str,
) -> list[dict[str, str]]:
    """Extract candidate job listings (`title`, `url`, `location`) from arbitrary career page HTML.

    Prefers structured JSON-LD `JobPosting` schema when present, then falls back
    to deterministic semantic career anchor heuristics.
    """
    _ = company  # Retained in public contract for company-scoped callers
    if not html_text or not html_text.strip():
        return []
    soup = BeautifulSoup(html_text, "html.parser")
    jsonld_jobs = _extract_jsonld_jobs(soup, board_url)
    if jsonld_jobs:
        return jsonld_jobs
    for noise in soup(["script", "style", "noscript", "nav", "footer"]):
        noise.decompose()

    board_parsed = urlparse(board_url)
    jobs: list[dict[str, str]] = []
    seen_urls: set[str] = set()

    for anchor in soup.find_all("a", href=True):
        href = str(anchor["href"]).strip()
        if not href or href.startswith(("#", "javascript:", "mailto:", "tel:")):
            continue

        resolved = urljoin(board_url, href)
        parsed = urlparse(resolved)
        if parsed.scheme not in ("http", "https"):
            continue
        host = (parsed.hostname or "").lower().removeprefix("www.")
        if host in _SOCIAL_HOSTS:
            continue

        # Skip self-links back to the exact board index page
        if (
            parsed.netloc.lower() == board_parsed.netloc.lower()
            and parsed.path.rstrip("/") == board_parsed.path.rstrip("/")
            and not parsed.query
        ):
            continue

        title, location = _extract_anchor_title_and_location(anchor)
        query_keys = {k.lower() for k in parse_qs(parsed.query)}
        url_looks_like_job = bool(
            _JOB_DETAIL_URL_RE.search(resolved) or (query_keys & _JOB_QUERY_KEYS)
        )

        # Support cards like <div class="job-card"><h3>Senior SWE</h3><a href="/jobs/1">Apply Now</a></div>
        if title.lower() in {"apply", "apply now", "view role", "view job"} and url_looks_like_job:
            card = anchor.find_parent(["li", "tr", "article", "div"])
            if card is not None and len(card.find_all("a", href=True)) <= 2:
                heading = card.find(["h2", "h3", "h4"]) or card.find(
                    attrs={"class": re.compile(r"title|role|name|heading", re.IGNORECASE)}
                )
                if heading is not None:
                    title = " ".join(heading.get_text(" ", strip=True).split())

        if not title or len(title) < 4 or len(title) > 140:
            continue
        if title.lower() in _IGNORED_ANCHOR_TEXTS:
            continue

        title_looks_like_role = bool(_ROLE_HINT_RE.search(title)) and 2 <= len(title.split()) <= 14
        in_job_container = _is_in_job_container(anchor)

        if not (url_looks_like_job or (in_job_container and title_looks_like_role)):
            continue
        if url_looks_like_job and not title_looks_like_role and len(title.split()) < 2:
            continue

        url_key = resolved.rstrip("/").lower()
        if url_key in seen_urls:
            continue
        seen_urls.add(url_key)
        jobs.append({"title": title, "url": resolved, "location": location})

    return jobs
