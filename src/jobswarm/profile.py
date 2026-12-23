"""Strict loaders for canonical YAML profile files."""

from __future__ import annotations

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
