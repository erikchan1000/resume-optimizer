"""End-to-end unit and integration tests for JobSwarm deterministic gates."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from jobswarm import get_repo_root
from jobswarm.db import DEFAULT_TEST_DATABASE_URL, JobSwarmDB
from jobswarm.egress import PaceError, pace_host
from jobswarm.ingest import (
    RawJobPosting,
    ingest_postings,
    parse_ashby_payload,
    parse_greenhouse_payload,
    parse_lever_payload,
)
from jobswarm.models import (
    TailoredBullet,
    TailoredEducation,
    TailoredExperience,
    TailoredProject,
    TailoredResume,
)
from jobswarm.profile import (
    find_unset_answer_fields,
    load_application_answers,
    load_boards,
    load_experience_bank,
    load_targeting,
)
from jobswarm.render import render_resume_docx, render_resume_pdf
from jobswarm.scope import evaluate_scope
from jobswarm.untrusted import wrap_untrusted
from jobswarm.verify import verify_tailored_resume


def _build_valid_tailored_resume() -> TailoredResume:
    bank = load_experience_bank()
    return TailoredResume(
        target_company="Kalshi",
        target_role="Software Engineer",
        summary_angle="Low-latency trading infrastructure, Go/TypeScript microservices, and distributed checkout systems.",
        contact=bank.contact,
        experience=[
            TailoredExperience(
                experience_id=e.id,
                company=e.company,
                location=e.location,
                dates=e.dates,
                role=e.role,
                tech_stack=e.tech_stack,
                bullets=[TailoredBullet(text=b.text, source_ids=[b.id]) for b in e.bullets],
            )
            for e in bank.experience
        ],
        projects=[
            TailoredProject(
                project_id=p.id,
                title=p.title,
                tech_stack=p.tech_stack,
                url=p.url,
                bullets=[TailoredBullet(text=b.text, source_ids=[b.id]) for b in p.bullets],
            )
            for p in bank.projects
        ],
        skills=bank.skills,
        education=[
            TailoredEducation(
                education_id=ed.id,
                school=ed.school,
                degree=ed.degree,
                dates=ed.dates,
                gpa=ed.gpa,
            )
            for ed in bank.education
        ],
        matched_keywords=["Go", "TypeScript", "Python", "Rust", "AWS"],
        missing_keywords=["Terraform"],
    )


def test_profile_files_load_strictly() -> None:
    bank = load_experience_bank()
    answers = load_application_answers()
    policy = load_targeting()
    boards = load_boards()

    assert bank.contact.name == "Erik Chan"
    assert bank.education[0].degree == "B.A. Economics"
    assert answers.identity.postal_code == "95132"
    assert answers.employment.earliest_start_date == "2027-01-05"
    assert len(bank.experience) == 4
    assert len(bank.projects) == 0
    assert policy.submit_policy.default_mode == "stage"
    assert len(boards.boards) >= 8
    unset = find_unset_answer_fields(answers)
    assert "identity.postal_code" not in unset
    assert "employment.earliest_start_date" not in unset
    assert "legal.finra_oba" in unset
    assert "work_authorization.authorized_in_us" not in unset


def test_untrusted_boundary_uses_fresh_nonces_and_strips_controls() -> None:
    a = wrap_untrusted("jd", "Hello\x00World")
    b = wrap_untrusted("jd", "Hello\x00World")
    assert "\x00" not in a
    assert "<<<UNTRUSTED_JD_DATA nonce=" in a
    assert "<<<END_UNTRUSTED_JD_DATA nonce=" in a
    assert a != b


def test_scope_gate_enforces_blocklist_titles_locations_and_cooldown() -> None:
    policy = load_targeting()

    ok = evaluate_scope(
        company="Kalshi",
        title="Software Engineer, Backend",
        location="New York, NY",
        policy=policy,
    )
    assert ok.allowed is True
    assert ok.priority_boost is True

    blocked_company = evaluate_scope(
        company="Stackline",
        title="Senior Software Engineer",
        location="Seattle, WA",
        policy=policy,
    )
    assert blocked_company.allowed is False
    assert any("blocklist" in r for r in blocked_company.reasons)

    blocked_title = evaluate_scope(
        company="Stripe",
        title="Software Engineering Intern",
        location="Seattle, WA",
        policy=policy,
    )
    assert blocked_title.allowed is False

    blocked_loc = evaluate_scope(
        company="Stripe",
        title="Software Engineer",
        location="London, UK Only",
        policy=policy,
    )
    assert blocked_loc.allowed is False

    cooldown = evaluate_scope(
        company="Stripe",
        title="Software Engineer",
        location="Seattle, WA",
        policy=policy,
        recently_applied=True,
    )
    assert cooldown.allowed is False


def test_ats_parsers_greenhouse_lever_ashby() -> None:
    gh = parse_greenhouse_payload(
        "Stripe",
        {
            "jobs": [
                {
                    "id": 101,
                    "title": "Backend Software Engineer",
                    "location": {"name": "Seattle, WA"},
                    "absolute_url": "https://boards.greenhouse.io/stripe/jobs/101",
                    "content": "<p>Build distributed systems in <b>Go</b>.</p>",
                    "departments": [{"name": "Engineering"}],
                }
            ]
        },
    )
    assert len(gh) == 1
    assert gh[0].external_id == "101"
    assert "Build distributed systems in" in gh[0].jd_text

    lv = parse_lever_payload(
        "Kalshi",
        [
            {
                "id": "abc-1",
                "text": "Full Stack Engineer",
                "hostedUrl": "https://jobs.lever.co/kalshi/abc-1",
                "categories": {"location": "New York, NY", "team": "Core"},
                "descriptionPlain": "Trading exchange platform.",
                "lists": [{"text": "Requirements", "content": "<li>Go and TypeScript</li>"}],
            }
        ],
    )
    assert len(lv) == 1
    assert "Go and TypeScript" in lv[0].jd_text

    ash = parse_ashby_payload(
        "Linear",
        {
            "jobs": [
                {
                    "id": "lin-9",
                    "title": "Product Software Engineer",
                    "location": "US",
                    "isRemote": True,
                    "jobUrl": "https://jobs.ashbyhq.com/linear/lin-9",
                    "descriptionPlain": "Craft fast tools in TypeScript.",
                }
            ]
        },
    )
    assert len(ash) == 1
    assert "Remote" in ash[0].location


def test_truth_verifier_accepts_grounded_and_rejects_fabrications() -> None:
    bank = load_experience_bank()
    valid = _build_valid_tailored_resume()
    report = verify_tailored_resume(valid, bank)
    assert report.ok is True, report.errors

    # 1. Rejects fabricated metric (85% across 12 regions not in exp-chartflow-1)
    bad_metric = valid.model_copy(deep=True)
    bad_metric.experience[0].bullets[0] = TailoredBullet(
        text="Led a 3-engineer team across a 3-repo HIPAA platform, reducing latency by 85% across 12 regions.",
        source_ids=["exp-chartflow-1"],
    )
    r_metric = verify_tailored_resume(bad_metric, bank)
    assert r_metric.ok is False
    assert any("Ungrounded numeric claim" in e.message for e in r_metric.errors)

    # 2. Rejects altered company/dates
    bad_dates = valid.model_copy(deep=True)
    bad_dates.experience[0].dates = "Jan 2022 - Present"
    r_dates = verify_tailored_resume(bad_dates, bank)
    assert r_dates.ok is False
    assert any("Immutable field 'dates'" in e.message for e in r_dates.errors)

    # 3. Rejects invalid source_id
    bad_sid = valid.model_copy(deep=True)
    bad_sid.experience[0].bullets[0].source_ids = ["exp-fake-99"]
    r_sid = verify_tailored_resume(bad_sid, bank)
    assert r_sid.ok is False
    assert any("Invalid source_id" in e.message for e in r_sid.errors)

    # 4. Rejects unverified skill not in experience_bank.yaml
    bad_skill = valid.model_copy(deep=True)
    bad_skill.skills["Languages"] = [*bad_skill.skills["Languages"], "COBOL"]
    r_skill = verify_tailored_resume(bad_skill, bank)
    assert r_skill.ok is False
    assert any("COBOL" in e.message for e in r_skill.errors)


def test_render_pdf_exact_one_page_and_docx(tmp_path: Path) -> None:
    resume = _build_valid_tailored_resume()
    layout = render_resume_pdf(resume, tmp_path, allow_orphans=True)
    assert layout.ok is True, layout.errors
    assert layout.page_count == 1
    assert layout.extracted_char_count > 1000
    assert Path(layout.pdf_path).is_file()
    assert Path(layout.png_path).is_file()

    docx_path = render_resume_docx(resume, tmp_path / "Erik_Chan_Resume.docx")
    assert docx_path.is_file()
    assert docx_path.stat().st_size > 5000


def test_dual_graph_lifecycle_side_questions_lessons_and_egress(tmp_path: Path) -> None:
    policy = load_targeting()
    jd_path = get_repo_root() / "tests" / "fixtures" / "kalshi-job-description.txt"
    jd_text = jd_path.read_text(encoding="utf-8")

    with JobSwarmDB(dsn=DEFAULT_TEST_DATABASE_URL, repo_root=tmp_path) as db:
        with db.conn.transaction():
            db.conn.execute(
                "TRUNCATE TABLE host_hits, lessons, "
                "side_questions, artifacts, application_events, applications, "
                "dedupe_aliases, jobs, companies, job_boards, targeting_filters "
                "RESTART IDENTITY CASCADE"
            )
        posting = RawJobPosting(
            company="Kalshi",
            provider="lever",
            external_id="kalshi-swe-1",
            title="Software Engineer",
            location="New York, NY",
            url="https://jobs.lever.co/kalshi/kalshi-swe-1",
            jd_text=jd_text,
            raw_metadata={"fixture": True},
        )
        # First ingest inserts; second ingest deduplicates
        s1 = ingest_postings([posting], db=db, policy=policy)
        s2 = ingest_postings([posting], db=db, policy=policy)
        assert s1["inserted"] == 1 and s1["in_scope"] == 1
        assert s2["duplicates"] == 1 and s2["inserted"] == 0

        jid = s1["new_job_ids"][0]
        triage = db.save_triage(
            jid,
            score=9.1,
            rationale="Direct overlap with HFT market data pipeline and Go/TS distributed systems.",
            matched_keywords=["Go", "TypeScript", "trading", "low-latency"],
            missing_keywords=["FIX protocol"],
            min_score=policy.thresholds.min_triage_score,
        )
        assert triage["status"] == "triaged"

        # Side-question handoff
        q = db.add_side_question(
            jid,
            category="missing_profile",
            question="Are you authorized to work in the United States?",
        )
        assert q["status"] == "open"
        open_qs = db.list_side_questions(status="open")
        assert len(open_qs) == 1
        db.answer_side_question(q["question_id"], "Yes")
        assert len(db.list_side_questions(status="open")) == 0

        # Evidence-gated lessons (ARTEX RSI Loop B)
        l1 = db.add_lesson(
            kind="positive",
            cue="Fintech / exchange backend roles",
            action="Lead with Real-Time Trading Infrastructure and Stackline checkout reliability.",
            evidence_ref=f"job:{jid}",
            scope_company="Kalshi",
        )
        l2 = db.add_lesson(
            kind="positive",
            cue="Fintech / exchange backend roles",
            action="Lead with Real-Time Trading Infrastructure and Stackline checkout reliability.",
            evidence_ref="job:999",
            scope_company="Kalshi",
        )
        assert l2["deduplicated"] is True
        assert l2["support_count"] == 2
        db.set_lesson_status(l1["lesson_id"], "adopted")

        bundle = db.get_job_bundle(jid)
        assert "<<<UNTRUSTED_JOB_DESCRIPTION_DATA nonce=" in bundle["jd_untrusted"]
        assert "<<<UNTRUSTED_LESSONS_DATA nonce=" in bundle["lessons_block"]
        assert "Lead with Real-Time Trading Infrastructure" in bundle["lessons_block"]

        # Egress host pacing: minimum spacing is enforced when wait=False
        tight_policy = policy.model_copy(deep=True)
        tight_policy.thresholds.min_host_delay_seconds = 60.0
        pace_host(db, "https://jobs.lever.co/a", tight_policy, wait=False)
        with pytest.raises(PaceError):
            pace_host(db, "https://jobs.lever.co/b", tight_policy, wait=False)
