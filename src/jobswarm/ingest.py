"""Deterministic ATS board fetchers + manual job ingestor."""

from __future__ import annotations

import re
from dataclasses import dataclass
from html import unescape
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from jobswarm.db import JobSwarmDB
from jobswarm.egress import pace_host
from jobswarm.models import BoardEntry, TargetingPolicy
from jobswarm.scope import evaluate_scope

USER_AGENT = "JobSwarm/0.1 (+personal-job-search)"
_GENERIC_GREENHOUSE_LOCATIONS = {"", "hybrid", "distributed"}
_CUSTOM_JOB_HREF_RE = re.compile(
    r"(?:/jobs?/|/careers?/|/positions?/|/openings?/|gh_jid=|ashbyhq|lever\.co|greenhouse\.io|workable\.com|rippling\.com|smartrecruiters\.com)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class RawJobPosting:
    company: str
    provider: str
    external_id: str | None
    title: str
    location: str
    url: str
    jd_text: str
    raw_metadata: dict[str, Any]
    apply_url: str | None = None


def html_to_plain_text(raw_html: str) -> str:
    soup = BeautifulSoup(unescape(raw_html), "html.parser")
    for tag in soup(["script", "style", "noscript"]):
        tag.decompose()
    lines = [line.strip() for line in soup.get_text("\n").splitlines()]
    return "\n".join(line for line in lines if line)


def _extract_greenhouse_location(item: dict[str, Any]) -> str:
    loc = item.get("location", {})
    loc_name = str(loc.get("name", "")).strip() if isinstance(loc, dict) else ""
    if loc_name.lower() in _GENERIC_GREENHOUSE_LOCATIONS:
        meta_locs: list[str] = []
        for meta in item.get("metadata") or []:
            if isinstance(meta, dict) and meta.get("name") == "Job Posting Location":
                val = meta.get("value")
                if isinstance(val, list):
                    meta_locs.extend(str(v).strip() for v in val if v and str(v).strip())
                elif isinstance(val, str) and val.strip():
                    meta_locs.append(val.strip())
        if meta_locs:
            return "; ".join(meta_locs)
    return loc_name


def parse_greenhouse_payload(
    company: str,
    payload: dict[str, Any],
    *,
    board_slug: str | None = None,
) -> list[RawJobPosting]:
    postings: list[RawJobPosting] = []
    for item in payload.get("jobs", []):
        external_id = str(item["id"])
        loc_name = _extract_greenhouse_location(item)
        abs_url = str(item["absolute_url"])
        apply_url = (
            f"https://job-boards.greenhouse.io/{board_slug}/jobs/{external_id}"
            if board_slug
            else abs_url
        )
        postings.append(
            RawJobPosting(
                company=company,
                provider="greenhouse",
                external_id=external_id,
                title=str(item["title"]),
                location=loc_name,
                url=abs_url,
                apply_url=apply_url,
                jd_text=html_to_plain_text(str(item.get("content", ""))),
                raw_metadata={
                    "departments": [
                        d.get("name")
                        for d in item.get("departments", [])
                        if isinstance(d, dict)
                    ],
                    "updated_at": item.get("updated_at"),
                    "apply_url": apply_url,
                },
            )
        )
    return postings


def parse_lever_payload(company: str, payload: list[dict[str, Any]]) -> list[RawJobPosting]:
    postings: list[RawJobPosting] = []
    for item in payload:
        categories = item.get("categories", {}) or {}
        parts = [item.get("descriptionPlain") or html_to_plain_text(item.get("description", ""))]
        for lst in item.get("lists", []):
            if isinstance(lst, dict):
                parts.append(f"\n{lst.get('text', '')}\n{html_to_plain_text(str(lst.get('content', '')))}")
        if item.get("additionalPlain"):
            parts.append(str(item["additionalPlain"]))
        hosted_url = str(item["hostedUrl"])
        apply_url = str(item.get("applyUrl") or hosted_url)
        postings.append(
            RawJobPosting(
                company=company,
                provider="lever",
                external_id=str(item["id"]),
                title=str(item["text"]),
                location=str(categories.get("location", "")),
                url=hosted_url,
                apply_url=apply_url,
                jd_text="\n".join(p for p in parts if p).strip(),
                raw_metadata={
                    "team": categories.get("team"),
                    "commitment": categories.get("commitment"),
                    "workplaceType": item.get("workplaceType"),
                    "apply_url": apply_url,
                },
            )
        )
    return postings


def parse_ashby_payload(company: str, payload: dict[str, Any]) -> list[RawJobPosting]:
    postings: list[RawJobPosting] = []
    for item in payload.get("jobs", []):
        loc = str(item.get("location", ""))
        if item.get("isRemote") and "remote" not in loc.lower():
            loc = f"{loc} (Remote)".strip()
        jd = str(item.get("descriptionPlain") or html_to_plain_text(str(item.get("descriptionHtml", ""))))
        job_url = str(item.get("jobUrl") or "")
        raw_apply_url = str(item.get("applyUrl") or "").strip()
        if raw_apply_url:
            apply_url = raw_apply_url
        elif job_url:
            apply_url = f"{job_url.rstrip('/')}/application"
        else:
            raise ValueError(f"Ashby job {item.get('id')!r} missing both jobUrl and applyUrl")
        canonical_url = job_url or apply_url
        postings.append(
            RawJobPosting(
                company=company,
                provider="ashby",
                external_id=str(item["id"]),
                title=str(item["title"]),
                location=loc,
                url=canonical_url,
                apply_url=apply_url,
                jd_text=jd,
                raw_metadata={
                    "department": item.get("department"),
                    "team": item.get("team"),
                    "employmentType": item.get("employmentType"),
                    "isRemote": item.get("isRemote"),
                    "apply_url": apply_url,
                },
            )
        )
    return postings


def _extract_rippling_location(item: dict[str, Any]) -> str:
    work_loc = item.get("workLocation")
    if isinstance(work_loc, dict):
        label = str(work_loc.get("label") or "").strip()
        if label:
            return label
        parts = [str(work_loc.get(k) or "").strip() for k in ("city", "state", "country")]
        joined = ", ".join(p for p in parts if p)
        if joined:
            return joined

    locs = item.get("locations")
    if isinstance(locs, list):
        loc_strs: list[str] = []
        for entry in locs:
            if isinstance(entry, dict):
                label = str(entry.get("name") or entry.get("label") or "").strip()
                if not label:
                    parts = [str(entry.get(k) or "").strip() for k in ("city", "state", "country")]
                    label = ", ".join(p for p in parts if p)
                if label:
                    loc_strs.append(label)
            elif isinstance(entry, str) and entry.strip():
                loc_strs.append(entry.strip())
        if loc_strs:
            return "; ".join(loc_strs)

    raw_loc = item.get("location")
    if isinstance(raw_loc, dict):
        return str(raw_loc.get("name") or raw_loc.get("label") or "").strip()
    if isinstance(raw_loc, str):
        return raw_loc.strip()
    return ""


def _extract_rippling_jd(detail: dict[str, Any]) -> str:
    if detail.get("descriptionPlain"):
        return str(detail["descriptionPlain"]).strip()
    desc = detail.get("description")
    if isinstance(desc, dict):
        sections = [
            html_to_plain_text(str(v))
            for v in desc.values()
            if isinstance(v, str) and v.strip()
        ]
        return "\n\n".join(s for s in sections if s).strip()
    if isinstance(desc, str) and desc.strip():
        return html_to_plain_text(desc)
    if detail.get("descriptionHtml"):
        return html_to_plain_text(str(detail["descriptionHtml"]))
    return ""


def parse_rippling_payload(
    company: str,
    board_slug: str,
    items: list[dict[str, Any]],
    *,
    details_by_id: dict[str, dict[str, Any]] | None = None,
) -> list[RawJobPosting]:
    postings: list[RawJobPosting] = []
    details_map = details_by_id or {}
    for item in items:
        external_id = str(item.get("uuid") or item["id"])
        title = str(item.get("name") or item["title"])
        location = _extract_rippling_location(item)
        detail = details_map.get(external_id, {})
        url = str(
            detail.get("url")
            or item.get("url")
            or item.get("hostedUrl")
            or f"https://ats.rippling.com/{board_slug}/jobs/{external_id}"
        )
        apply_url = str(detail.get("applyUrl") or item.get("applyUrl") or url)
        jd_text = _extract_rippling_jd(detail) if detail else _extract_rippling_jd(item)
        postings.append(
            RawJobPosting(
                company=company,
                provider="rippling",
                external_id=external_id,
                title=title,
                location=location,
                url=url,
                apply_url=apply_url,
                jd_text=jd_text,
                raw_metadata={
                    "department": (item.get("department") or {}).get("name")
                    if isinstance(item.get("department"), dict)
                    else item.get("department"),
                    "apply_url": apply_url,
                },
            )
        )
    return postings


def _extract_workable_location(item: dict[str, Any]) -> str:
    loc = item.get("location")
    loc_str = ""
    if isinstance(loc, dict):
        loc_str = str(loc.get("location_str") or "").strip()
        if not loc_str:
            parts = [str(loc.get(k) or "").strip() for k in ("city", "region", "country")]
            loc_str = ", ".join(p for p in parts if p)
    elif isinstance(loc, str):
        loc_str = loc.strip()

    if not loc_str:
        parts = [str(item.get(k) or "").strip() for k in ("city", "state", "country")]
        loc_str = ", ".join(p for p in parts if p)

    if item.get("telecommuting") and "remote" not in loc_str.lower():
        loc_str = f"{loc_str} (Remote)".strip()
    return loc_str


def parse_workable_payload(company: str, payload: dict[str, Any]) -> list[RawJobPosting]:
    postings: list[RawJobPosting] = []
    for item in payload.get("jobs", []):
        external_id = str(item.get("shortcode") or item["id"])
        url = str(item.get("url") or item["application_url"])
        apply_url = str(item.get("application_url") or url)
        sections = [
            html_to_plain_text(str(item[k]))
            for k in ("description", "requirements", "benefits")
            if item.get(k)
        ]
        postings.append(
            RawJobPosting(
                company=company,
                provider="workable",
                external_id=external_id,
                title=str(item["title"]),
                location=_extract_workable_location(item),
                url=url,
                apply_url=apply_url,
                jd_text="\n\n".join(s for s in sections if s).strip(),
                raw_metadata={
                    "department": item.get("department"),
                    "employment_type": item.get("employment_type"),
                    "telecommuting": item.get("telecommuting"),
                    "apply_url": apply_url,
                },
            )
        )
    return postings


def _extract_smartrecruiters_location(item: dict[str, Any]) -> str:
    loc = item.get("location")
    if not isinstance(loc, dict):
        return ""
    loc_str = str(loc.get("fullLocation") or "").strip()
    if not loc_str:
        parts = [str(loc.get(k) or "").strip() for k in ("city", "region", "country")]
        loc_str = ", ".join(p for p in parts if p)
    if loc.get("remote") and "remote" not in loc_str.lower():
        loc_str = f"{loc_str} (Remote)".strip()
    return loc_str


def _extract_smartrecruiters_jd(detail: dict[str, Any]) -> str:
    sections = detail.get("jobAd", {}).get("sections", {})
    if not isinstance(sections, dict):
        return ""
    parts: list[str] = []
    for key in ("companyDescription", "jobDescription", "qualifications", "additionalInformation"):
        sec = sections.get(key)
        if isinstance(sec, dict) and sec.get("text"):
            text = html_to_plain_text(str(sec["text"]))
            if text:
                parts.append(text)
    return "\n\n".join(parts).strip()


def parse_smartrecruiters_payload(
    company: str,
    board_slug: str,
    items: list[dict[str, Any]],
    *,
    details_by_id: dict[str, dict[str, Any]] | None = None,
) -> list[RawJobPosting]:
    postings: list[RawJobPosting] = []
    details_map = details_by_id or {}
    for item in items:
        external_id = str(item["id"])
        detail = details_map.get(external_id, {})
        url = str(
            detail.get("postingUrl")
            or item.get("postingUrl")
            or f"https://jobs.smartrecruiters.com/{board_slug}/{external_id}"
        )
        apply_url = str(detail.get("applyUrl") or url)
        jd_text = _extract_smartrecruiters_jd(detail) if detail else ""
        postings.append(
            RawJobPosting(
                company=company,
                provider="smartrecruiters",
                external_id=external_id,
                title=str(item["name"]),
                location=_extract_smartrecruiters_location(item),
                url=url,
                apply_url=apply_url,
                jd_text=jd_text,
                raw_metadata={
                    "department": (item.get("department") or {}).get("label")
                    if isinstance(item.get("department"), dict)
                    else item.get("department"),
                    "releasedDate": item.get("releasedDate"),
                    "apply_url": apply_url,
                },
            )
        )
    return postings


def parse_custom_board_html(
    company: str,
    board_url: str,
    raw_html: str,
    *,
    limit: int = 100,
) -> list[RawJobPosting]:
    """Extract candidate job posting links from an arbitrary career page HTML."""
    from jobswarm.distill import extract_custom_board_jobs

    extracted = extract_custom_board_jobs(board_url, raw_html, company)
    postings: list[RawJobPosting] = []
    for item in extracted[:limit]:
        job_url = item["url"]
        title = item["title"]
        location = item.get("location") or "Remote"
        postings.append(
            RawJobPosting(
                company=company,
                provider="custom",
                external_id=None,
                title=title,
                location=location,
                url=job_url,
                apply_url=job_url,
                jd_text=title,
                raw_metadata={"source": "custom_board_html", "board_url": board_url},
            )
        )
    return postings


def fetch_board_jobs(
    board: BoardEntry | dict[str, Any],
    *,
    db: JobSwarmDB,
    policy: TargetingPolicy,
    timeout: float = 20.0,
) -> list[RawJobPosting]:
    if isinstance(board, dict):
        company = str(board["company"])
        provider = str(board["provider"])
        slug = str(board["slug"])
        board_url = str(board.get("board_url") or "")
    else:
        company = board.company
        provider = board.provider
        slug = board.slug
        board_url = ""

    if provider == "custom":
        target_url = board_url or f"https://{slug}"
        pace_host(db, target_url, policy)
        with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=timeout, follow_redirects=True) as client:
            resp = client.get(target_url)
            resp.raise_for_status()
            return parse_custom_board_html(company, target_url, resp.text)

    if provider == "greenhouse":
        url = f"https://boards-api.greenhouse.io/v1/boards/{slug}/jobs?content=true"
    elif provider == "lever":
        url = f"https://api.lever.co/v0/postings/{slug}?mode=json"
    elif provider == "ashby":
        url = f"https://api.ashbyhq.com/posting-api/job-board/{slug}"
    elif provider == "rippling":
        url = f"https://api.rippling.com/platform/api/ats/v1/board/{slug}/jobs"
    elif provider == "workable":
        url = f"https://apply.workable.com/api/v1/widget/accounts/{slug}?details=true"
    elif provider == "smartrecruiters":
        url = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings?limit=100&offset=0"
    else:
        raise ValueError(f"Unsupported board provider: {provider}")

    pace_host(db, url, policy)
    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=timeout, follow_redirects=True) as client:
        resp = client.get(url)
        resp.raise_for_status()
        data = resp.json()

        if provider == "greenhouse":
            return parse_greenhouse_payload(company, data, board_slug=slug)
        if provider == "lever":
            return parse_lever_payload(company, data)
        if provider == "ashby":
            return parse_ashby_payload(company, data)
        if provider == "workable":
            return parse_workable_payload(company, data)

        if provider == "rippling":
            items = data if isinstance(data, list) else data.get("items") or data.get("jobs") or []
            details_by_id: dict[str, dict[str, Any]] = {}
            for item in items:
                ext_id = str(item.get("uuid") or item["id"])
                title = str(item.get("name") or item["title"])
                loc = _extract_rippling_location(item)
                verdict = evaluate_scope(
                    company=company,
                    title=title,
                    location=loc,
                    policy=policy,
                )
                if verdict.allowed:
                    detail_url = f"https://api.rippling.com/platform/api/ats/v1/board/{slug}/jobs/{ext_id}"
                    pace_host(db, detail_url, policy)
                    dresp = client.get(detail_url)
                    dresp.raise_for_status()
                    details_by_id[ext_id] = dresp.json()
            return parse_rippling_payload(
                company, slug, items, details_by_id=details_by_id
            )

        if provider == "smartrecruiters":
            items = list(data.get("content", []))
            total_found = int(data.get("totalFound", len(items)))
            offset = len(items)
            while offset < total_found and len(items) < 1000:
                page_url = (
                    f"https://api.smartrecruiters.com/v1/companies/{slug}"
                    f"/postings?limit=100&offset={offset}"
                )
                pace_host(db, page_url, policy)
                presp = client.get(page_url)
                presp.raise_for_status()
                page_content = presp.json().get("content", [])
                if not page_content:
                    break
                items.extend(page_content)
                offset += len(page_content)

            details_by_id = {}
            for item in items:
                ext_id = str(item["id"])
                title = str(item["name"])
                loc = _extract_smartrecruiters_location(item)
                verdict = evaluate_scope(
                    company=company,
                    title=title,
                    location=loc,
                    policy=policy,
                )
                if verdict.allowed:
                    detail_url = f"https://api.smartrecruiters.com/v1/companies/{slug}/postings/{ext_id}"
                    pace_host(db, detail_url, policy)
                    dresp = client.get(detail_url)
                    dresp.raise_for_status()
                    details_by_id[ext_id] = dresp.json()
            return parse_smartrecruiters_payload(
                company, slug, items, details_by_id=details_by_id
            )

    raise ValueError(f"Unsupported board provider: {provider}")


