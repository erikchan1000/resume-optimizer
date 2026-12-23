"""Deterministic URL canonicalization, multi-key deduplication, and ATS board detection."""

from __future__ import annotations

import hashlib
import re
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

_TRACKING_PARAMS = frozenset(
    {
        "gh_src",
        "ref",
        "source",
        "lever-source",
        "fbclid",
        "gclid",
        "trk",
        "ashby_jid",
    }
)

_SLUG_RE = re.compile(r"[^a-z0-9]+")


def _normalize_slug(text: str) -> str:
    return _SLUG_RE.sub("-", text.strip().lower()).strip("-") or "unknown"


def canonicalize_url(url: str) -> str:
    """Normalize a job or apply URL for deterministic deduplication.

    - Lowercases scheme and host (and strips default :80 / :443 ports)
    - Removes fragments and trailing slashes
    - Strips tracking parameters (utm_*, gh_src, ref, source, lever-source,
      fbclid, gclid, trk, ashby_jid)
    - Preserves identifying parameters (gh_jid, jobId, id, posting_id, etc.)
      in sorted order
    """
    raw = url.strip()
    if not raw:
        return ""
    parsed = urlparse(raw)
    scheme = parsed.scheme.lower()
    netloc = parsed.netloc.lower()
    if scheme == "http" and netloc.endswith(":80"):
        netloc = netloc[:-3]
    elif scheme == "https" and netloc.endswith(":443"):
        netloc = netloc[:-4]

    path = parsed.path.rstrip("/")
    kept_params: list[tuple[str, str]] = []
    for k, v in parse_qsl(parsed.query, keep_blank_values=False):
        kl = k.lower()
        if kl.startswith("utm_") or kl in _TRACKING_PARAMS:
            continue
        kept_params.append((k, v))
    kept_params.sort(key=lambda pair: (pair[0], pair[1]))
    query = urlencode(kept_params, doseq=True)

    return urlunparse((scheme, netloc, path, "", query, ""))


def url_hash(url: str) -> str:
    """Return SHA-256 hex digest of the canonicalized URL."""
    canon = canonicalize_url(url)
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def company_title_fingerprint(company: str, title: str) -> str:
    """Return normalized `company_slug::title_slug` fingerprint."""
    return f"{_normalize_slug(company)}::{_normalize_slug(title)}"


def _company_from_slug(slug: str) -> str:
    return " ".join(part.capitalize() for part in re.split(r"[-_]+", slug) if part) or slug


def detect_board_from_url(url: str) -> dict[str, Any]:
    """Deterministically detect ATS provider and board slug from a URL.

    Falls back to ``provider="custom"`` with a domain-derived slug for
    arbitrary company career pages.
    """
    raw = url.strip()
    parsed = urlparse(raw)
    host = parsed.netloc.lower()
    if ":" in host:
        host = host.split(":", 1)[0]
    parts = [p for p in parsed.path.split("/") if p]

    if host in ("boards.greenhouse.io", "job-boards.greenhouse.io") and parts:
        slug = parts[0]
        return {
            "provider": "greenhouse",
            "slug": slug,
            "company": _company_from_slug(slug),
            "board_url": f"https://{host}/{slug}",
            "auto_detected": True,
        }
    if host == "boards-api.greenhouse.io" and len(parts) >= 3 and parts[0] == "v1" and parts[1] == "boards":
        slug = parts[2]
        return {
            "provider": "greenhouse",
            "slug": slug,
            "company": _company_from_slug(slug),
            "board_url": f"https://boards.greenhouse.io/{slug}",
            "auto_detected": True,
        }
    if host == "jobs.lever.co" and parts:
        slug = parts[0]
        return {
            "provider": "lever",
            "slug": slug,
            "company": _company_from_slug(slug),
            "board_url": f"https://jobs.lever.co/{slug}",
            "auto_detected": True,
        }
    if host == "jobs.ashbyhq.com" and parts:
        slug = parts[0]
        return {
            "provider": "ashby",
            "slug": slug,
            "company": _company_from_slug(slug),
            "board_url": f"https://jobs.ashbyhq.com/{slug}",
            "auto_detected": True,
        }
    if host == "apply.workable.com" and parts and parts[0] != "j":
        slug = parts[0]
        return {
            "provider": "workable",
            "slug": slug,
            "company": _company_from_slug(slug),
            "board_url": f"https://apply.workable.com/{slug}",
            "auto_detected": True,
        }
    if host == "ats.rippling.com" and parts:
        slug = parts[1] if len(parts) >= 2 and re.fullmatch(r"[a-z]{2}-[A-Z]{2}", parts[0]) else parts[0]
        return {
            "provider": "rippling",
            "slug": slug,
            "company": _company_from_slug(slug),
            "board_url": f"https://ats.rippling.com/{slug}/jobs",
            "auto_detected": True,
        }
    if host in ("jobs.smartrecruiters.com", "careers.smartrecruiters.com") and parts:
        slug = parts[0]
        return {
            "provider": "smartrecruiters",
            "slug": slug,
            "company": _company_from_slug(slug),
            "board_url": f"https://jobs.smartrecruiters.com/{slug}",
            "auto_detected": True,
        }

    # Fallback: arbitrary company career page
    clean_host = re.sub(r"^(www|careers|jobs)\.", "", host)
    domain_base = clean_host.split(".")[0] if clean_host else "custom"
    slug = _normalize_slug(clean_host or raw)
    return {
        "provider": "custom",
        "slug": slug,
        "company": _company_from_slug(domain_base),
        "board_url": raw,
        "auto_detected": True,
    }
