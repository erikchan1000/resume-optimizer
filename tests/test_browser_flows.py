"""Unit tests for static ATS flows, template resolution, and per-host browser profiles."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from jobswarm.browser import _profile_dir
from jobswarm.flows import (
    AtsFlow,
    FlowCustomQuestion,
    FlowStep,
    list_flows,
    load_flow,
    preflight_resolve_flow,
    resolve_template_value,
    save_flow,
)
from jobswarm.models import (
    ApplicationAnswers,
    CompensationAnswers,
    EeoAnswers,
    EmploymentAnswers,
    IdentityAnswers,
    StandardPromptAnswers,
    WorkAuthAnswers,
)


def _sample_answers(*, authorized_in_us: bool | None = None) -> ApplicationAnswers:
    return ApplicationAnswers(
        identity=IdentityAnswers(
            first_name="Erik",
            last_name="Chan",
            full_name="Erik Chan",
            email="erik@example.com",
            phone="(909) 555-0100",
            city="San Jose",
            state="California",
            state_code="CA",
            country="United States",
            postal_code=None,
            linkedin="https://www.linkedin.com/in/ErikChan01",
            github="https://github.com/erikchan1000",
            website="https://erikchan1000.github.io/threejs-portfolio/",
        ),
        employment=EmploymentAnswers(
            current_company="Chartflow",
            current_title="Co-Founder & CTO",
            years_of_experience=4,
            notice_period="2 weeks",
            earliest_start_date=None,
        ),
        work_authorization=WorkAuthAnswers(
            authorized_in_us=authorized_in_us,
            requires_sponsorship=None,
            willing_to_relocate=None,
        ),
        compensation=CompensationAnswers(),
        eeo_voluntary=EeoAnswers(),
        standard_prompts=StandardPromptAnswers(how_did_you_hear="Company Careers Page"),
    )


def _sample_flow(company: str = "Stripe") -> AtsFlow:
    return AtsFlow(
        provider="greenhouse",
        company=company,
        description="Greenhouse embedded application flow",
        default_frame_url="boards.greenhouse.io",
        custom_questions=[
            FlowCustomQuestion(key="why_company", label="Why do you want to work here?", required=True)
        ],
        steps=[
            FlowStep(id="open", action="goto", value="{{url}}"),
            FlowStep(id="first_name", action="fill", selector="#first_name", value="{{identity.first_name}}"),
            FlowStep(id="resume", action="upload_resume", selector="input[type='file']"),
            FlowStep(id="why", action="fill", selector="#why", value="{{custom.why_company}}"),
            FlowStep(id="halt", action="stop_before_submit"),
        ],
    )


def test_ats_flow_schema_validation() -> None:
    flow = _sample_flow()
    assert flow.schema_version == 1
    assert len(flow.steps) == 5

    # Missing selector on fill must fail
    with pytest.raises(ValidationError):
        FlowStep(id="bad_fill", action="fill", value="x")

    # upload_resume with trigger_selector is valid without selector
    step = FlowStep(id="chooser", action="upload_resume", trigger_selector="button.upload")
    assert step.trigger_selector == "button.upload"

    # upload_resume without selector or trigger_selector must fail
    with pytest.raises(ValidationError):
        FlowStep(id="bad_upload", action="upload_resume")

    # Extra unknown fields are rejected by StrictModel
    with pytest.raises(ValidationError):
        AtsFlow.model_validate({**flow.model_dump(), "unexpected_field": 123})

    # Empty steps list must fail
    with pytest.raises(ValidationError):
        AtsFlow(provider="ashby", company="Temporal", steps=[])


def test_template_resolution_and_fail_closed_nulls(tmp_path: Path) -> None:
    pdf = tmp_path / "resume.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    answers = _sample_answers(authorized_in_us=None)

    resolved, missing = resolve_template_value(
        "Hi {{identity.first_name}} ({{identity.email}})",
        answers=answers,
        url="https://boards.greenhouse.io/stripe/jobs/1",
        resume_pdf_path=pdf,
    )
    assert resolved == "Hi Erik (erik@example.com)"
    assert missing == []

    # Null profile field fails closed
    val_null, missing_null = resolve_template_value(
        "{{work_authorization.authorized_in_us}}",
        answers=answers,
    )
    assert val_null is None
    assert missing_null == ["work_authorization.authorized_in_us"]

    # Non-null boolean preserves bool type for `check` steps
    answers_auth = _sample_answers(authorized_in_us=True)
    val_bool, missing_bool = resolve_template_value(
        "{{work_authorization.authorized_in_us}}",
        answers=answers_auth,
    )
    assert val_bool is True
    assert missing_bool == []


def test_preflight_detects_missing_custom_and_skips_optional(tmp_path: Path) -> None:
    pdf = tmp_path / "resume.pdf"
    pdf.write_bytes(b"%PDF-1.4")
    answers = _sample_answers(authorized_in_us=None)

    flow = AtsFlow(
        provider="ashby",
        company="Temporal",
        custom_questions=[FlowCustomQuestion(key="why_company", label="Why Temporal?", required=True)],
        steps=[
            FlowStep(id="open", action="goto", value="{{url}}"),
            FlowStep(
                id="opt_postal",
                action="fill",
                selector="#postal",
                value="{{identity.postal_code}}",
                optional=True,
            ),
            FlowStep(
                id="req_auth",
                action="check",
                selector="#auth",
                value="{{work_authorization.authorized_in_us}}",
                optional=False,
            ),
            FlowStep(id="why", action="fill", selector="#why", value="{{custom.why_company}}"),
            FlowStep(id="halt", action="stop_before_submit"),
        ],
    )

    _, missing, needs_custom = preflight_resolve_flow(
        flow,
        answers=answers,
        custom_answers={},
        url="https://jobs.ashbyhq.com/temporal/123",
        resume_pdf_path=pdf,
    )
    assert "identity.postal_code" not in missing
    assert "work_authorization.authorized_in_us" in missing
    assert "custom.why_company" in missing
    assert needs_custom is True


def test_save_load_and_default_fallback(tmp_path: Path) -> None:
    default_flow = _sample_flow(company="_default")
    stripe_flow = _sample_flow(company="Stripe")

    default_path = save_flow(default_flow, repo_root=tmp_path)
    stripe_path = save_flow(stripe_flow, repo_root=tmp_path)

    assert default_path.name == "_default.json"
    assert stripe_path.name == "stripe.json"

    loaded_stripe = load_flow("greenhouse", "Stripe", repo_root=tmp_path)
    assert loaded_stripe is not None
    assert loaded_stripe[0].company == "Stripe"
    assert loaded_stripe[1] == stripe_path

    # Unknown company falls back to provider/_default.json
    loaded_fallback = load_flow("greenhouse", "Databricks", repo_root=tmp_path)
    assert loaded_fallback is not None
    assert loaded_fallback[0].company == "_default"
    assert loaded_fallback[1] == default_path

    # Provider without any flow returns None
    assert load_flow("lever", "Netflix", repo_root=tmp_path) is None

    flows = list_flows(repo_root=tmp_path)
    assert len(flows) == 2
    assert {f["company"] for f in flows} == {"_default", "Stripe"}


def test_per_host_profile_dir_isolation(tmp_path: Path) -> None:
    gh_dir = _profile_dir(tmp_path, "boards.greenhouse.io")
    ashby_dir = _profile_dir(tmp_path, "jobs.ashbyhq.com")
    default_dir = _profile_dir(tmp_path, None)

    assert gh_dir != ashby_dir
    assert gh_dir.parent == tmp_path / ".playwright-profiles"
    assert gh_dir.name == "boards.greenhouse.io"
    assert ashby_dir.name == "jobs.ashbyhq.com"
    assert default_dir.name == "_default"
    assert gh_dir.is_dir()
    assert ashby_dir.is_dir()