def fetch_url_jd(url: str, *, db: JobSwarmDB, policy: TargetingPolicy, timeout: float = 20.0) -> str:
    pace_host(db, url, policy)
    with httpx.Client(headers={"User-Agent": USER_AGENT}, timeout=timeout, follow_redirects=True) as client:
        resp = client.get(url)
        resp.raise_for_status()
        return html_to_plain_text(resp.text)


def ingest_postings(
    postings: list[RawJobPosting],
    *,
    db: JobSwarmDB,
    policy: TargetingPolicy,
) -> dict[str, Any]:
    inserted = 0
    duplicates = 0
    in_scope = 0
    scoped_out = 0
    in_scope_job_ids: list[int] = []

    for p in postings:
        recent = db.has_recent_application(
            p.company, p.title, policy.thresholds.reapply_cooldown_days
        )
        company_app_count = db.count_company_applications(p.company)
        verdict = evaluate_scope(
            company=p.company,
            title=p.title,
            location=p.location,
            policy=policy,
            recently_applied=recent,
            company_application_count=company_app_count,
        )
        job_id, _, created = db.upsert_job_and_application(
            company=p.company,
            provider=p.provider,
            external_id=p.external_id,
            title=p.title,
            location=p.location,
            url=p.url,
            apply_url=p.apply_url,
            jd_text=p.jd_text,
            raw_metadata=p.raw_metadata,
            scope_allowed=verdict.allowed,
            scope_reasons=verdict.reasons,
            priority_boost=verdict.priority_boost,
            default_submit_mode=policy.submit_policy.default_mode,
        )
        if created:
            inserted += 1
            if verdict.allowed:
                in_scope += 1
                in_scope_job_ids.append(job_id)
            else:
                scoped_out += 1
        else:
            duplicates += 1

    return {
        "fetched": len(postings),
        "inserted": inserted,
        "duplicates": duplicates,
        "in_scope": in_scope,
        "scoped_out": scoped_out,
        "in_scope_job_ids": in_scope_job_ids,
        "new_job_ids": in_scope_job_ids,
    }
