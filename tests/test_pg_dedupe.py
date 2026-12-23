"""Tests for PostgreSQL multi-key deduplication, URL canonicalization, dynamic boards & filters."""

from __future__ import annotations

from pathlib import Path
from typing import Iterator

import pytest

from jobswarm.db import DEFAULT_TEST_DATABASE_URL, JobSwarmDB
from jobswarm.dedupe import (
    canonicalize_url,
    company_title_fingerprint,
    detect_board_from_url,
    url_hash,
)
from jobswarm.ingest import parse_custom_board_html
from jobswarm.profile import load_boards, load_effective_targeting, load_targeting
from jobswarm.scope import evaluate_scope


@pytest.fixture()
def pg_db(tmp_path: Path) -> Iterator[JobSwarmDB]:
    with JobSwarmDB(dsn=DEFAULT_TEST_DATABASE_URL, repo_root=tmp_path) as db:
        with db.conn.transaction():
            db.conn.execute(
                "TRUNCATE TABLE daily_budget_reservations, host_hits, lessons, "
                "side_questions, artifacts, application_events, applications, "
                "dedupe_aliases, jobs, companies, job_boards, targeting_filters "
                "RESTART IDENTITY CASCADE"
            )
        yield db


def test_canonicalize_url_strips_tracking_and_preserves_identifying_params() -> None:
    u1 = "HTTPS://Boards.Greenhouse.IO/stripe/jobs/123/?utm_source=linkedin&gh_jid=999&gh_src=abc&jobId=42#apply"
    u2 = "https://boards.greenhouse.io/stripe/jobs/123?jobId=42&gh_jid=999&ref=twitter&fbclid=xyz"
    assert canonicalize_url(u1) == "https://boards.greenhouse.io/stripe/jobs/123?gh_jid=999&jobId=42"
    assert canonicalize_url(u1) == canonicalize_url(u2)
    assert url_hash(u1) == url_hash(u2)

    ashby1 = "https://jobs.ashbyhq.com/temporal/351a4688?utm_campaign=fall&ashby_jid=1&id=7&posting_id=9"
    ashby2 = "https://jobs.ashbyhq.com/temporal/351a4688/?posting_id=9&id=7&trk=email"
    assert canonicalize_url(ashby1) == canonicalize_url(ashby2)


def test_company_title_fingerprint_normalizes_punctuation_and_case() -> None:
    assert (
        company_title_fingerprint("Kalshi, Inc.", "Software Engineer (Backend)")
        == "kalshi-inc::software-engineer-backend"
    )
    assert company_title_fingerprint("Kalshi Inc", "Software Engineer - Backend") == (
        company_title_fingerprint("Kalshi, Inc.", "Software Engineer (Backend)")
    )


def test_detect_board_from_url_known_ats_and_custom_fallback() -> None:
    assert detect_board_from_url("https://boards.greenhouse.io/stripe/jobs/123")["provider"] == "greenhouse"
    assert detect_board_from_url("https://job-boards.greenhouse.io/cloudflare")["slug"] == "cloudflare"
    api_gh = detect_board_from_url("https://boards-api.greenhouse.io/v1/boards/anthropic/jobs")
    assert api_gh["provider"] == "greenhouse" and api_gh["slug"] == "anthropic"

    lever = detect_board_from_url("https://jobs.lever.co/kalshi/abc-1")
    assert lever["provider"] == "lever" and lever["slug"] == "kalshi"

    ashby = detect_board_from_url("https://jobs.ashbyhq.com/temporal")
    assert ashby["provider"] == "ashby" and ashby["slug"] == "temporal"

    workable = detect_board_from_url("https://apply.workable.com/acme")
    assert workable["provider"] == "workable" and workable["slug"] == "acme"

    rippling = detect_board_from_url("https://ats.rippling.com/rippling-co/jobs")
    assert rippling["provider"] == "rippling" and rippling["slug"] == "rippling-co"

    sr = detect_board_from_url("https://jobs.smartrecruiters.com/Visa")
    assert sr["provider"] == "smartrecruiters" and sr["slug"] == "Visa"

    custom = detect_board_from_url("https://careers.acme-robotics.io/open-roles")
    assert custom["provider"] == "custom"
    assert custom["slug"] == "acme-robotics-io"


