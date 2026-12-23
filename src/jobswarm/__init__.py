"""JobSwarm: ARTEX-inspired deterministic toolbelt for agy job-application agents."""

from pathlib import Path

__version__ = "0.1.0"


def get_repo_root() -> Path:
    """Resolve the repository root containing pyproject.toml."""
    here = Path(__file__).resolve()
    for parent in (here.parent, *here.parents):
        if (parent / "pyproject.toml").is_file():
            return parent
    raise RuntimeError(f"Could not locate repo root with pyproject.toml from {here}")
