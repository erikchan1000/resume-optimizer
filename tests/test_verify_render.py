"""Unit tests for verifier loopholes, semantic diff, and PDF layout metrics."""

from __future__ import annotations

from pathlib import Path

import fitz

from jobswarm.models import (
    BoardEntry,
    BulletSource,
    ContactInfo,
    EducationItem,
    ExperienceBank,
    ExperienceItem,
    ProjectItem,
    TailoredBullet,
    TailoredEducation,
    TailoredExperience,
    TailoredProject,
    TailoredResume,
)
from jobswarm.verify import build_semantic_diff, verify_pdf_layout, verify_tailored_resume


def _make_bank() -> ExperienceBank:
    return ExperienceBank(
        contact=ContactInfo(
            name="Erik Chan",
            email="erik@example.com",
            phone="555-0100",
            location="Los Angeles, CA",
            linkedin="https://linkedin.com/in/erik",
            github="https://github.com/erik",
        ),
        experience=[
            ExperienceItem(
                id="exp-1",
                company="Chartflow",
                location="Los Angeles, CA",
                dates="2024 - Present",
                role="Software Engineer",
                tech_stack=["Go", "Python", "PostgreSQL"],
                bullets=[
                    BulletSource(
                        id="exp-1-b1",
                        text="Built a 3-repo billing service in Go handling 600,000+ monthly requests with 40% lower latency and 100ms p99.",
                        metrics=["600,000+", "40%", "100ms"],
                    ),
                    BulletSource(
                        id="exp-1-b2",
                        text="Led a 3-engineer migration of clinical pipelines to Temporal workflows.",
                        metrics=["3-engineer"],
                    ),
                ],
            ),
            ExperienceItem(
                id="exp-2",
                company="Stackline",
                location="Seattle, WA",
                dates="2022 - 2024",
                role="Software Engineer",
                tech_stack=["TypeScript", "Node.js"],
                bullets=[
                    BulletSource(
                        id="exp-2-b1",
                        text="Implemented checkout APIs with idempotency keys.",
                        metrics=[],
                    ),
                ],
            ),
        ],
        projects=[
            ProjectItem(
                id="proj-1",
                title="JobSwarm",
                tech_stack=["Python", "Playwright"],
                url="https://github.com/erik/jobswarm",
                bullets=[
                    BulletSource(
                        id="proj-1-b1",
                        text="Automated ATS form inspection across 3 boards.",
                        metrics=["3"],
                    ),
                ],
            ),
        ],
        skills={
            "Languages": ["Go", "Python", "TypeScript"],
            "Infra": ["PostgreSQL", "Temporal", "Docker", "Kubernetes"],
        },
        education=[
            EducationItem(
                id="edu-1",
                school="University of California, Riverside",
                degree="B.S. Computer Science",
                dates="2018 - 2022",
                gpa="3.91",
            ),
        ],
    )


def _make_tailored(bank: ExperienceBank) -> TailoredResume:
    return TailoredResume(
        target_company="Ramp",
        target_role="Senior Software Engineer",
        summary_angle="Backend systems",
        contact=bank.contact,
        experience=[
            TailoredExperience(
                experience_id="exp-1",
                company=bank.experience[0].company,
                location=bank.experience[0].location,
                dates=bank.experience[0].dates,
                role=bank.experience[0].role,
                tech_stack=["go", "Python"],
                bullets=[
                    TailoredBullet(
                        text="Built a 3-repo billing service in Go handling 600,000+ monthly requests with 40% lower latency and 100ms p99.",
                        source_ids=["exp-1-b1"],
                    ),
                ],
            ),
        ],
        projects=[
            TailoredProject(
                project_id="proj-1",
                title=bank.projects[0].title,
                tech_stack=["Python"],
                url=bank.projects[0].url,
                bullets=[
                    TailoredBullet(
                        text="Automated ATS form inspection across 3 boards.",
                        source_ids=["proj-1-b1"],
                    ),
                ],
            ),
        ],
        skills={"Languages": ["Go", "Python"]},
        education=[
            TailoredEducation(
                education_id="edu-1",
                school=bank.education[0].school,
                degree=bank.education[0].degree,
                dates=bank.education[0].dates,
                gpa=bank.education[0].gpa,
            ),
        ],
    )


def test_board_provider_literal_supports_new_providers() -> None:
    for provider in ("greenhouse", "lever", "ashby", "rippling", "workable", "smartrecruiters"):
        entry = BoardEntry(company="Acme", provider=provider, slug="acme")
        assert entry.provider == provider


def test_tech_stack_fabrication_rejected_for_experience_and_project() -> None:
    bank = _make_bank()
    tailored = _make_tailored(bank)
    tailored.experience[0].tech_stack = ["Go", "Rust"]
    tailored.projects[0].tech_stack = ["Python", "Kubernetes"]

    report = verify_tailored_resume(tailored, bank)
    assert not report.ok
    fields = {issue.field for issue in report.errors}
    assert "experience[0].tech_stack" in fields
    assert "projects[0].tech_stack" in fields


