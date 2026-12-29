"""Definitive Pydantic contracts for profile data, tailored resumes, and gates."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ContactInfo(StrictModel):
    name: str
    email: str
    phone: str
    location: str
    linkedin: str
    github: str
    website: str | None = None


class BulletSource(StrictModel):
    id: str
    text: str
    tags: list[str] = Field(default_factory=list)
    metrics: list[str] = Field(default_factory=list)


class ExperienceItem(StrictModel):
    id: str
    company: str
    location: str
    dates: str
    role: str
    tech_stack: list[str]
    bullets: list[BulletSource]


class ProjectItem(StrictModel):
    id: str
    title: str
    tech_stack: list[str]
    url: str | None = None
    bullets: list[BulletSource]


class EducationItem(StrictModel):
    id: str
    school: str
    degree: str | None = None
    dates: str
    gpa: str | None = None


class ExperienceBank(StrictModel):
    contact: ContactInfo
    experience: list[ExperienceItem]
    projects: list[ProjectItem]
    skills: dict[str, list[str]]
    education: list[EducationItem]


class IdentityAnswers(StrictModel):
    first_name: str
    last_name: str
    full_name: str
    email: str
    phone: str
    city: str
    state: str
    state_code: str
    country: str
    passport_country: str | None = None
    postal_code: str | None = None
    linkedin: str
    github: str
    website: str | None = None


class EmploymentAnswers(StrictModel):
    current_company: str
    current_title: str
    years_of_experience: int
    notice_period: str
    earliest_start_date: str | None = None


class WorkAuthAnswers(StrictModel):
    us_citizen: bool | None = None
    authorized_in_us: bool | None = None
    requires_sponsorship: bool | None = None
    willing_to_relocate: bool | None = None


class CompensationAnswers(StrictModel):
    desired_base_usd: int | None = None
    desired_total_comp_usd: int | None = None


class EeoAnswers(StrictModel):
    gender: str | None = None
    race_ethnicity: str | None = None
    veteran_status: str | None = None
    disability_status: str | None = None


class StandardPromptAnswers(StrictModel):
    how_did_you_hear: str


class LegalDisclosureAnswers(StrictModel):
    non_compete: bool | None = None
    arbitration_agreement: bool | None = None
    finra_oba: bool | None = None
    government_official: bool | None = None


class ApplicationAnswers(StrictModel):
    identity: IdentityAnswers
    employment: EmploymentAnswers
    work_authorization: WorkAuthAnswers
    compensation: CompensationAnswers
    eeo_voluntary: EeoAnswers
    standard_prompts: StandardPromptAnswers
    legal: LegalDisclosureAnswers = Field(default_factory=LegalDisclosureAnswers)


class TitleRules(StrictModel):
    include_keywords: list[str]
    exclude_keywords: list[str]


class LocationRules(StrictModel):
    allow_remote: bool
    preferred_cities: list[str]
    exclude_locations: list[str]


class CompanyRules(StrictModel):
    blocklist: list[str]
    priority: list[str]


class ThresholdRules(StrictModel):
    min_triage_score: float = Field(ge=0.0, le=10.0)
    reapply_cooldown_days: int = Field(ge=0)
    max_applications_per_company: int = Field(default=3, ge=1)
    min_host_delay_seconds: float = Field(ge=0.0)


SubmitMode = Literal["dry-run", "stage", "auto"]


class SubmitPolicy(StrictModel):
    default_mode: SubmitMode


class TargetingPolicy(StrictModel):
    target_titles: TitleRules
    locations: LocationRules
    companies: CompanyRules
    thresholds: ThresholdRules
    submit_policy: SubmitPolicy


BoardProvider = Literal["greenhouse", "lever", "ashby", "rippling", "workable", "smartrecruiters"]


class BoardEntry(StrictModel):
    company: str
    provider: BoardProvider
    slug: str


class BoardsConfig(StrictModel):
    boards: list[BoardEntry]


class TailoredBullet(StrictModel):
    text: str = Field(min_length=10)
    source_ids: list[str] = Field(min_length=1)


class TailoredExperience(StrictModel):
    experience_id: str
    company: str
    location: str
    dates: str
    role: str
    tech_stack: list[str]
    bullets: list[TailoredBullet] = Field(min_length=1)


class TailoredProject(StrictModel):
    project_id: str
    title: str
    tech_stack: list[str]
    url: str | None = None
    bullets: list[TailoredBullet] = Field(min_length=1)


class TailoredEducation(StrictModel):
    education_id: str
    school: str
    degree: str | None = None
    dates: str
    gpa: str | None = None


class TailoredResume(StrictModel):
    target_company: str
    target_role: str
    summary_angle: str
    contact: ContactInfo
    experience: list[TailoredExperience] = Field(min_length=1)
    projects: list[TailoredProject] = Field(default_factory=list)
    skills: dict[str, list[str]]
    education: list[TailoredEducation] = Field(min_length=1)
    matched_keywords: list[str] = Field(default_factory=list)
    missing_keywords: list[str] = Field(default_factory=list)


class ScopeVerdict(StrictModel):
    allowed: bool
    reasons: list[str]
    priority_boost: bool = False


class VerificationIssue(StrictModel):
    severity: Literal["error", "warning"]
    field: str
    message: str


class VerificationReport(StrictModel):
    ok: bool
    errors: list[VerificationIssue]
    warnings: list[VerificationIssue]


class LayoutReport(StrictModel):
    ok: bool
    page_count: int
    extracted_char_count: int
    vertical_fill_pct: float
    orphan_lines: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    pdf_path: str
    png_path: str
    pdf_sha256: str
    errors: list[str]