def test_multi_key_deduplication_and_aliases(pg_db: JobSwarmDB) -> None:
    # Seed initial job
    jid, aid, created = pg_db.upsert_job_and_application(
        company="Temporal",
        provider="ashby",
        external_id="temp-100",
        title="Senior Backend Engineer",
        location="San Francisco, CA",
        url="https://jobs.ashbyhq.com/temporal/temp-100",
        apply_url="https://jobs.ashbyhq.com/temporal/temp-100/application",
        jd_text="Build durable execution.",
        raw_metadata={},
        scope_allowed=True,
        scope_reasons=[],
        priority_boost=True,
        default_submit_mode="stage",
    )
    assert created is True

    # 1. Duplicate by provider + external_id (distinct URL, same provider+external_id)
    j2, a2, c2 = pg_db.upsert_job_and_application(
        company="Temporal",
        provider="ashby",
        external_id="temp-100",
        title="Senior Backend Engineer",
        location="San Francisco, CA",
        url="https://custom.temporal.io/jobs/temp-100",
        apply_url=None,
        jd_text="Build durable execution.",
        raw_metadata={},
        scope_allowed=True,
        scope_reasons=[],
        priority_boost=True,
        default_submit_mode="stage",
    )
    assert (j2, a2, c2) == (jid, aid, False)

    # 2. Duplicate by canonical_url (no external_id, tracking params)
    j3, a3, c3 = pg_db.upsert_job_and_application(
        company="Temporal",
        provider="manual",
        external_id=None,
        title="Senior Backend Engineer (Repost)",
        location="San Francisco, CA",
        url="https://jobs.ashbyhq.com/temporal/temp-100/?gh_src=linkedin&fbclid=99#top",
        apply_url=None,
        jd_text="Build durable execution.",
        raw_metadata={},
        scope_allowed=True,
        scope_reasons=[],
        priority_boost=True,
        default_submit_mode="stage",
    )
    assert (j3, a3, c3) == (jid, aid, False)

    # 3. Duplicate by canonical_apply_url
    j4, a4, c4 = pg_db.upsert_job_and_application(
        company="Temporal",
        provider="manual",
        external_id=None,
        title="Different Title",
        location="San Francisco, CA",
        url="https://temporal.io/careers/senior-backend",
        apply_url="https://jobs.ashbyhq.com/temporal/temp-100/application?utm_source=careers",
        jd_text="Build durable execution.",
        raw_metadata={},
        scope_allowed=True,
        scope_reasons=[],
        priority_boost=True,
        default_submit_mode="stage",
    )
    assert (j4, a4, c4) == (jid, aid, False)

    # 4. Duplicate by company + title fingerprint
    j5, a5, c5 = pg_db.upsert_job_and_application(
        company="Temporal",
        provider="manual",
        external_id=None,
        title="Senior Backend Engineer",
        location="Remote",
        url="https://builtin.com/job/temporal-senior-backend",
        apply_url="https://builtin.com/apply/123",
        jd_text="Build durable execution.",
        raw_metadata={},
        scope_allowed=True,
        scope_reasons=[],
        priority_boost=True,
        default_submit_mode="stage",
    )
    assert (j5, a5, c5) == (jid, aid, False)

    aliases = pg_db.list_dedupe_aliases(limit=10)
    matched_kinds = {a["matched_by"] for a in aliases}
    assert {"provider_external_id", "canonical_url", "canonical_apply_url", "company_title"} <= matched_kinds

    # check_dedupe + cooldown check
    chk = pg_db.check_dedupe(url="https://jobs.ashbyhq.com/temporal/temp-100?utm_source=hn")
    assert chk["duplicate"] is True
    assert chk["job_id"] == jid
    assert chk["within_cooldown"] is False

    pg_db.transition_status(jid, "applied", actor="test")
    chk_applied = pg_db.check_dedupe(company="Temporal", title="Senior Backend Engineer", cooldown_days=90)
    assert chk_applied["duplicate"] is True
    assert chk_applied["matched_by"] == "company_title"
    assert chk_applied["within_cooldown"] is True


def test_dynamic_job_boards_and_targeting_filters(pg_db: JobSwarmDB) -> None:
    boards = load_boards()
    seeded_count = pg_db.seed_boards_from_yaml(boards.boards)
    assert seeded_count == len(boards.boards)

    custom_board = pg_db.upsert_board(
        company="Acme Robotics",
        provider="custom",
        slug="acme-robotics-io",
        board_url="https://careers.acme-robotics.io/jobs",
        enabled=True,
        auto_detected=True,
    )
    pg_db.update_board_sync_stats(custom_board["id"], job_count=12, error=None)
    all_boards = pg_db.list_boards(enabled_only=True)
    assert any(b["slug"] == "acme-robotics-io" and b["last_job_count"] == 12 for b in all_boards)
    assert pg_db.delete_board(custom_board["id"]) is True

    yaml_policy = load_targeting()
    assert pg_db.seed_targeting_from_yaml(yaml_policy) is True

    pg_db.upsert_targeting_filter(
        name="custom_focus",
        is_active=True,
        include_titles=["Rust Engineer"],
        exclude_titles=["Manager"],
        preferred_locations=["Seattle, WA"],
        exclude_locations=["UK"],
        allow_remote=False,
        company_blocklist=["EvilCorp"],
        priority_companies=["Temporal"],
        min_triage_score=8.0,
        source="manual",
    )
    effective = load_effective_targeting(pg_db)
    assert effective.target_titles.include_keywords == ["Rust Engineer"]
    assert effective.locations.allow_remote is False
    assert effective.thresholds.min_triage_score == 8.0

    verdict = evaluate_scope(
        company="Temporal",
        title="Rust Engineer",
        location="Seattle, WA",
        policy=effective,
    )
    assert verdict.allowed is True
    assert verdict.priority_boost is True

    rejected = evaluate_scope(
        company="Temporal",
        title="Software Engineer",
        location="Seattle, WA",
        policy=effective,
    )
    assert rejected.allowed is False


def test_parse_custom_board_html() -> None:
    html = """
    <html><body>
      <a href="/careers/senior-systems-engineer">Senior Systems Engineer</a>
      <a href="https://boards.greenhouse.io/acme/jobs/123">Staff Platform Engineer</a>
      <a href="#top">Back to top</a>
    </body></html>
    """
    postings = parse_custom_board_html("Acme", "https://careers.acme.io/openings", html)
    assert len(postings) == 2
    assert postings[0].provider == "custom"
    assert postings[0].url == "https://careers.acme.io/careers/senior-systems-engineer"
    assert postings[1].url == "https://boards.greenhouse.io/acme/jobs/123"
