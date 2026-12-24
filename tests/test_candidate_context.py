"""Unit & PostgreSQL integration tests for Senior-only filter hardening, rescope, and candidate context."""

from __future__ import annotations

from pathlib import Path
from typing import Iterator

import pytest

from jobswarm.db import DEFAULT_TEST_DATABASE_URL, JobSwarmDB
from jobswarm.distill import distill_filters_from_resume
from jobswarm.profile import load_experience_bank, load_targeting
from jobswarm.scope import evaluate_scope

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture()
def pg_db(tmp_path: Path) -> Iterator[JobSwarmDB]:
    with JobSwarmDB(dsn=DEFAULT_TEST_DATABASE_URL, repo_root=tmp_path) as db:
        with db.conn.transaction():
            db.conn.execute(
                "TRUNCATE TABLE host_hits, lessons, "
                "side_questions, artifacts, application_events, applications, "
                "dedupe_aliases, jobs, companies, job_boards, targeting_filters, "
                "candidate_context_prompts, candidate_achievements "
                "RESTART IDENTITY CASCADE"
            )
        yield db


def test_targeting_yaml_rejects_staff_and_principal_and_allows_senior_swe() -> None:
    policy = load_targeting(REPO_ROOT)

    assert "staff software engineer" not in [
        kw.lower() for kw in policy.target_titles.include_keywords
    ]
    excluded = {kw.lower() for kw in policy.target_titles.exclude_keywords}
    for banned in ("staff", "principal", "distinguished", "fellow", "senior staff", "sr. staff"):
        assert banned in excluded

    for title in (
        "Staff Software Engineer",
        "Senior Staff Engineer",
        "Sr. Staff Backend Engineer",
        "Principal Software Engineer",
        "Distinguished Engineer",
        "Engineering Fellow",
    ):
        verdict = evaluate_scope(
            company="Temporal",
            title=title,
            location="San Francisco, CA",
            policy=policy,
        )
        assert verdict.allowed is False, f"Expected {title!r} to be scoped out"

    for title in (
        "Senior Software Engineer",
        "Senior Backend Engineer",
        "Senior Full-Stack Engineer",
        "Software Engineer, Distributed Systems",
    ):
        verdict = evaluate_scope(
            company="Temporal",
            title=title,
            location="San Francisco, CA",
            policy=policy,
        )
        assert verdict.allowed is True, f"Expected {title!r} to pass Scope Gate: {verdict.reasons}"


def test_distill_defaults_to_senior_only_unless_staff_seed_passed() -> None:
    bank = load_experience_bank(REPO_ROOT)
    policy = load_targeting(REPO_ROOT)

    default_distilled = distill_filters_from_resume(bank, current_policy=policy)
    assert "staff software engineer" not in default_distilled.include_titles
    for banned in ("staff", "principal", "distinguished", "fellow", "senior staff", "sr. staff"):
        assert banned in default_distilled.exclude_titles

    staff_seeded = distill_filters_from_resume(
        bank,
        seed_title="Staff Workflow Infrastructure Engineer",
        seed_job_text="Design Temporal and Go distributed workflow infrastructure.",
        current_policy=policy,
    )
    assert "staff workflow infrastructure engineer" in staff_seeded.include_titles
    assert "staff" not in staff_seeded.exclude_titles


