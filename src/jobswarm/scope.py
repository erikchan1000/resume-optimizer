"""Deterministic scope & targeting gate (inspired by ARTEX intercept/target gate)."""

from __future__ import annotations

from functools import lru_cache
import re

from jobswarm.models import ScopeVerdict, TargetingPolicy

_MULTI_LOCATION_SPLIT_RE = re.compile(r"[•;|\n]+")
_SUB_LOCATION_SPLIT_RE = re.compile(r"[,/]+")


@lru_cache(maxsize=512)
def _compile_token_pattern(token: str) -> re.Pattern[str]:
    """Compile a case-insensitive word-boundary regex for an exact token or phrase."""
    return re.compile(rf"(?<!\w){re.escape(token)}(?!\w)", re.IGNORECASE)


def _contains_token(text: str, token: str) -> bool:
    clean = token.strip()
    if not clean:
        return False
    return _compile_token_pattern(clean).search(text) is not None


def _is_location_eligible(location: str, policy: TargetingPolicy) -> tuple[bool, list[str]]:
    """Return (eligible, reasons) by evaluating multi-location segments independently."""
    major_segments = [s.strip() for s in _MULTI_LOCATION_SPLIT_RE.split(location) if s.strip()]
    if not major_segments:
        return True, []

    non_remote_cities = [
        c for c in policy.locations.preferred_cities if c.strip().lower() != "remote"
    ]
    exclude_locs = policy.locations.exclude_locations

    for seg in major_segments:
        seg_excluded = any(_contains_token(seg, excl) for excl in exclude_locs)
        if not seg_excluded and any(_contains_token(seg, city) for city in non_remote_cities):
            return True, []

        sub_segs = [s.strip() for s in _SUB_LOCATION_SPLIT_RE.split(seg) if s.strip()]
        for sub in sub_segs:
            matches_city = any(_contains_token(sub, city) for city in non_remote_cities)
            sub_excluded = any(_contains_token(sub, excl) for excl in exclude_locs)
            if matches_city and not sub_excluded:
                return True, []

        seg_has_remote = _contains_token(seg, "remote")
        if policy.locations.allow_remote and seg_has_remote and not seg_excluded:
            return True, []

    reasons: list[str] = []
    for excluded_loc in exclude_locs:
        if _contains_token(location, excluded_loc):
            reasons.append(f"Location matches excluded pattern '{excluded_loc}'")
    if not reasons:
        reasons.append(f"Location '{location}' is outside preferred_cities / remote policy")
    return False, reasons


def evaluate_scope(
    *,
    company: str,
    title: str,
    location: str,
    policy: TargetingPolicy,
    recently_applied: bool = False,
    company_application_count: int = 0,
) -> ScopeVerdict:
    """Evaluate whether a job is in scope before spending LLM or browser budget."""
    reasons: list[str] = []
    company_l = company.strip().lower()
    title_s = title.strip()
    location_s = location.strip()

    if recently_applied:
        reasons.append(
            f"Recently applied to {company} / {title} within "
            f"{policy.thresholds.reapply_cooldown_days}-day cooldown"
        )

    cap = policy.thresholds.max_applications_per_company
    if company_application_count >= cap:
        reasons.append(
            f"Company '{company}' already reached max_applications_per_company cap ({company_application_count}/{cap})"
        )

    for blocked in policy.companies.blocklist:
        if blocked.lower() in company_l:
            reasons.append(f"Company matches blocklist entry '{blocked}'")

    for excluded in policy.target_titles.exclude_keywords:
        if _contains_token(title_s, excluded):
            reasons.append(f"Title matches excluded keyword '{excluded}'")

    include_matched = any(
        _contains_token(title_s, kw) for kw in policy.target_titles.include_keywords
    )
    if not include_matched:
        reasons.append("Title does not match any target_titles.include_keywords")

    if location_s:
        loc_ok, loc_reasons = _is_location_eligible(location_s, policy)
        if not loc_ok:
            reasons.extend(loc_reasons)

    priority_boost = any(p.lower() in company_l for p in policy.companies.priority)
    return ScopeVerdict(
        allowed=len(reasons) == 0,
        reasons=reasons,
        priority_boost=priority_boost,
    )
