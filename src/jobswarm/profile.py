"""Strict loaders and atomic updaters for canonical YAML profile files."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path
from typing import Any

import yaml

from jobswarm import get_repo_root
from jobswarm.models import (
    ApplicationAnswers,
    BoardsConfig,
    ExperienceBank,
    TargetingPolicy,
)

ONBOARDING_APPLICATION_QUESTIONS: tuple[dict[str, Any], ...] = (
    {
        "field": "work_authorization.us_citizen",
        "section": "work_authorization",
        "key": "us_citizen",
        "value_type": "boolean",
        "required_for_onboarding": True,
        "question": "Are you a United States citizen (and therefore a U.S. Person under ITAR/EAR export controls)?",
        "help": "Used for U.S. citizenship, U.S. Person (ITAR/EAR), FedRAMP, CJIS, and work-authorization status dropdowns.",
    },
    {
        "field": "work_authorization.authorized_in_us",
        "section": "work_authorization",
        "key": "authorized_in_us",
        "value_type": "boolean",
        "required_for_onboarding": True,
        "question": "Are you legally authorized to work in the United States?",
        "help": "Used for US work-authorization and employment-eligibility ATS questions.",
    },
    {
        "field": "work_authorization.requires_sponsorship",
        "section": "work_authorization",
        "key": "requires_sponsorship",
        "value_type": "boolean",
        "required_for_onboarding": True,
        "question": "Will you now or in the future require employer visa/immigration sponsorship to work in the United States?",
        "help": "Evaluated with strict polarity before generic work-authorization checks (never inverted).",
    },
    {
        "field": "work_authorization.willing_to_relocate",
        "section": "work_authorization",
        "key": "willing_to_relocate",
        "value_type": "boolean",
        "required_for_onboarding": True,
        "question": "Are you willing to relocate or work from other US hiring hubs when a role requires it?",
        "help": "Used when intersecting ATS office/hub selectors with a role's open locations.",
    },
    {
        "field": "identity.passport_country",
        "section": "identity",
        "key": "passport_country",
        "value_type": "string",
        "required_for_onboarding": True,
        "question": "What is your passport country / country of citizenship?",
        "help": "Required by global ATS forms (e.g. Ashby/Supabase) and never guessed when null.",
    },
    {
        "field": "legal.non_compete",
        "section": "legal",
        "key": "non_compete",
        "value_type": "boolean",
        "required_for_onboarding": True,
        "question": "Are you currently subject to any non-compete or non-solicitation agreement that would restrict accepting a new role?",
        "help": "Fail-closed legal disclosure on ATS boards (e.g. Airbnb); set false if not subject to a non-compete.",
    },
    {
        "field": "legal.arbitration_agreement",
        "section": "legal",
        "key": "arbitration_agreement",
        "value_type": "boolean",
        "required_for_onboarding": True,
        "question": "Are you willing to acknowledge and agree to standard candidate arbitration agreements during ATS submission?",
        "help": "Fail-closed legal disclosure on ATS boards (e.g. Roblox, OpenAI); set true to auto-acknowledge or leave null to review manually.",
    },
    {
        "field": "legal.finra_oba",
        "section": "legal",
        "key": "finra_oba",
        "value_type": "boolean",
        "required_for_onboarding": False,
        "question": "Do you have any FINRA / broker-dealer Outside Business Activities (OBA) to disclose? (Leave null to review case-by-case.)",
        "help": "Optional; leaving null keeps FINRA/OBA forms fail-closed for manual review.",
    },
    {
        "field": "legal.government_official",
        "section": "legal",
        "key": "government_official",
        "value_type": "boolean",
        "required_for_onboarding": False,
        "question": "Are you or an immediate family member a current/former government or public official? (Leave null to review case-by-case.)",
        "help": "Optional; leaving null keeps government-official disclosures fail-closed for manual review.",
    },
)


def _load_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        raise FileNotFoundError(f"Required profile file missing: {path}")
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"Expected YAML mapping in {path}, got {type(raw).__name__}")
    return raw


def profile_dir(repo_root: Path | None = None) -> Path:
    root = repo_root if repo_root is not None else get_repo_root()
    return root / "profile"


def load_experience_bank(repo_root: Path | None = None) -> ExperienceBank:
    return ExperienceBank.model_validate(_load_yaml(profile_dir(repo_root) / "experience_bank.yaml"))


def load_application_answers(repo_root: Path | None = None) -> ApplicationAnswers:
    return ApplicationAnswers.model_validate(
        _load_yaml(profile_dir(repo_root) / "application_answers.yaml")
    )


def load_targeting(repo_root: Path | None = None) -> TargetingPolicy:
    return TargetingPolicy.model_validate(_load_yaml(profile_dir(repo_root) / "targeting.yaml"))


def load_effective_targeting(db: Any, repo_root: Path | None = None) -> TargetingPolicy:
    """Load active targeting policy from PostgreSQL, falling back to targeting.yaml."""
    fallback = load_targeting(repo_root)
    return db.get_active_targeting_policy(fallback)


def load_boards(repo_root: Path | None = None) -> BoardsConfig:
    return BoardsConfig.model_validate(_load_yaml(profile_dir(repo_root) / "boards.yaml"))


def find_unset_answer_fields(answers: ApplicationAnswers) -> list[str]:
    """Return dotted paths of every intentionally-null field in application_answers.yaml."""
    missing: list[str] = []
    data = answers.model_dump()
    for section, fields in data.items():
        if isinstance(fields, dict):
            for key, value in fields.items():
                if value is None:
                    missing.append(f"{section}.{key}")
    return missing


def get_missing_onboarding_answers(
    answers: ApplicationAnswers,
    *,
    include_optional: bool = False,
) -> list[dict[str, Any]]:
    """Return structured onboarding questions for unset work-auth, passport, and legal fields."""
    data = answers.model_dump()
    missing: list[dict[str, Any]] = []
    for spec in ONBOARDING_APPLICATION_QUESTIONS:
        if not include_optional and not spec["required_for_onboarding"]:
            continue
        sec_data = data.get(spec["section"])
        val = sec_data.get(spec["key"]) if isinstance(sec_data, dict) else None
        if val is None or (isinstance(val, str) and not val.strip()):
            missing.append(dict(spec))
    return missing


def parse_answer_scalar(raw: str) -> Any:
    """Deterministically parse a CLI scalar value for application_answers.yaml."""
    stripped = raw.strip()
    low = stripped.lower()
    if low in ("null", "none", "~"):
        return None
    if low == "true":
        return True
    if low == "false":
        return False
    if stripped.isdigit() or (stripped.startswith("-") and stripped[1:].isdigit()):
        return int(stripped)
    return stripped


def update_application_answers(
    updates: dict[str, Any],
    repo_root: Path | None = None,
) -> ApplicationAnswers:
    """Validate and atomically persist updates to profile/application_answers.yaml.

    Accepts dotted keys (e.g. ``{"work_authorization.requires_sponsorship": False,
    "legal.non_compete": False}``) and/or nested section mappings
    (e.g. ``{"legal": {"arbitration_agreement": True}}``).
    """
    if not isinstance(updates, dict) or not updates:
        raise ValueError("updates must be a non-empty mapping of application answer fields.")

    path = profile_dir(repo_root) / "application_answers.yaml"
    current = load_application_answers(repo_root).model_dump()

    for raw_key, value in updates.items():
        if not isinstance(raw_key, str) or not raw_key.strip():
            raise ValueError(f"Invalid update key: {raw_key!r}")
        key = raw_key.strip()
        if "." in key:
            parts = key.split(".")
            if len(parts) != 2 or not parts[0] or not parts[1]:
                raise ValueError(f"Expected 'section.field' dotted path, got {raw_key!r}")
            section, field = parts
            if section not in current or not isinstance(current[section], dict):
                raise ValueError(f"Unknown application_answers section: {section!r}")
            current[section][field] = value
        elif isinstance(value, dict):
            if key not in current or not isinstance(current[key], dict):
                raise ValueError(f"Unknown application_answers section: {key!r}")
            for field, field_val in value.items():
                current[key][field] = field_val
        else:
            raise ValueError(
                f"Top-level key {raw_key!r} must map to a section dict or use 'section.field' notation."
            )

    validated = ApplicationAnswers.model_validate(current)
    rendered = yaml.safe_dump(validated.model_dump(), sort_keys=False, allow_unicode=True)

    fd, tmp_name = tempfile.mkstemp(prefix=".application_answers.", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(rendered)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_name, path)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise

    return validated