def test_rescope_discovered_jobs_transitions_staff_and_preserves_downstream(pg_db: JobSwarmDB) -> None:
    policy = load_targeting(REPO_ROOT)

    staff_jid, _, _ = pg_db.upsert_job_and_application(
        company="Temporal",
        provider="ashby",
        external_id="staff-1",
        title="Staff Software Engineer",
        location="San Francisco, CA",
        url="https://jobs.ashbyhq.com/temporal/staff-1",
        jd_text="Staff role.",
        raw_metadata={},
        scope_allowed=True,
        scope_reasons=[],
        priority_boost=True,
        default_submit_mode="stage",
    )
    senior_jid, _, _ = pg_db.upsert_job_and_application(
        company="Temporal",
        provider="ashby",
        external_id="senior-1",
        title="Senior Software Engineer",
        location="San Francisco, CA",
        url="https://jobs.ashbyhq.com/temporal/senior-1",
        jd_text="Senior role.",
        raw_metadata={},
        scope_allowed=False,
        scope_reasons=["old policy"],
        priority_boost=True,
        default_submit_mode="stage",
    )
    triaged_staff_jid, _, _ = pg_db.upsert_job_and_application(
        company="Anthropic",
        provider="greenhouse",
        external_id="staff-2",
        title="Principal Distributed Systems Engineer",
        location="San Francisco, CA",
        url="https://boards.greenhouse.io/anthropic/jobs/staff-2",
        jd_text="Principal role.",
        raw_metadata={},
        scope_allowed=True,
        scope_reasons=[],
        priority_boost=True,
        default_submit_mode="stage",
    )
    pg_db.save_triage(
        triaged_staff_jid,
        score=8.5,
        rationale="Strong systems match.",
        matched_keywords=["Go"],
        missing_keywords=[],
        min_score=7.0,
    )
    verified_staff_jid, _, _ = pg_db.upsert_job_and_application(
        company="Stripe",
        provider="greenhouse",
        external_id="staff-3",
        title="Staff Platform Engineer",
        location="Remote",
        url="https://boards.greenhouse.io/stripe/jobs/staff-3",
        jd_text="Staff platform.",
        raw_metadata={},
        scope_allowed=True,
        scope_reasons=[],
        priority_boost=True,
        default_submit_mode="stage",
    )
    pg_db.transition_status(verified_staff_jid, "verified", actor="test")

    stats = pg_db.rescope_discovered_jobs(policy)
    assert stats["evaluated"] == 2
    assert stats["moved_to_scoped_out"] == 1
    assert stats["restored_to_discovered"] == 1
    assert pg_db.get_job_bundle(staff_jid)["status"] == "scoped_out"
    assert pg_db.get_job_bundle(senior_jid)["status"] == "discovered"
    # Triaged & verified remain untouched when include_triaged=False
    assert pg_db.get_job_bundle(triaged_staff_jid)["status"] == "triaged"
    assert pg_db.get_job_bundle(verified_staff_jid)["status"] == "verified"

    # With include_triaged=True, triaged Principal role moves to scoped_out while verified stays intact
    stats_with_triaged = pg_db.rescope_discovered_jobs(policy, include_triaged=True)
    assert stats_with_triaged["moved_to_scoped_out"] == 1
    assert pg_db.get_job_bundle(triaged_staff_jid)["status"] == "scoped_out"
    assert pg_db.get_job_bundle(verified_staff_jid)["status"] == "verified"