def test_duplicate_experience_and_project_ids_rejected() -> None:
    bank = _make_bank()
    tailored = _make_tailored(bank)
    tailored.experience.append(tailored.experience[0].model_copy(deep=True))
    tailored.projects.append(tailored.projects[0].model_copy(deep=True))

    report = verify_tailored_resume(tailored, bank)
    assert not report.ok
    fields = {issue.field for issue in report.errors}
    assert "experience[1].experience_id" in fields
    assert "projects[1].project_id" in fields


def test_unit_aware_number_grounding_rejects_mismatched_units() -> None:
    bank = _make_bank()
    tailored = _make_tailored(bank)

    # 3x and 3M must NOT match 3-repo or 3-engineer; 100s must NOT match 100ms.
    tailored.experience[0].bullets = [
        TailoredBullet(
            text="Delivered 3x faster billing for 3M users with 100s SLA across services.",
            source_ids=["exp-1-b1", "exp-1-b2"],
        ),
    ]
    report = verify_tailored_resume(tailored, bank)
    assert not report.ok
    msg = report.errors[0].message
    assert "3x" in msg
    assert "3m" in msg
    assert "100s" in msg


def test_build_semantic_diff_surfaces_added_and_dropped_words() -> None:
    bank = _make_bank()
    tailored = _make_tailored(bank)
    tailored.experience[0].bullets = [
        TailoredBullet(
            text="Built an AI billing service in Go with strict data consistency across distributed workloads handling 600,000+ monthly requests with 40% lower latency and 100ms p99.",
            source_ids=["exp-1-b1"],
        ),
    ]

    diffs = build_semantic_diff(tailored, bank)
    assert len(diffs) == 2
    exp_diff = diffs[0]
    assert exp_diff["section"] == "experience"
    assert exp_diff["entry_id"] == "exp-1"
    assert exp_diff["source_ids"] == ["exp-1-b1"]
    assert "ai" in exp_diff["added_words"]
    assert "strict" in exp_diff["added_words"]
    assert "distributed" in exp_diff["added_words"]
    assert "workloads" in exp_diff["added_words"]
    assert "3-repo" in exp_diff["dropped_words"]


def _write_synthetic_pdf(
    pdf_path: Path,
    *,
    bottom_y: float,
    include_orphan: bool = False,
) -> None:
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    filler = (
        "• Engineered distributed Go microservices and PostgreSQL pipelines "
        "processing 600,000+ daily requests with automated CI verification."
    )
    page.insert_text((36, 48), "Erik Chan — Software Engineer", fontsize=11)
    page.insert_text((36, 72), filler, fontsize=10)
    if include_orphan:
        # Insert a multi-line block whose wrapped continuation line has <= 3 words and < 28% width
        page.insert_textbox(
            fitz.Rect(36, 100, 576, 160),
            "• Architected low-latency financial automation pipelines across multi-tenant clusters "
            "ensuring strict idempotency and sub-second failover.",
            fontsize=10,
        )
    page.insert_text((36, bottom_y), filler, fontsize=10)
    doc.save(str(pdf_path))
    doc.close()


def test_verify_pdf_layout_vertical_fill_warnings_and_orphan_lines(tmp_path: Path) -> None:
    # 1. Under-filled (< 82.0%)
    under_pdf = tmp_path / "under.pdf"
    _write_synthetic_pdf(under_pdf, bottom_y=550.0, include_orphan=False)
    under_report = verify_pdf_layout(under_pdf, tmp_path / "under.png")
    assert under_report.ok
    assert under_report.vertical_fill_pct < 82.0
    assert any("< 82.0%" in w for w in under_report.warnings)

    # 2. Well-filled (88%-95%) with an orphan wrap line fails by default
    good_pdf = tmp_path / "good.pdf"
    _write_synthetic_pdf(good_pdf, bottom_y=710.0, include_orphan=True)
    good_report = verify_pdf_layout(good_pdf, tmp_path / "good.png")
    assert not good_report.ok
    assert 82.0 <= good_report.vertical_fill_pct <= 96.5
    assert good_report.orphan_lines
    assert any("orphan" in e.lower() for e in good_report.errors)

    # 3. Over-filled (> 96.5%)
    over_pdf = tmp_path / "over.pdf"
    _write_synthetic_pdf(over_pdf, bottom_y=775.0, include_orphan=False)
    over_report = verify_pdf_layout(over_pdf, tmp_path / "over.png")
    assert over_report.ok
    assert over_report.vertical_fill_pct > 96.5
    assert any("> 96.5%" in w for w in over_report.warnings)


