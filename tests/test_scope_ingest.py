"""Unit tests for Scope Gate, ATS Board config, and ATS payload parsers/fetchers."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx

from jobswarm.ingest import (
    RawJobPosting,
    fetch_board_jobs,
    ingest_postings,
    parse_ashby_payload,
    parse_greenhouse_payload,
    parse_rippling_payload,
    parse_smartrecruiters_payload,
    parse_workable_payload,
)
from jobswarm.profile import load_boards, load_targeting
from jobswarm.scope import evaluate_scope


def test_scope_gate_word_boundaries_and_multi_location() -> None:
    policy = load_targeting()

    # "us" must NEVER match "Aarhus, Denmark"
    aarhus = evaluate_scope(
        company="Cloudflare",
        title="Senior Software Engineer",
        location="Aarhus, Denmark",
        policy=policy,
    )
    assert aarhus.allowed is False

    # Non-US remote variants must be rejected
    for bad_loc in (
        "Europe (Remote)",
        "Remote - Brazil",
        "Remote - Canada",
        "Remote, Canada",
        "London, UK (Remote)",
    ):
        verdict = evaluate_scope(
            company="Anthropic",
            title="Senior Software Engineer",
            location=bad_loc,
            policy=policy,
        )
        assert verdict.allowed is False, f"Expected {bad_loc!r} to be rejected"

    # Multi-location postings with at least one US/NA-Remote segment must be allowed
    for multi_loc in (
        "San Francisco, CA • Toronto, Canada",
        "New York, NY; London, UK",
        "US | Canada",
        "San Francisco, Toronto",
        "SF / Remote",
    ):
        verdict = evaluate_scope(
            company="Stripe",
            title="Senior Software Engineer",
            location=multi_loc,
            policy=policy,
        )
        assert verdict.allowed is True, f"Expected {multi_loc!r} to be allowed: {verdict.reasons}"

    # Short city tokens SF / NYC / SEA
    for short_loc in ("SF", "NYC", "SEA", "Remote"):
        verdict = evaluate_scope(
            company="Ramp",
            title="Software Engineer",
            location=short_loc,
            policy=policy,
        )
        assert verdict.allowed is True, f"Expected {short_loc!r} to be allowed"


def test_scope_gate_title_includes_and_excludes() -> None:
    policy = load_targeting()

    for good_title in (
        "Fullstack Engineer",
        "Senior Engineer, Backend",
        "Senior Engineer, Backend/API",
        "Research Engineer",
    ):
        verdict = evaluate_scope(
            company="OpenAI",
            title=good_title,
            location="San Francisco, CA",
            policy=policy,
        )
        assert verdict.allowed is True, f"Expected {good_title!r} to be allowed: {verdict.reasons}"

    for bad_title in (
        "Engineering Manager",
        "Software Manager, Infrastructure",
        "iOS Engineer",
        "Senior Android Engineer",
        "Senior Staff Software Engineer",
        "Sr. Staff Software Engineer",
        "Business Systems Engineer",
        "Design Systems Engineer",
    ):
        verdict = evaluate_scope(
            company="OpenAI",
            title=bad_title,
            location="San Francisco, CA",
            policy=policy,
        )
        assert verdict.allowed is False, f"Expected {bad_title!r} to be rejected"


def test_ashby_apply_url_preference_and_fallback() -> None:
    postings = parse_ashby_payload(
        "Temporal",
        {
            "jobs": [
                {
                    "id": "a-1",
                    "title": "Senior Software Engineer",
                    "location": "US",
                    "isRemote": True,
                    "jobUrl": "https://jobs.ashbyhq.com/temporal/a-1",
                    "applyUrl": "https://jobs.ashbyhq.com/temporal/a-1/application?src=direct",
                    "descriptionPlain": "Build durable execution.",
                },
                {
                    "id": "a-2",
                    "title": "Senior Backend Engineer",
                    "location": "San Francisco, CA",
                    "isRemote": False,
                    "jobUrl": "https://jobs.ashbyhq.com/temporal/a-2/",
                    "descriptionPlain": "Core server team.",
                },
            ]
        },
    )
    assert len(postings) == 2
    assert postings[0].apply_url == "https://jobs.ashbyhq.com/temporal/a-1/application?src=direct"
    assert postings[0].raw_metadata["apply_url"] == postings[0].apply_url
    assert postings[1].apply_url == "https://jobs.ashbyhq.com/temporal/a-2/application"
    assert postings[1].raw_metadata["apply_url"] == postings[1].apply_url


def test_greenhouse_direct_apply_url_and_cloudflare_metadata_location() -> None:
    postings = parse_greenhouse_payload(
        "Cloudflare",
        {
            "jobs": [
                {
                    "id": 9001,
                    "title": "Senior Systems Engineer",
                    "location": {"name": "Hybrid"},
                    "absolute_url": "https://www.cloudflare.com/careers/jobs/9001/",
                    "content": "<p>Edge systems in Go and Rust.</p>",
                    "metadata": [
                        {"name": "Job Posting Location", "value": ["San Francisco, CA", "Austin, TX"]}
                    ],
                },
                {
                    "id": 9002,
                    "title": "Distributed Systems Engineer",
                    "location": {"name": "Distributed"},
                    "absolute_url": "https://www.cloudflare.com/careers/jobs/9002/",
                    "content": "<p>Control plane.</p>",
                    "metadata": [
                        {"name": "Job Posting Location", "value": "Lisbon, Portugal"}
                    ],
                },
            ]
        },
        board_slug="cloudflare",
    )
    assert len(postings) == 2
    assert postings[0].location == "San Francisco, CA; Austin, TX"
    assert postings[0].apply_url == "https://job-boards.greenhouse.io/cloudflare/jobs/9001"
    assert postings[1].location == "Lisbon, Portugal"
    assert postings[1].apply_url == "https://job-boards.greenhouse.io/cloudflare/jobs/9002"

    policy = load_targeting()
    assert evaluate_scope(
        company="Cloudflare",
        title=postings[0].title,
        location=postings[0].location,
        policy=policy,
    ).allowed is True
    assert evaluate_scope(
        company="Cloudflare",
        title=postings[1].title,
        location=postings[1].location,
        policy=policy,
    ).allowed is False


def test_workable_rippling_and_smartrecruiters_parsers() -> None:
    wk = parse_workable_payload(
        "HuggingFace",
        {
            "jobs": [
                {
                    "shortcode": "HF123",
                    "title": "Senior Backend Engineer",
                    "location": {"city": "New York", "region": "NY", "country": "US"},
                    "telecommuting": True,
                    "url": "https://apply.workable.com/huggingface/j/HF123/",
                    "application_url": "https://apply.workable.com/huggingface/j/HF123/apply/",
                    "description": "<p>Build ML infra.</p>",
                    "requirements": "<p>Python and Go.</p>",
                }
            ]
        },
    )
    assert len(wk) == 1
    assert wk[0].provider == "workable"
    assert wk[0].external_id == "HF123"
    assert "Remote" in wk[0].location
    assert wk[0].apply_url == "https://apply.workable.com/huggingface/j/HF123/apply/"
    assert "Python and Go." in wk[0].jd_text

    rp = parse_rippling_payload(
        "Rippling",
        "rippling",
        [
            {
                "uuid": "rp-1",
                "name": "Senior Software Engineer",
                "workLocation": {"label": "San Francisco, CA"},
                "url": "https://ats.rippling.com/rippling/jobs/rp-1",
            }
        ],
        details_by_id={
            "rp-1": {
                "description": {"role": "<p>Build platform services.</p>"},
                "applyUrl": "https://ats.rippling.com/rippling/jobs/rp-1/apply",
            }
        },
    )
    assert len(rp) == 1
    assert rp[0].provider == "rippling"
    assert rp[0].apply_url == "https://ats.rippling.com/rippling/jobs/rp-1/apply"
    assert "Build platform services." in rp[0].jd_text

    sr = parse_smartrecruiters_payload(
        "Visa",
        "Visa",
        [
            {
                "id": "sr-1",
                "name": "Senior Software Engineer",
                "location": {"city": "Foster City", "region": "CA", "country": "us", "remote": False},
            }
        ],
        details_by_id={
            "sr-1": {
                "applyUrl": "https://jobs.smartrecruiters.com/Visa/sr-1/apply",
                "jobAd": {"sections": {"jobDescription": {"text": "<p>Payment rails.</p>"}}},
            }
        },
    )
    assert len(sr) == 1
    assert sr[0].provider == "smartrecruiters"
    assert sr[0].apply_url == "https://jobs.smartrecruiters.com/Visa/sr-1/apply"
    assert "Payment rails." in sr[0].jd_text


def test_fetch_board_jobs_scope_gates_detail_requests(monkeypatch: Any, tmp_path: Path) -> None:
    requested_urls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requested_urls.append(str(request.url))
        if request.url.path.endswith("/jobs"):
            return httpx.Response(
                200,
                json=[
                    {
                        "uuid": "in-1",
                        "name": "Senior Software Engineer",
                        "workLocation": {"label": "San Francisco, CA"},
                    },
                    {
                        "uuid": "out-1",
                        "name": "Engineering Manager",
                        "workLocation": {"label": "London, UK"},
                    },
                ],
            )
        if request.url.path.endswith("/jobs/in-1"):
            return httpx.Response(200, json={"descriptionPlain": "In-scope JD"})
        raise AssertionError(f"Unexpected detail request for out-of-scope job: {request.url}")

    transport = httpx.MockTransport(handler)
    real_client = httpx.Client

    def mock_client(*args: Any, **kwargs: Any) -> httpx.Client:
        kwargs["transport"] = transport
        return real_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "Client", mock_client)

    from jobswarm.db import JobSwarmDB
    from jobswarm.models import BoardEntry

    policy = load_targeting()
    board = BoardEntry(company="TestCo", provider="rippling", slug="testco")
    with JobSwarmDB(db_path=tmp_path / "test.db", repo_root=tmp_path) as db:
        postings = fetch_board_jobs(board, db=db, policy=policy)

    assert len(postings) == 2
    assert any(u.endswith("/jobs/in-1") for u in requested_urls)
    assert not any(u.endswith("/jobs/out-1") for u in requested_urls)


def test_ingest_postings_returns_only_in_scope_job_ids(tmp_path: Path) -> None:
    class _SpyDB:
        def __init__(self) -> None:
            self.next_id = 10
            self.calls: list[dict[str, Any]] = []

        def has_recent_application(self, company: str, title: str, days: int) -> bool:
            return False

        def count_company_applications(self, company: str) -> int:
            return 0

        def upsert_job_and_application(self, **kwargs: Any) -> tuple[int, int, bool]:
            self.calls.append(kwargs)
            self.next_id += 1
            return self.next_id, self.next_id + 100, True

    policy = load_targeting()
    spy = _SpyDB()
    postings = [
        RawJobPosting(
            company="Stripe",
            provider="greenhouse",
            external_id="1",
            title="Senior Software Engineer",
            location="San Francisco, CA",
            url="https://stripe.com/jobs/1",
            apply_url="https://job-boards.greenhouse.io/stripe/jobs/1",
            jd_text="Build payments.",
            raw_metadata={},
        ),
        RawJobPosting(
            company="Stripe",
            provider="greenhouse",
            external_id="2",
            title="Engineering Manager",
            location="Dublin, Ireland",
            url="https://stripe.com/jobs/2",
            apply_url="https://job-boards.greenhouse.io/stripe/jobs/2",
            jd_text="Manage team.",
            raw_metadata={},
        ),
    ]
    stats = ingest_postings(postings, db=spy, policy=policy)  # type: ignore[arg-type]
    assert stats["inserted"] == 2
    assert stats["in_scope"] == 1
    assert stats["scoped_out"] == 1
    assert len(stats["in_scope_job_ids"]) == 1
    assert spy.calls[0]["apply_url"] == "https://job-boards.greenhouse.io/stripe/jobs/1"


def test_evaluate_scope_enforces_max_applications_per_company() -> None:
    policy = load_targeting()
    assert policy.thresholds.max_applications_per_company == 3

    under_cap = evaluate_scope(
        company="Stripe",
        title="Senior Software Engineer",
        location="San Francisco, CA",
        policy=policy,
        company_application_count=2,
    )
    assert under_cap.allowed is True

    at_cap = evaluate_scope(
        company="Stripe",
        title="Senior Software Engineer",
        location="San Francisco, CA",
        policy=policy,
        company_application_count=3,
    )
    assert at_cap.allowed is False
    assert any("max_applications_per_company" in r for r in at_cap.reasons)


def test_ingest_postings_scopes_out_companies_at_cap() -> None:
    class _CapSpyDB:
        def __init__(self) -> None:
            self.next_id = 1
            self.calls: list[dict[str, Any]] = []

        def has_recent_application(self, company: str, title: str, days: int) -> bool:
            return False

        def count_company_applications(self, company: str) -> int:
            return 3 if company == "ClickHouse" else 1

        def upsert_job_and_application(self, **kwargs: Any) -> tuple[int, int, bool]:
            self.calls.append(kwargs)
            self.next_id += 1
            return self.next_id, self.next_id + 100, True

    policy = load_targeting()
    spy = _CapSpyDB()
    postings = [
        RawJobPosting(
            company="ClickHouse",
            provider="ashby",
            external_id="ch-4",
            title="Senior Software Engineer",
            location="San Francisco, CA",
            url="https://jobs.ashbyhq.com/clickhouse/ch-4",
            apply_url="https://jobs.ashbyhq.com/clickhouse/ch-4",
            jd_text="Build databases.",
            raw_metadata={},
        ),
        RawJobPosting(
            company="Linear",
            provider="ashby",
            external_id="lin-2",
            title="Senior Software Engineer",
            location="San Francisco, CA",
            url="https://jobs.ashbyhq.com/linear/lin-2",
            apply_url="https://jobs.ashbyhq.com/linear/lin-2",
            jd_text="Build Linear.",
            raw_metadata={},
        ),
    ]
    stats = ingest_postings(postings, db=spy, policy=policy)  # type: ignore[arg-type]
    assert stats["in_scope"] == 1
    assert stats["scoped_out"] == 1
    assert spy.calls[0]["scope_allowed"] is False
    assert spy.calls[1]["scope_allowed"] is True


def test_boards_yaml_has_30_verified_boards() -> None:
    cfg = load_boards()
    assert len(cfg.boards) == 30
    by_company = {b.company: b for b in cfg.boards}
    assert by_company["Temporal"].provider == "ashby"
    assert by_company["Temporal"].slug == "temporal"
    assert by_company["Plaid"].provider == "ashby"
    assert by_company["Plaid"].slug == "plaid"