def test_candidate_context_seed_answer_upsert_and_render(pg_db: JobSwarmDB) -> None:
    context_yaml = REPO_ROOT / "profile" / "candidate_context.yaml"
    seeded = pg_db.seed_candidate_context_from_yaml(context_yaml)
    assert seeded == {"prompts_seeded": 12, "achievements_seeded": 8}

    prompts = pg_db.list_context_prompts()
    assert len(prompts) == 12
    assert {p["category"] for p in prompts} == {
        "Positioning",
        "Technical depth",
        "Leadership & collaboration",
        "Goals & fit",
    }
    assert all(len(p["evidence_hints"]) >= 2 for p in prompts)
    # Seeded external-ready discovery answers should stay concise and free of internal jargon/PR numbers
    for p in prompts:
        ans = p["answer"]
        assert ans.strip()
        for forbidden in ("PR #", "ai-scribe", "ehr-integration", "ai-insurance", "backend/.env.bak", "-LOC"):
            assert forbidden not in ans, f"Internal jargon {forbidden!r} leaked into {p['prompt_key']}"

    achievements = pg_db.list_achievements()
    assert len(achievements) == 8
    assert any(a["slug"] == "ai-insurance-rulegraph" and "Toby Tran" in a["truth_caveats"] for a in achievements)

    # Answer a prompt and verify re-seeding never clobbers the saved answer
    updated = pg_db.set_context_prompt_answer(
        "standout_edge",
        "I combine KMS/RLS systems rigor with CI-enforced Paper design engineering.",
    )
    assert "KMS/RLS" in updated["answer"]

    pg_db.seed_candidate_context_from_yaml(context_yaml)
    prompts_after = {p["prompt_key"]: p for p in pg_db.list_context_prompts()}
    assert prompts_after["standout_edge"]["answer"] == (
        "I combine KMS/RLS systems rigor with CI-enforced Paper design engineering."
    )

    # Clear flagship_system after re-seed so we verify unanswered prompts are omitted from rendered context
    pg_db.set_context_prompt_answer("flagship_system", "")

    # Upsert and delete an achievement
    custom = pg_db.upsert_achievement(
        slug="custom-test-achievement",
        title="Custom Distributed Cache",
        project_or_company="TestCo",
        category="Infrastructure",
        summary="Built a consistent-hash cache cluster.",
        impact="Cut p99 latency by 40%.",
        tags=["Go", "Redis"],
    )
    assert custom["slug"] == "custom-test-achievement"
    assert len(pg_db.list_achievements()) == 9

    rendered = pg_db.render_candidate_context_block(max_chars=5000)
    assert "External ATS Answer Rules" in rendered
    assert "NEVER cite internal repo names" in rendered
    assert "standout_edge" in rendered
    assert "KMS/RLS systems rigor" in rendered
    assert "flagship_system" not in rendered
    assert "Chartflow Multi-Service Clinical AI" in rendered
    assert "Custom Distributed Cache" in rendered

    assert pg_db.delete_achievement(int(custom["id"])) is True
    assert len(pg_db.list_achievements()) == 8


def test_profile_onboarding_helpers_and_atomic_updates(tmp_path: Path) -> None:
    import shutil
    from pydantic import ValidationError
    from jobswarm.profile import (
        get_missing_onboarding_answers,
        load_application_answers,
        parse_answer_scalar,
        update_application_answers,
    )

    shutil.copytree(REPO_ROOT / "profile", tmp_path / "profile")

    assert parse_answer_scalar("true") is True
    assert parse_answer_scalar("False") is False
    assert parse_answer_scalar("null") is None
    assert parse_answer_scalar("200000") == 200000
    assert parse_answer_scalar("United States") == "United States"

    # Default repo profile has all 6 required onboarding fields set
    loaded = load_application_answers(tmp_path)
    assert get_missing_onboarding_answers(loaded) == []

    # Nulling sponsorship + non_compete surfaces them immediately
    cleared = update_application_answers(
        {
            "work_authorization.requires_sponsorship": None,
            "legal": {"non_compete": None, "arbitration_agreement": None},
        },
        repo_root=tmp_path,
    )
    missing = {m["field"] for m in get_missing_onboarding_answers(cleared)}
    assert missing == {
        "work_authorization.requires_sponsorship",
        "legal.non_compete",
        "legal.arbitration_agreement",
    }

    # Restoring via dotted keys passes strict validation and persists cleanly
    restored = update_application_answers(
        {
            "work_authorization.requires_sponsorship": False,
            "legal.non_compete": False,
            "legal.arbitration_agreement": True,
        },
        repo_root=tmp_path,
    )
    assert get_missing_onboarding_answers(restored) == []
    reloaded = load_application_answers(tmp_path)
    assert reloaded.work_authorization.requires_sponsorship is False
    assert reloaded.legal.non_compete is False
    assert reloaded.legal.arbitration_agreement is True

    # Invalid section or unknown field fails closed loudly
    with pytest.raises(ValueError, match="Unknown application_answers section"):
        update_application_answers({"bogus.field": True}, repo_root=tmp_path)
    with pytest.raises(ValidationError):
        update_application_answers({"legal.unknown_flag": True}, repo_root=tmp_path)