def test_quoted_skill_category_keys_rejected() -> None:
    bank = _make_bank().model_copy(
        update={
            "skills": {
                "Languages": ["Go", "Python", "TypeScript"],
                "Distributed Systems & Infra": ["PostgreSQL", "Temporal", "Docker", "Kubernetes"],
            }
        }
    )
    tailored = _make_tailored(bank)
    tailored.skills = {
        "Languages": ["Go", "Python"],
        '"Distributed Systems & Infra"': ["PostgreSQL", "Temporal"],
        "'Languages'": ["TypeScript"],
    }

    report = verify_tailored_resume(tailored, bank)
    assert not report.ok
    by_field = {issue.field: issue.message for issue in report.errors}
    assert 'skills."Distributed Systems & Infra"' in by_field
    assert "quote" in by_field['skills."Distributed Systems & Infra"'].lower()
    assert "yaml" in by_field['skills."Distributed Systems & Infra"'].lower()
    assert "skills.'Languages'" in by_field
    assert "quote" in by_field["skills.'Languages'"].lower()


def test_unknown_skill_category_keys_rejected() -> None:
    bank = _make_bank()
    tailored = _make_tailored(bank)
    tailored.skills = {
        "Languages": ["Go", "Python"],
        "Infrastructure": ["Docker", "Kubernetes"],
        "Invented Category": ["PostgreSQL"],
    }

    report = verify_tailored_resume(tailored, bank)
    assert not report.ok
    by_field = {issue.field: issue.message for issue in report.errors}
    assert "skills.Infrastructure" in by_field
    assert "canonical" in by_field["skills.Infrastructure"].lower()
    assert "skills.Invented Category" in by_field
    assert "canonical" in by_field["skills.Invented Category"].lower()


def test_canonical_skill_category_keys_accepted() -> None:
    bank = _make_bank().model_copy(
        update={
            "skills": {
                "Languages": ["Go", "Python", "TypeScript"],
                "Distributed Systems & Infra": ["PostgreSQL", "Temporal", "Docker", "Kubernetes"],
                "Frameworks & AI Systems": ["Playwright"],
            }
        }
    )
    tailored = _make_tailored(bank)
    tailored.skills = {
        "Languages": ["Go", "Python"],
        "Distributed Systems & Infra": ["PostgreSQL", "Temporal"],
        "Frameworks & AI Systems": ["Playwright"],
    }

    report = verify_tailored_resume(tailored, bank)
    assert report.ok, report.errors


def test_verify_pdf_layout_rejects_orphans_unless_allowed(tmp_path: Path) -> None:
    orphan_pdf = tmp_path / "orphan.pdf"
    _write_synthetic_pdf(orphan_pdf, bottom_y=710.0, include_orphan=True)

    strict_report = verify_pdf_layout(orphan_pdf, tmp_path / "orphan_strict.png")
    assert not strict_report.ok
    assert strict_report.orphan_lines
    assert any("orphan" in e.lower() for e in strict_report.errors)
    assert not any("orphan" in w.lower() for w in strict_report.warnings)

    explicit_strict = verify_pdf_layout(
        orphan_pdf, tmp_path / "orphan_explicit_strict.png", allow_orphans=False
    )
    assert not explicit_strict.ok
    assert any("orphan" in e.lower() for e in explicit_strict.errors)

    allowed_report = verify_pdf_layout(
        orphan_pdf, tmp_path / "orphan_allowed.png", allow_orphans=True
    )
    assert allowed_report.ok
    assert allowed_report.orphan_lines
    assert not any("orphan" in e.lower() for e in allowed_report.errors)
    assert any("orphan" in w.lower() for w in allowed_report.warnings)


def test_render_omits_per_role_tech_stack_subtitles(tmp_path: Path) -> None:
    import html as _html

    from docx import Document

    from jobswarm.render import render_resume_docx, render_resume_html

    bank = _make_bank()
    tailored = _make_tailored(bank)
    role = tailored.experience[0].role
    stack_str = ", ".join(tailored.experience[0].tech_stack)

    html_out = render_resume_html(tailored)
    assert f'<span class="role">{_html.escape(role, quote=True)}</span>' in html_out
    assert f"| {_html.escape(stack_str, quote=True)}" not in html_out

    docx_path = render_resume_docx(tailored, tmp_path / "resume.docx")
    doc = Document(str(docx_path))
    texts = [p.text for p in doc.paragraphs]
    assert role in texts
    assert not any(f"{role} |" in t for t in texts)


def test_verify_pdf_layout_does_not_flag_short_role_title_as_orphan(tmp_path: Path) -> None:
    pdf_path = tmp_path / "role_header.pdf"
    doc = fitz.open()
    page = doc.new_page(width=612, height=792)
    page.insert_text((36, 48), "Chartflow | Rowland Heights, CA", fontsize=10)
    page.insert_text((490, 48), "Apr 2026 - Present", fontsize=9)
    page.insert_text((36, 62), "Co-Founder & CTO", fontsize=9)
    filler = (
        "• Engineered distributed Go microservices and PostgreSQL pipelines "
        "processing 600,000+ daily requests with automated CI verification."
    )
    page.insert_text((36, 90), filler, fontsize=10)
    page.insert_text((36, 700), filler, fontsize=10)
    doc.save(str(pdf_path))
    doc.close()

    report = verify_pdf_layout(pdf_path, tmp_path / "role_header.png", allow_orphans=False)
    assert report.ok, report.errors
    assert "Co-Founder & CTO" not in report.orphan_lines
