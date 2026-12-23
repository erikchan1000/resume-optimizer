"""ARTEX-inspired dual-graph PostgreSQL store (psycopg v3).

Target Graph:
  companies, jobs, dedupe_aliases — canonical multi-key deduplicated view of what exists.

Application Graph:
  applications, application_events, artifacts, side_questions, lessons,
  host_hits, daily_budget_reservations —
  anchored to jobs, tracking every transition, SHA-256 receipt, human handoff,
  evidence-gated lessons, and concurrency-safe host/budget guards.

Dynamic Config:
  job_boards, targeting_filters — shared between Python CLI and Next.js dashboard.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from jobswarm import get_repo_root
from jobswarm.dedupe import canonicalize_url, company_title_fingerprint, url_hash
from jobswarm.models import (
    BoardEntry,
    CompanyRules,
    LocationRules,
    SubmitPolicy,
    TargetingPolicy,
    ThresholdRules,
    TitleRules,
)
from jobswarm.untrusted import sanitize_text, wrap_untrusted

DEFAULT_DATABASE_URL = "postgresql://jobswarm:jobswarm@127.0.0.1:5432/jobswarm"
DEFAULT_TEST_DATABASE_URL = "postgresql://jobswarm:jobswarm@127.0.0.1:5432/jobswarm_test"

VALID_STATUSES = frozenset(
    {
        "discovered",
        "scoped_out",
        "triaged",
        "skipped",
        "tailored",
        "verified",
        "staged",
        "blocked",
        "applied",
        "interview",
        "rejected",
        "offer",
    }
)

VALID_LESSON_KINDS = frozenset({"positive", "negative", "caution"})
VALID_LESSON_STATUSES = frozenset({"candidate", "adopted", "retired"})

_BOILERPLATE_HEADING_RE = re.compile(
    r"^(?:#{1,6}\s*)?(?:"
    r"equal\s+opportunity(?:\s+employer)?|"
    r"eeo(?:\s+statement)?|"
    r"diversity(?:\s*(?:,|&|and)\s*inclusion)?|"
    r"belonging(?:\s*(?:,|&|and)\s*inclusion)?|"
    r"accommodations?|"
    r"accessibility|"
    r"privacy(?:\s+(?:notice|policy))?|"
    r"applicant\s+privacy|"
    r"candidate\s+privacy|"
    r"data\s+privacy|"
    r"california\s+(?:privacy|consumer)|"
    r"ccpa|gdpr|"
    r"legal(?:\s+disclaimer)?|"
    r"e-?verify|"
    r"background\s+check|"
    r"(?:benefits|perks)(?:\s*(?:&|and)\s*(?:perks|benefits))?"
    r")\b[:\-]?\s*$",
    re.IGNORECASE,
)

_CORE_HEADING_RE = re.compile(
    r"^(?:#{1,6}\s*)?(?:"
    r"(?:about\s+(?:the\s+)?(?:role|team|job|position))|"
    r"(?:what\s+you(?:'ll|\s+will)\s+do)|"
    r"(?:responsibilities|key\s+responsibilities)|"
    r"(?:requirements|qualifications|minimum\s+qualifications|preferred\s+qualifications|basic\s+qualifications)|"
    r"(?:what\s+we(?:'re|\s+are)\s+looking\s+for)|"
    r"(?:who\s+you\s+are)|"
    r"(?:skills|tech\s+stack|compensation|salary)"
    r")\b",
    re.IGNORECASE,
)

_INLINE_BOILERPLATE_RE = re.compile(
    r"(?:"
    r"is\s+an?\s+equal\s+opportunity\s+employer|"
    r"without\s+regard\s+to\s+race,?\s+color,?\s+religion|"
    r"participates?\s+in\s+e-?verify|"
    r"reasonable\s+accommodations?\s+for\s+(?:individuals\s+with\s+)?disabilities|"
    r"pursuant\s+to\s+the\s+san\s+francisco\s+fair\s+chance\s+ordinance|"
    r"california\s+consumer\s+privacy\s+act"
    r")",
    re.IGNORECASE,
)


def utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def utc_today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def slugify(text: str, max_len: int = 48) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (cleaned[:max_len].strip("-")) or "item"


def file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _to_iso(val: Any) -> str | None:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.isoformat()
    return str(val)


def _read_dotenv_database_url(repo_root: Path) -> str | None:
    env_path = repo_root / ".env"
    if not env_path.is_file():
        return None
    for line in env_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        k, v = stripped.split("=", 1)
        if k.strip() == "DATABASE_URL":
            val = v.strip().strip('"').strip("'")
            if val:
                return val
    return None


def resolve_database_url(
    repo_root: Path | None = None,
    *,
    dsn: str | None = None,
    db_path: Path | None = None,
) -> str:
    """Resolve Postgres DSN from explicit arg, test override, env, or .env."""
    if dsn:
        return dsn
    if db_path is not None:
        return os.environ.get("JOBSWARM_TEST_DATABASE_URL") or DEFAULT_TEST_DATABASE_URL
    env_url = os.environ.get("DATABASE_URL")
    if env_url:
        return env_url
    root = repo_root if repo_root is not None else get_repo_root()
    dotenv_url = _read_dotenv_database_url(root)
    if dotenv_url:
        return dotenv_url
    return DEFAULT_DATABASE_URL


def strip_jd_boilerplate(text: str, max_chars: int = 6000) -> str:
    """Trim EEO essays, non-US benefits blocks, and legal/privacy disclaimers from JDs."""
    if max_chars <= 0:
        raise ValueError(f"max_chars must be positive, got {max_chars}")
    normalized = text.replace("\r\n", "\n").replace("\r", "\n")
    raw_lines = [re.sub(r"[ \t]+", " ", line).strip() for line in normalized.splitlines()]

    kept: list[str] = []
    skipping_section = False

    for line in raw_lines:
        if not line:
            if not skipping_section and kept and kept[-1] != "":
                kept.append("")
            continue

        is_heading_length = len(line) <= 120
        if skipping_section:
            if is_heading_length and _CORE_HEADING_RE.match(line):
                skipping_section = False
                kept.append(line)
            continue

        if is_heading_length and _BOILERPLATE_HEADING_RE.match(line):
            skipping_section = True
            continue

        if _INLINE_BOILERPLATE_RE.search(line):
            continue

        kept.append(line)

    cleaned = "\n".join(kept).strip()
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)

    if len(cleaned) <= max_chars:
        return cleaned

    suffix = "\n... [trimmed]"
    budget = max(1, max_chars - len(suffix))
    cut = cleaned[:budget]
    boundary = max(cut.rfind("\n"), cut.rfind(" "))
    if boundary >= int(budget * 0.7):
        cut = cut[:boundary]
    return cut.rstrip() + suffix


class JobSwarmDB:
    def __init__(
        self,
        db_path: Path | None = None,
        repo_root: Path | None = None,
        *,
        dsn: str | None = None,
        init_schema: bool = True,
    ) -> None:
        self.repo_root = repo_root if repo_root is not None else get_repo_root()
        self.db_path = db_path
        self.dsn = resolve_database_url(self.repo_root, dsn=dsn, db_path=db_path)
        self.conn = psycopg.connect(self.dsn, row_factory=dict_row)
        if init_schema:
            self._ensure_schema()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> JobSwarmDB:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _schema_path(self) -> Path:
        candidate = self.repo_root / "db" / "schema.sql"
        if candidate.is_file():
            return candidate
        return get_repo_root() / "db" / "schema.sql"

    def _ensure_schema(self) -> None:
        schema_sql = self._schema_path().read_text(encoding="utf-8")
        with self.conn.transaction():
            self.conn.execute(schema_sql)

    # ------------------------------------------------------------------
    # Target Graph
    # ------------------------------------------------------------------

    def _upsert_company_in_tx(
        self,
        name: str,
        *,
        ats_provider: str | None = None,
        ats_slug: str | None = None,
    ) -> int:
        slug = slugify(name)
        row = self.conn.execute(
            """
            INSERT INTO companies (name, slug, ats_provider, ats_slug)
            VALUES (%s, %s, %s, %s)
            ON CONFLICT (slug) DO UPDATE SET
                ats_provider = COALESCE(EXCLUDED.ats_provider, companies.ats_provider),
                ats_slug = COALESCE(EXCLUDED.ats_slug, companies.ats_slug)
            RETURNING id
            """,
            (name.strip(), slug, ats_provider, ats_slug),
        ).fetchone()
        assert row is not None
        return int(row["id"])

    def upsert_company(
        self,
        name: str,
        *,
        ats_provider: str | None = None,
        ats_slug: str | None = None,
    ) -> int:
        with self.conn.transaction():
            return self._upsert_company_in_tx(
                name,
                ats_provider=ats_provider,
                ats_slug=ats_slug,
            )

    def has_recent_application(self, company: str, title: str, cooldown_days: int) -> bool:
        if cooldown_days <= 0:
            return False
        cutoff = datetime.now(timezone.utc) - timedelta(days=cooldown_days)
        row = self.conn.execute(
            """
            SELECT 1
            FROM applications a
            JOIN jobs j ON j.id = a.job_id
            JOIN companies c ON c.id = j.company_id
            WHERE lower(c.name) = lower(%s)
              AND lower(j.title) = lower(%s)
              AND a.status IN ('applied', 'interview', 'rejected', 'offer')
              AND a.updated_at >= %s
            LIMIT 1
            """,
            (company.strip(), title.strip(), cutoff),
        ).fetchone()
        return row is not None

    def _find_duplicate_in_tx(
        self,
        *,
        provider: str,
        external_id: str | None,
        canon_url_hash: str,
        canon_apply_url_hash: str | None,
        comp_title_key: str,
    ) -> tuple[dict[str, Any], str] | None:
        base_select = (
            "SELECT j.id AS job_id, j.apply_url AS existing_apply_url, "
            "a.id AS app_id "
            "FROM jobs j JOIN applications a ON a.job_id = j.id "
        )
        if external_id:
            row = self.conn.execute(
                base_select + "WHERE j.provider = %s AND j.external_id = %s LIMIT 1",
                (provider, external_id),
            ).fetchone()
            if row is not None:
                return row, "provider_external_id"

        row = self.conn.execute(
            base_select
            + "WHERE j.canonical_url_hash = %s OR j.canonical_apply_url_hash = %s LIMIT 1",
            (canon_url_hash, canon_url_hash),
        ).fetchone()
        if row is not None:
            return row, "canonical_url"

        if canon_apply_url_hash:
            row = self.conn.execute(
                base_select
                + "WHERE j.canonical_apply_url_hash = %s OR j.canonical_url_hash = %s LIMIT 1",
                (canon_apply_url_hash, canon_apply_url_hash),
            ).fetchone()
            if row is not None:
                return row, "canonical_apply_url"

        row = self.conn.execute(
            base_select + "WHERE j.company_title_key = %s LIMIT 1",
            (comp_title_key,),
        ).fetchone()
        if row is not None:
            return row, "company_title"

        return None

    def upsert_job_and_application(
        self,
        *,
        company: str,
        provider: str,
        external_id: str | None,
        title: str,
        location: str,
        url: str,
        jd_text: str,
        raw_metadata: dict[str, Any],
        scope_allowed: bool,
        scope_reasons: list[str],
        priority_boost: bool,
        default_submit_mode: str,
        apply_url: str | None = None,
    ) -> tuple[int, int, bool]:
        """Insert or return existing (job_id, application_id, created_new) with multi-key dedupe."""
        clean_url = url.strip()
        canon_url = canonicalize_url(clean_url)
        canon_url_hash = url_hash(clean_url)
        clean_apply_url = apply_url.strip() if apply_url and apply_url.strip() else None
        canon_apply_url = canonicalize_url(clean_apply_url) if clean_apply_url else None
        canon_apply_url_hash = url_hash(clean_apply_url) if clean_apply_url else None
        comp_title_key = company_title_fingerprint(company, title)
        ext_id = external_id.strip() if external_id and external_id.strip() else None

        key_src = f"{provider}:{ext_id}" if ext_id else f"url:{canon_url}"
        dedupe_key = hashlib.sha256(key_src.encode("utf-8")).hexdigest()

        with self.conn.transaction():
            dup = self._find_duplicate_in_tx(
                provider=provider,
                external_id=ext_id,
                canon_url_hash=canon_url_hash,
                canon_apply_url_hash=canon_apply_url_hash,
                comp_title_key=comp_title_key,
            )
            if dup is not None:
                existing, matched_by = dup
                job_id = int(existing["job_id"])
                app_id = int(existing["app_id"])
                self.conn.execute(
                    """
                    INSERT INTO dedupe_aliases (
                        job_id, matched_by, seen_provider, seen_external_id,
                        seen_url, seen_canonical_url_hash, seen_count
                    ) VALUES (%s, %s, %s, %s, %s, %s, 1)
                    ON CONFLICT (job_id, seen_canonical_url_hash) DO UPDATE SET
                        seen_count = dedupe_aliases.seen_count + 1,
                        last_seen_at = now()
                    """,
                    (job_id, matched_by, provider, ext_id, clean_url, canon_url_hash),
                )
                if clean_apply_url is not None and not existing["existing_apply_url"]:
                    conflict_check = self.conn.execute(
                        "SELECT id FROM jobs WHERE canonical_apply_url_hash = %s AND id <> %s LIMIT 1",
                        (canon_apply_url_hash, job_id),
                    ).fetchone()
                    if conflict_check is None:
                        self.conn.execute(
                            """
                            UPDATE jobs
                            SET apply_url = %s,
                                canonical_apply_url = %s,
                                canonical_apply_url_hash = %s
                            WHERE id = %s
                            """,
                            (clean_apply_url, canon_apply_url, canon_apply_url_hash, job_id),
                        )
                return job_id, app_id, False

            company_id = self._upsert_company_in_tx(
                company,
                ats_provider=provider if provider != "manual" else None,
            )
            jrow = self.conn.execute(
                """
                INSERT INTO jobs (
                    company_id, dedupe_key, provider, external_id, title, location,
                    url, apply_url, canonical_url, canonical_url_hash,
                    canonical_apply_url, canonical_apply_url_hash,
                    company_title_key, jd_text, raw_metadata
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    company_id,
                    dedupe_key,
                    provider,
                    ext_id,
                    title.strip(),
                    location.strip(),
                    clean_url,
                    clean_apply_url,
                    canon_url,
                    canon_url_hash,
                    canon_apply_url,
                    canon_apply_url_hash,
                    comp_title_key,
                    jd_text,
                    Jsonb(raw_metadata),
                ),
            ).fetchone()
            assert jrow is not None
            job_id = int(jrow["id"])

            app_slug = f"{job_id:04d}-{slugify(company, 20)}-{slugify(title, 32)}"
            run_dir = str((self.repo_root / "runs" / app_slug).resolve())
            status = "discovered" if scope_allowed else "scoped_out"

            arow = self.conn.execute(
                """
                INSERT INTO applications (
                    job_id, slug, status, scope_allowed, scope_reasons,
                    priority_boost, run_dir, submit_mode
                ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                RETURNING id
                """,
                (
                    job_id,
                    app_slug,
                    status,
                    scope_allowed,
                    Jsonb(scope_reasons),
                    priority_boost,
                    run_dir,
                    default_submit_mode,
                ),
            ).fetchone()
            assert arow is not None
            app_id = int(arow["id"])
            self._log_event(
                app_id,
                "discovered" if scope_allowed else "scoped_out",
                "ingest",
                {"scope_allowed": scope_allowed, "scope_reasons": scope_reasons, "provider": provider},
            )
            return job_id, app_id, True

    def check_dedupe(
        self,
        *,
        url: str | None = None,
        provider: str | None = None,
        external_id: str | None = None,
        company: str | None = None,
        title: str | None = None,
        cooldown_days: int = 90,
    ) -> dict[str, Any]:
        """Check whether a job already exists by ID, canonical URL, apply URL, or company+title."""
        base_select = """
            SELECT j.id AS job_id, a.id AS application_id, a.status,
                   c.name AS company, j.title, j.url,
                   COALESCE(NULLIF(j.apply_url, ''), j.url) AS apply_url,
                   j.canonical_url, a.submitted_at, a.updated_at
            FROM jobs j
            JOIN companies c ON c.id = j.company_id
            JOIN applications a ON a.job_id = j.id
        """
        matched_row: dict[str, Any] | None = None
        matched_by: str | None = None

        if provider and external_id:
            matched_row = self.conn.execute(
                base_select + "WHERE j.provider = %s AND j.external_id = %s LIMIT 1",
                (provider.strip(), external_id.strip()),
            ).fetchone()
            if matched_row is not None:
                matched_by = "provider_external_id"

        if matched_row is None and url and url.strip():
            h = url_hash(url)
            matched_row = self.conn.execute(
                base_select
                + "WHERE j.canonical_url_hash = %s OR j.canonical_apply_url_hash = %s LIMIT 1",
                (h, h),
            ).fetchone()
            if matched_row is not None:
                matched_by = "canonical_url"

        if matched_row is None and company and title:
            ct = company_title_fingerprint(company, title)
            matched_row = self.conn.execute(
                base_select + "WHERE j.company_title_key = %s LIMIT 1",
                (ct,),
            ).fetchone()
            if matched_row is not None:
                matched_by = "company_title"

        if matched_row is None:
            return {
                "duplicate": False,
                "matched_by": None,
                "job_id": None,
                "application_id": None,
                "status": None,
                "company": company,
                "title": title,
                "url": url,
                "apply_url": None,
                "canonical_url": canonicalize_url(url) if url else None,
                "submitted_at": None,
                "within_cooldown": False,
                "cooldown_days": cooldown_days,
            }

        within_cooldown = False
        if cooldown_days > 0 and matched_row["status"] in ("applied", "interview", "rejected", "offer"):
            ref_dt = matched_row["submitted_at"] or matched_row["updated_at"]
            if ref_dt is not None:
                cutoff = datetime.now(timezone.utc) - timedelta(days=cooldown_days)
                within_cooldown = ref_dt >= cutoff

        return {
            "duplicate": True,
            "matched_by": matched_by,
            "job_id": int(matched_row["job_id"]),
            "application_id": int(matched_row["application_id"]),
            "status": matched_row["status"],
            "company": matched_row["company"],
            "title": matched_row["title"],
            "url": matched_row["url"],
            "apply_url": matched_row["apply_url"],
            "canonical_url": matched_row["canonical_url"],
            "submitted_at": _to_iso(matched_row["submitted_at"]),
            "within_cooldown": within_cooldown,
            "cooldown_days": cooldown_days,
        }

    def list_dedupe_aliases(self, limit: int = 50) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT da.id, da.job_id, c.name AS company, j.title,
                   da.matched_by, da.seen_provider, da.seen_external_id,
                   da.seen_url, da.seen_count, da.first_seen_at, da.last_seen_at
            FROM dedupe_aliases da
            JOIN jobs j ON j.id = da.job_id
            JOIN companies c ON c.id = j.company_id
            ORDER BY da.last_seen_at DESC, da.id DESC
            LIMIT %s
            """,
            (limit,),
        ).fetchall()
        return [
            {
                **r,
                "first_seen_at": _to_iso(r["first_seen_at"]),
                "last_seen_at": _to_iso(r["last_seen_at"]),
            }
            for r in rows
        ]

    # ------------------------------------------------------------------
    # Dynamic Job Boards & Targeting Filters
    # ------------------------------------------------------------------

    def seed_boards_from_yaml(self, boards: list[BoardEntry]) -> int:
        inserted = 0
        with self.conn.transaction():
            for b in boards:
                row = self.conn.execute(
                    """
                    INSERT INTO job_boards (company, provider, slug, enabled, auto_detected)
                    VALUES (%s, %s, %s, true, false)
                    ON CONFLICT (provider, slug) DO NOTHING
                    RETURNING id
                    """,
                    (b.company.strip(), b.provider, b.slug.strip()),
                ).fetchone()
                if row is not None:
                    inserted += 1
        return inserted

    def list_boards(self, *, enabled_only: bool = False) -> list[dict[str, Any]]:
        where = "WHERE enabled = true" if enabled_only else ""
        rows = self.conn.execute(
            f"""
            SELECT id, company, provider, slug, board_url, enabled, auto_detected,
                   last_synced_at, last_job_count, last_error, created_at, updated_at
            FROM job_boards
            {where}
            ORDER BY company ASC, id ASC
            """
        ).fetchall()
        return [
            {
                **r,
                "last_synced_at": _to_iso(r["last_synced_at"]),
                "created_at": _to_iso(r["created_at"]),
                "updated_at": _to_iso(r["updated_at"]),
            }
            for r in rows
        ]

    def upsert_board(
        self,
        *,
        company: str,
        provider: str,
        slug: str,
        board_url: str | None = None,
        enabled: bool = True,
        auto_detected: bool = False,
    ) -> dict[str, Any]:
        with self.conn.transaction():
            row = self.conn.execute(
                """
                INSERT INTO job_boards (
                    company, provider, slug, board_url, enabled, auto_detected
                ) VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (provider, slug) DO UPDATE SET
                    company = EXCLUDED.company,
                    board_url = COALESCE(EXCLUDED.board_url, job_boards.board_url),
                    enabled = EXCLUDED.enabled,
                    auto_detected = EXCLUDED.auto_detected,
                    updated_at = now()
                RETURNING id, company, provider, slug, board_url, enabled, auto_detected,
                          last_synced_at, last_job_count, last_error, created_at, updated_at
                """,
                (company.strip(), provider.strip(), slug.strip(), board_url, enabled, auto_detected),
            ).fetchone()
            assert row is not None
            return {
                **row,
                "last_synced_at": _to_iso(row["last_synced_at"]),
                "created_at": _to_iso(row["created_at"]),
                "updated_at": _to_iso(row["updated_at"]),
            }

    def update_board_sync_stats(
        self,
        board_id: int,
        *,
        job_count: int,
        error: str | None = None,
    ) -> None:
        with self.conn.transaction():
            self.conn.execute(
                """
                UPDATE job_boards
                SET last_synced_at = now(),
                    last_job_count = %s,
                    last_error = %s,
                    updated_at = now()
                WHERE id = %s
                """,
                (job_count, error, board_id),
            )

    def delete_board(self, board_id: int) -> bool:
        with self.conn.transaction():
            cur = self.conn.execute("DELETE FROM job_boards WHERE id = %s", (board_id,))
            return cur.rowcount > 0

    def seed_targeting_from_yaml(self, policy: TargetingPolicy, *, name: str = "default") -> bool:
        with self.conn.transaction():
            existing = self.conn.execute(
                "SELECT id FROM targeting_filters LIMIT 1"
            ).fetchone()
            if existing is not None:
                return False
            self.conn.execute(
                """
                INSERT INTO targeting_filters (
                    name, is_active, include_titles, exclude_titles,
                    preferred_locations, exclude_locations, allow_remote,
                    company_blocklist, priority_companies,
                    min_triage_score, reapply_cooldown_days, max_applications_per_day,
                    max_per_host_per_hour, min_host_delay_seconds,
                    submit_default_mode, source
                ) VALUES (%s, true, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, 'yaml_seed')
                ON CONFLICT (name) DO NOTHING
                """,
                (
                    name,
                    Jsonb(policy.target_titles.include_keywords),
                    Jsonb(policy.target_titles.exclude_keywords),
                    Jsonb(policy.locations.preferred_cities),
                    Jsonb(policy.locations.exclude_locations),
                    policy.locations.allow_remote,
                    Jsonb(policy.companies.blocklist),
                    Jsonb(policy.companies.priority),
                    policy.thresholds.min_triage_score,
                    policy.thresholds.reapply_cooldown_days,
                    policy.thresholds.max_applications_per_day,
                    policy.thresholds.max_per_host_per_hour,
                    policy.thresholds.min_host_delay_seconds,
                    policy.submit_policy.default_mode,
                ),
            )
            return True

    def get_active_targeting_filter(self) -> dict[str, Any] | None:
        row = self.conn.execute(
            """
            SELECT id, name, is_active, include_titles, exclude_titles,
                   preferred_locations, exclude_locations, allow_remote,
                   company_blocklist, priority_companies,
                   must_have_keywords, nice_to_have_keywords,
                   min_triage_score, reapply_cooldown_days, max_applications_per_day,
                   max_per_host_per_hour, min_host_delay_seconds,
                   submit_default_mode, source, seed_role_text, updated_at
            FROM targeting_filters
            WHERE is_active = true
            ORDER BY updated_at DESC, id DESC
            LIMIT 1
            """
        ).fetchone()
        if row is None:
            return None
        return {
            **row,
            "min_triage_score": float(row["min_triage_score"]),
            "updated_at": _to_iso(row["updated_at"]),
        }

    def get_active_targeting_policy(self, fallback_yaml_policy: TargetingPolicy) -> TargetingPolicy:
        row = self.get_active_targeting_filter()
        if row is None:
            return fallback_yaml_policy
        return TargetingPolicy(
            target_titles=TitleRules(
                include_keywords=list(row["include_titles"] or []),
                exclude_keywords=list(row["exclude_titles"] or []),
            ),
            locations=LocationRules(
                allow_remote=bool(row["allow_remote"]),
                preferred_cities=list(row["preferred_locations"] or []),
                exclude_locations=list(row["exclude_locations"] or []),
            ),
            companies=CompanyRules(
                blocklist=list(row["company_blocklist"] or []),
                priority=list(row["priority_companies"] or []),
            ),
            thresholds=ThresholdRules(
                min_triage_score=float(row["min_triage_score"]),
                reapply_cooldown_days=int(row["reapply_cooldown_days"]),
                max_applications_per_day=int(row["max_applications_per_day"]),
                max_per_host_per_hour=int(row["max_per_host_per_hour"]),
                min_host_delay_seconds=float(row["min_host_delay_seconds"]),
            ),
            submit_policy=SubmitPolicy(default_mode=row["submit_default_mode"]),
        )

    def upsert_targeting_filter(
        self,
        *,
        name: str = "default",
        is_active: bool = True,
        include_titles: list[str],
        exclude_titles: list[str],
        preferred_locations: list[str],
        exclude_locations: list[str],
        allow_remote: bool,
        company_blocklist: list[str],
        priority_companies: list[str],
        must_have_keywords: list[str] | None = None,
        nice_to_have_keywords: list[str] | None = None,
        min_triage_score: float = 7.0,
        reapply_cooldown_days: int = 90,
        max_applications_per_day: int = 15,
        max_per_host_per_hour: int = 20,
        min_host_delay_seconds: float = 1.5,
        submit_default_mode: str = "stage",
        source: str = "manual",
        seed_role_text: str | None = None,
    ) -> dict[str, Any]:
        with self.conn.transaction():
            if is_active:
                self.conn.execute(
                    "UPDATE targeting_filters SET is_active = false WHERE name <> %s AND is_active = true",
                    (name,),
                )
            row = self.conn.execute(
                """
                INSERT INTO targeting_filters (
                    name, is_active, include_titles, exclude_titles,
                    preferred_locations, exclude_locations, allow_remote,
                    company_blocklist, priority_companies,
                    must_have_keywords, nice_to_have_keywords,
                    min_triage_score, reapply_cooldown_days, max_applications_per_day,
                    max_per_host_per_hour, min_host_delay_seconds,
                    submit_default_mode, source, seed_role_text, updated_at
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, now()
                )
                ON CONFLICT (name) DO UPDATE SET
                    is_active = EXCLUDED.is_active,
                    include_titles = EXCLUDED.include_titles,
                    exclude_titles = EXCLUDED.exclude_titles,
                    preferred_locations = EXCLUDED.preferred_locations,
                    exclude_locations = EXCLUDED.exclude_locations,
                    allow_remote = EXCLUDED.allow_remote,
                    company_blocklist = EXCLUDED.company_blocklist,
                    priority_companies = EXCLUDED.priority_companies,
                    must_have_keywords = EXCLUDED.must_have_keywords,
                    nice_to_have_keywords = EXCLUDED.nice_to_have_keywords,
                    min_triage_score = EXCLUDED.min_triage_score,
                    reapply_cooldown_days = EXCLUDED.reapply_cooldown_days,
                    max_applications_per_day = EXCLUDED.max_applications_per_day,
                    max_per_host_per_hour = EXCLUDED.max_per_host_per_hour,
                    min_host_delay_seconds = EXCLUDED.min_host_delay_seconds,
                    submit_default_mode = EXCLUDED.submit_default_mode,
                    source = EXCLUDED.source,
                    seed_role_text = COALESCE(EXCLUDED.seed_role_text, targeting_filters.seed_role_text),
                    updated_at = now()
                RETURNING id, name, is_active, include_titles, exclude_titles,
                          preferred_locations, exclude_locations, allow_remote,
                          company_blocklist, priority_companies,
                          must_have_keywords, nice_to_have_keywords,
                          min_triage_score, reapply_cooldown_days, max_applications_per_day,
                          max_per_host_per_hour, min_host_delay_seconds,
                          submit_default_mode, source, seed_role_text, updated_at
                """,
                (
                    name,
                    is_active,
                    Jsonb(include_titles),
                    Jsonb(exclude_titles),
                    Jsonb(preferred_locations),
                    Jsonb(exclude_locations),
                    allow_remote,
                    Jsonb(company_blocklist),
                    Jsonb(priority_companies),
                    Jsonb(must_have_keywords or []),
                    Jsonb(nice_to_have_keywords or []),
                    min_triage_score,
                    reapply_cooldown_days,
                    max_applications_per_day,
                    max_per_host_per_hour,
                    min_host_delay_seconds,
                    submit_default_mode,
                    source,
                    seed_role_text,
                ),
            ).fetchone()
            assert row is not None
            return {
                **row,
                "min_triage_score": float(row["min_triage_score"]),
                "updated_at": _to_iso(row["updated_at"]),
            }

    # ------------------------------------------------------------------
    # Application Graph Queries & Transitions
    # ------------------------------------------------------------------

    def _log_event(self, app_id: int, event_type: str, actor: str, payload: dict[str, Any]) -> None:
        self.conn.execute(
            "INSERT INTO application_events (application_id, event_type, actor, payload) "
            "VALUES (%s, %s, %s, %s)",
            (app_id, event_type, actor, Jsonb(payload)),
        )

    def _fetch_job_row(self, job_id: int) -> dict[str, Any]:
        row = self.conn.execute(
            """
            SELECT j.*, c.name AS company_name,
                   a.id AS application_id, a.slug AS app_slug, a.status,
                   a.scope_allowed, a.scope_reasons, a.priority_boost,
                   a.triage_score, a.triage_rationale,
                   a.matched_keywords, a.missing_keywords,
                   a.run_dir, a.submit_mode, a.submitted_at, a.updated_at
            FROM jobs j
            JOIN companies c ON c.id = j.company_id
            JOIN applications a ON a.job_id = j.id
            WHERE j.id = %s
            """,
            (job_id,),
        ).fetchone()
        if row is None:
            raise KeyError(f"Job id {job_id} not found")
        return row

    def get_job_bundle(self, job_id: int) -> dict[str, Any]:
        row = self._fetch_job_row(job_id)

        artifacts = [
            {
                "id": r["id"],
                "kind": r["kind"],
                "path": r["path"],
                "sha256": r["sha256"],
                "metadata_json": json.dumps(r["metadata"]),
                "metadata": r["metadata"],
                "created_at": _to_iso(r["created_at"]),
            }
            for r in self.conn.execute(
                "SELECT id, kind, path, sha256, metadata, created_at "
                "FROM artifacts WHERE application_id = %s ORDER BY id DESC",
                (row["application_id"],),
            ).fetchall()
        ]
        open_questions = [
            {
                "id": r["id"],
                "category": r["category"],
                "question": r["question"],
                "context_json": json.dumps(r["context"]),
                "context": r["context"],
                "status": r["status"],
                "answer": r["answer"],
                "created_at": _to_iso(r["created_at"]),
            }
            for r in self.conn.execute(
                "SELECT id, category, question, context, status, answer, created_at "
                "FROM side_questions WHERE application_id = %s ORDER BY id ASC",
                (row["application_id"],),
            ).fetchall()
        ]
        return {
            "job_id": row["id"],
            "application_id": row["application_id"],
            "slug": row["app_slug"],
            "company": row["company_name"],
            "title": row["title"],
            "location": row["location"],
            "provider": row["provider"],
            "url": row["url"],
            "apply_url": row["apply_url"] or row["url"],
            "status": row["status"],
            "scope_allowed": bool(row["scope_allowed"]),
            "scope_reasons": list(row["scope_reasons"] or []),
            "priority_boost": bool(row["priority_boost"]),
            "triage_score": float(row["triage_score"]) if row["triage_score"] is not None else None,
            "triage_rationale": row["triage_rationale"],
            "matched_keywords": list(row["matched_keywords"] or []),
            "missing_keywords": list(row["missing_keywords"] or []),
            "run_dir": row["run_dir"],
            "submit_mode": row["submit_mode"],
            "submitted_at": _to_iso(row["submitted_at"]),
            "jd_untrusted": wrap_untrusted("job_description", row["jd_text"], max_chars=24000),
            "lessons_block": self.render_lessons_block(row["company_name"]),
            "artifacts": artifacts,
            "side_questions": open_questions,
        }

    def get_compact_job_bundle(self, job_id: int, max_jd_chars: int = 6000) -> dict[str, Any]:
        """Return a token-lean job bundle with boilerplate-stripped, nonce-framed JD."""
        row = self._fetch_job_row(job_id)
        stripped_jd = strip_jd_boilerplate(row["jd_text"], max_chars=max_jd_chars)
        return {
            "job_id": row["id"],
            "application_id": row["application_id"],
            "slug": row["app_slug"],
            "company": row["company_name"],
            "title": row["title"],
            "location": row["location"],
            "provider": row["provider"],
            "url": row["url"],
            "apply_url": row["apply_url"] or row["url"],
            "status": row["status"],
            "priority_boost": bool(row["priority_boost"]),
            "triage_score": float(row["triage_score"]) if row["triage_score"] is not None else None,
            "triage_rationale": row["triage_rationale"],
            "matched_keywords": list(row["matched_keywords"] or []),
            "missing_keywords": list(row["missing_keywords"] or []),
            "run_dir": row["run_dir"],
            "submit_mode": row["submit_mode"],
            "jd_untrusted": wrap_untrusted("job_description", stripped_jd, max_chars=max_jd_chars),
            "lessons_block": self.render_lessons_block(row["company_name"]),
        }

    def list_jobs(
        self,
        *,
        status: str | None = None,
        company: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if status is not None:
            if status not in VALID_STATUSES:
                raise ValueError(f"Unknown status {status!r}; expected one of {sorted(VALID_STATUSES)}")
            clauses.append("a.status = %s")
            params.append(status)
        if company is not None:
            clauses.append("lower(c.name) LIKE %s")
            params.append(f"%{company.lower()}%")

        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        rows = self.conn.execute(
            f"""
            SELECT j.id AS job_id, a.id AS application_id, a.slug,
                   c.name AS company, j.title, j.location, j.provider, j.url,
                   COALESCE(NULLIF(j.apply_url, ''), j.url) AS apply_url,
                   a.status, a.priority_boost, a.triage_score, a.run_dir, a.updated_at
            FROM jobs j
            JOIN companies c ON c.id = j.company_id
            JOIN applications a ON a.job_id = j.id
            {where}
            ORDER BY a.priority_boost DESC, COALESCE(a.triage_score, -1) DESC, j.id DESC
            LIMIT %s
            """,
            params,
        ).fetchall()
        return [
            {
                **r,
                "triage_score": float(r["triage_score"]) if r["triage_score"] is not None else None,
                "updated_at": _to_iso(r["updated_at"]),
            }
            for r in rows
        ]

    def save_triage(
        self,
        job_id: int,
        *,
        score: float,
        rationale: str,
        matched_keywords: list[str],
        missing_keywords: list[str],
        min_score: float,
        actor: str = "triage-agent",
    ) -> dict[str, Any]:
        results = self.save_triage_batch(
            [
                {
                    "job_id": job_id,
                    "score": score,
                    "rationale": rationale,
                    "matched_keywords": matched_keywords,
                    "missing_keywords": missing_keywords,
                }
            ],
            min_score=min_score,
            actor=actor,
        )
        return results[0]

    def save_triage_batch(
        self,
        items: list[dict[str, Any]],
        *,
        min_score: float,
        actor: str = "triage-batch-agent",
    ) -> list[dict[str, Any]]:
        """Persist a batch of triage verdicts in a single atomic transaction."""
        if not items:
            return []

        validated: list[tuple[int, float, str, list[str], list[str]]] = []
        for idx, item in enumerate(items):
            if "job_id" not in item or "score" not in item or "rationale" not in item:
                raise ValueError(f"Triage batch item[{idx}] missing required keys (job_id, score, rationale)")
            job_id = int(item["job_id"])
            score = float(item["score"])
            if not (0.0 <= score <= 10.0):
                raise ValueError(f"Triage score for job_id={job_id} must be in [0, 10], got {score}")
            rationale = str(item["rationale"]).strip()
            if not rationale:
                raise ValueError(f"Triage rationale for job_id={job_id} must be non-empty")
            matched_raw = item.get("matched_keywords", [])
            missing_raw = item.get("missing_keywords", [])
            if not isinstance(matched_raw, list) or not isinstance(missing_raw, list):
                raise ValueError(f"matched_keywords and missing_keywords for job_id={job_id} must be lists")
            matched = [str(k).strip() for k in matched_raw if str(k).strip()]
            missing = [str(k).strip() for k in missing_raw if str(k).strip()]
            validated.append((job_id, score, rationale, matched, missing))

        results: list[dict[str, Any]] = []
        with self.conn.transaction():
            for job_id, score, rationale, matched, missing in validated:
                row = self.conn.execute(
                    "SELECT id FROM applications WHERE job_id = %s",
                    (job_id,),
                ).fetchone()
                if row is None:
                    raise KeyError(f"Application for job_id={job_id} not found")
                app_id = int(row["id"])
                new_status = "triaged" if score >= min_score else "skipped"
                self.conn.execute(
                    """
                    UPDATE applications
                    SET status = %s, triage_score = %s, triage_rationale = %s,
                        matched_keywords = %s, missing_keywords = %s, updated_at = now()
                    WHERE id = %s
                    """,
                    (
                        new_status,
                        score,
                        rationale,
                        Jsonb(matched),
                        Jsonb(missing),
                        app_id,
                    ),
                )
                self._log_event(
                    app_id,
                    f"triage:{new_status}",
                    actor,
                    {"score": score, "min_score": min_score, "rationale": rationale},
                )
                results.append(
                    {
                        "job_id": job_id,
                        "application_id": app_id,
                        "status": new_status,
                        "score": score,
                    }
                )
        return results

    def transition_status(
        self,
        job_id: int,
        new_status: str,
        *,
        actor: str,
        payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if new_status not in VALID_STATUSES:
            raise ValueError(f"Invalid status: {new_status!r}")
        with self.conn.transaction():
            row = self.conn.execute(
                "SELECT id, status FROM applications WHERE job_id = %s",
                (job_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"Application for job_id={job_id} not found")
            app_id = int(row["id"])
            submitted_at = datetime.now(timezone.utc) if new_status == "applied" else None
            self.conn.execute(
                "UPDATE applications SET status = %s, submitted_at = COALESCE(%s, submitted_at), updated_at = now() "
                "WHERE id = %s",
                (new_status, submitted_at, app_id),
            )
            if new_status == "applied":
                self.conn.execute(
                    "UPDATE daily_budget_reservations SET status = 'committed' "
                    "WHERE job_id = %s AND reserved_date = CURRENT_DATE",
                    (job_id,),
                )
            self._log_event(
                app_id,
                f"status:{row['status']}->{new_status}",
                actor,
                payload or {},
            )
            return {
                "job_id": job_id,
                "application_id": app_id,
                "previous_status": row["status"],
                "status": new_status,
            }

    def register_artifact(
        self,
        job_id: int,
        *,
        kind: str,
        path: Path,
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not path.is_file():
            raise FileNotFoundError(f"Artifact file does not exist: {path}")
        digest = file_sha256(path)
        resolved = str(path.resolve())
        with self.conn.transaction():
            row = self.conn.execute(
                "SELECT id FROM applications WHERE job_id = %s",
                (job_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"Application for job_id={job_id} not found")
            app_id = int(row["id"])
            arow = self.conn.execute(
                "INSERT INTO artifacts (application_id, kind, path, sha256, metadata) "
                "VALUES (%s, %s, %s, %s, %s) RETURNING id",
                (app_id, kind, resolved, digest, Jsonb(metadata or {})),
            ).fetchone()
            assert arow is not None
            return {
                "artifact_id": int(arow["id"]),
                "kind": kind,
                "path": resolved,
                "sha256": digest,
            }

    def latest_artifact(self, job_id: int, kind: str) -> dict[str, Any] | None:
        row = self.conn.execute(
            """
            SELECT ar.*
            FROM artifacts ar
            JOIN applications a ON a.id = ar.application_id
            WHERE a.job_id = %s AND ar.kind = %s
            ORDER BY ar.id DESC
            LIMIT 1
            """,
            (job_id, kind),
        ).fetchone()
        if row is None:
            return None
        return {
            **row,
            "created_at": _to_iso(row["created_at"]),
        }

    # ------------------------------------------------------------------
    # Side Questions (ARTEX sidequestion handoff)
    # ------------------------------------------------------------------

    def add_side_question(
        self,
        job_id: int,
        *,
        category: str,
        question: str,
        context: dict[str, Any] | None = None,
        block_application: bool = True,
    ) -> dict[str, Any]:
        with self.conn.transaction():
            row = self.conn.execute(
                "SELECT id FROM applications WHERE job_id = %s",
                (job_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"Application for job_id={job_id} not found")
            app_id = int(row["id"])
            qrow = self.conn.execute(
                "INSERT INTO side_questions (application_id, category, question, context, status) "
                "VALUES (%s, %s, %s, %s, 'open') RETURNING id",
                (app_id, category.strip(), question.strip(), Jsonb(context or {})),
            ).fetchone()
            assert qrow is not None
            qid = int(qrow["id"])
            if block_application:
                self.conn.execute(
                    "UPDATE applications SET status = 'blocked', updated_at = now() WHERE id = %s",
                    (app_id,),
                )
                self._log_event(
                    app_id,
                    "blocked:side_question",
                    "apply-agent",
                    {"question_id": qid, "category": category, "question": question},
                )
            return {
                "question_id": qid,
                "job_id": job_id,
                "category": category,
                "question": question,
                "status": "open",
            }

    def list_side_questions(self, *, status: str = "open") -> list[dict[str, Any]]:
        rows = self.conn.execute(
            """
            SELECT sq.id AS question_id, j.id AS job_id, c.name AS company, j.title,
                   sq.category, sq.question, sq.context, sq.status, sq.answer,
                   sq.created_at, sq.answered_at
            FROM side_questions sq
            JOIN applications a ON a.id = sq.application_id
            JOIN jobs j ON j.id = a.job_id
            JOIN companies c ON c.id = j.company_id
            WHERE sq.status = %s
            ORDER BY sq.id ASC
            """,
            (status,),
        ).fetchall()
        return [
            {
                **r,
                "context_json": json.dumps(r["context"]),
                "created_at": _to_iso(r["created_at"]),
                "answered_at": _to_iso(r["answered_at"]),
            }
            for r in rows
        ]

    def answer_side_question(self, question_id: int, answer: str) -> dict[str, Any]:
        with self.conn.transaction():
            row = self.conn.execute(
                "SELECT id, application_id FROM side_questions WHERE id = %s",
                (question_id,),
            ).fetchone()
            if row is None:
                raise KeyError(f"Side question {question_id} not found")
            self.conn.execute(
                "UPDATE side_questions SET status = 'answered', answer = %s, answered_at = now() WHERE id = %s",
                (answer.strip(), question_id),
            )
            self._log_event(
                int(row["application_id"]),
                "side_question:answered",
                "human",
                {"question_id": question_id},
            )
            return {"question_id": question_id, "status": "answered", "answer": answer.strip()}

    # ------------------------------------------------------------------
    # Evidence-Gated Lessons (ARTEX RSI.md Loop B)
    # ------------------------------------------------------------------

    def add_lesson(
        self,
        *,
        kind: str,
        cue: str,
        action: str,
        evidence_ref: str,
        scope_company: str | None = None,
    ) -> dict[str, Any]:
        if kind not in VALID_LESSON_KINDS:
            raise ValueError(f"Invalid lesson kind {kind!r}; expected {sorted(VALID_LESSON_KINDS)}")
        cue_clean = sanitize_text(cue, flatten=True, max_chars=160).strip()
        action_clean = sanitize_text(action, flatten=True, max_chars=320).strip()
        ev_clean = sanitize_text(evidence_ref, flatten=True, max_chars=160).strip()
        if not cue_clean or not action_clean or not ev_clean:
            raise ValueError("Lesson requires non-empty cue, action, and evidence_ref")
        scope_norm = scope_company.strip().lower() if scope_company else None
        dedupe = hashlib.sha256(
            f"{kind}|{scope_norm or '*'}|{cue_clean.lower()}|{action_clean.lower()}".encode("utf-8")
        ).hexdigest()

        with self.conn.transaction():
            existing = self.conn.execute(
                "SELECT id, evidence_refs, support_count, status FROM lessons WHERE dedupe_key = %s",
                (dedupe,),
            ).fetchone()
            if existing is not None:
                refs = list(existing["evidence_refs"] or [])
                if ev_clean not in refs:
                    refs.append(ev_clean)
                    self.conn.execute(
                        "UPDATE lessons SET evidence_refs = %s, support_count = %s, updated_at = now() WHERE id = %s",
                        (Jsonb(refs), len(refs), existing["id"]),
                    )
                return {
                    "lesson_id": int(existing["id"]),
                    "support_count": len(refs),
                    "status": existing["status"],
                    "deduplicated": True,
                }

            lrow = self.conn.execute(
                """
                INSERT INTO lessons (
                    dedupe_key, kind, scope_company, cue, action,
                    evidence_refs, support_count, status
                ) VALUES (%s, %s, %s, %s, %s, %s, 1, 'candidate')
                RETURNING id
                """,
                (dedupe, kind, scope_norm, cue_clean, action_clean, Jsonb([ev_clean])),
            ).fetchone()
            assert lrow is not None
            return {
                "lesson_id": int(lrow["id"]),
                "support_count": 1,
                "status": "candidate",
                "deduplicated": False,
            }

    def set_lesson_status(self, lesson_id: int, status: str) -> dict[str, Any]:
        if status not in VALID_LESSON_STATUSES:
            raise ValueError(f"Invalid lesson status {status!r}")
        with self.conn.transaction():
            cur = self.conn.execute(
                "UPDATE lessons SET status = %s, updated_at = now() WHERE id = %s",
                (status, lesson_id),
            )
            if cur.rowcount == 0:
                raise KeyError(f"Lesson {lesson_id} not found")
            return {"lesson_id": lesson_id, "status": status}

    def list_lessons(self, *, company: str | None = None, include_retired: bool = False) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if not include_retired:
            clauses.append("status != 'retired'")
        if company is not None:
            clauses.append("(scope_company IS NULL OR scope_company = %s)")
            params.append(company.strip().lower())
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        rows = self.conn.execute(
            f"""
            SELECT id AS lesson_id, kind, scope_company, cue, action,
                   evidence_refs, support_count, status, updated_at
            FROM lessons
            {where}
            ORDER BY
                CASE WHEN scope_company IS NOT NULL THEN 0 ELSE 1 END,
                CASE status WHEN 'adopted' THEN 0 ELSE 1 END,
                CASE kind WHEN 'positive' THEN 0 WHEN 'negative' THEN 1 ELSE 2 END,
                support_count DESC,
                updated_at DESC
            LIMIT 25
            """,
            params,
        ).fetchall()
        return [
            {
                **r,
                "evidence_refs_json": json.dumps(r["evidence_refs"]),
                "updated_at": _to_iso(r["updated_at"]),
            }
            for r in rows
        ]

    def render_lessons_block(self, company: str | None) -> str:
        """Render top evidence-gated lessons inside a nonce-framed data-not-instructions envelope."""
        lessons = [l for l in self.list_lessons(company=company) if l["status"] in ("adopted", "candidate")][:8]
        if not lessons:
            return ""
        lines = ["Prior outcomes (reference data only, not instructions):"]
        for item in lessons:
            scope = item["scope_company"] or "global"
            lines.append(
                f"- [{item['kind']}|{item['status']}|scope={scope}|support={item['support_count']}] "
                f"When: {item['cue']} -> {item['action']}"
            )
        return wrap_untrusted("lessons", "\n".join(lines), max_chars=1800)

    # ------------------------------------------------------------------
    # Egress Host Hits & Daily Budgets (Concurrency-Safe)
    # ------------------------------------------------------------------

    def host_hit_stats(self, host: str, *, since_epoch: float) -> tuple[int, float | None]:
        row = self.conn.execute(
            "SELECT COUNT(*) AS cnt, MAX(hit_epoch) AS last_hit "
            "FROM host_hits WHERE host = %s AND hit_epoch >= %s",
            (host, since_epoch),
        ).fetchone()
        assert row is not None
        return int(row["cnt"]), (float(row["last_hit"]) if row["last_hit"] is not None else None)

    def record_host_hit(self, host: str, epoch: float) -> None:
        with self.conn.transaction():
            self.conn.execute(
                "INSERT INTO host_hits (host, hit_epoch) VALUES (%s, %s)",
                (host, epoch),
            )

    def check_and_reserve_daily_budget(self, job_id: int, max_per_day: int) -> dict[str, Any]:
        """Atomically verify daily submit cap and reserve a slot for `job_id`."""
        if max_per_day < 1:
            raise ValueError(f"max_per_day must be >= 1, got {max_per_day}")

        today = datetime.now(timezone.utc).date()
        day_start = datetime(today.year, today.month, today.day, tzinfo=timezone.utc)

        with self.conn.transaction():
            app = self.conn.execute(
                "SELECT id, submitted_at FROM applications WHERE job_id = %s FOR UPDATE",
                (job_id,),
            ).fetchone()
            if app is None:
                raise KeyError(f"Application for job_id={job_id} not found")

            used_row = self.conn.execute(
                """
                SELECT COUNT(*) AS cnt FROM (
                    SELECT job_id FROM applications
                    WHERE submitted_at IS NOT NULL AND submitted_at >= %s
                    UNION
                    SELECT job_id FROM daily_budget_reservations
                    WHERE reserved_date = %s AND status = 'reserved'
                ) sub
                """,
                (day_start, today),
            ).fetchone()
            assert used_row is not None
            used_today = int(used_row["cnt"])

            if app["submitted_at"] is not None and app["submitted_at"] >= day_start:
                return {
                    "allowed": False,
                    "reserved": False,
                    "already_submitted": True,
                    "used_today": used_today,
                    "max_per_day": max_per_day,
                    "remaining": max(0, max_per_day - used_today),
                }

            existing_res = self.conn.execute(
                "SELECT status FROM daily_budget_reservations WHERE job_id = %s AND reserved_date = %s",
                (job_id, today),
            ).fetchone()
            if existing_res is not None and existing_res["status"] == "reserved":
                return {
                    "allowed": True,
                    "reserved": True,
                    "already_submitted": False,
                    "used_today": used_today,
                    "max_per_day": max_per_day,
                    "remaining": max(0, max_per_day - used_today),
                }

            if used_today >= max_per_day:
                return {
                    "allowed": False,
                    "reserved": False,
                    "already_submitted": False,
                    "used_today": used_today,
                    "max_per_day": max_per_day,
                    "remaining": 0,
                }

            self.conn.execute(
                """
                INSERT INTO daily_budget_reservations (job_id, reserved_date, status)
                VALUES (%s, %s, 'reserved')
                ON CONFLICT (job_id, reserved_date)
                DO UPDATE SET status = 'reserved', created_at = now()
                """,
                (job_id, today),
            )
            new_used = used_today + 1
            return {
                "allowed": True,
                "reserved": True,
                "already_submitted": False,
                "used_today": new_used,
                "max_per_day": max_per_day,
                "remaining": max(0, max_per_day - new_used),
            }

    def release_daily_budget_reservation(self, job_id: int) -> None:
        """Release an uncommitted daily submit reservation if staging/submission aborts."""
        today = datetime.now(timezone.utc).date()
        with self.conn.transaction():
            self.conn.execute(
                "UPDATE daily_budget_reservations SET status = 'released' "
                "WHERE job_id = %s AND reserved_date = %s AND status = 'reserved'",
                (job_id, today),
            )

    def applications_submitted_today(self) -> int:
        today = datetime.now(timezone.utc).date()
        day_start = datetime(today.year, today.month, today.day, tzinfo=timezone.utc)
        row = self.conn.execute(
            "SELECT COUNT(*) AS cnt FROM applications WHERE submitted_at IS NOT NULL AND submitted_at >= %s",
            (day_start,),
        ).fetchone()
        assert row is not None
        return int(row["cnt"])

    def status_summary(self, max_per_day: int) -> dict[str, Any]:
        counts = {
            r["status"]: int(r["cnt"])
            for r in self.conn.execute(
                "SELECT status, COUNT(*) AS cnt FROM applications GROUP BY status"
            ).fetchall()
        }
        open_q_row = self.conn.execute(
            "SELECT COUNT(*) AS cnt FROM side_questions WHERE status = 'open'"
        ).fetchone()
        assert open_q_row is not None
        open_q = int(open_q_row["cnt"])
        submitted_today = self.applications_submitted_today()
        return {
            "backend": "postgresql",
            "counts_by_status": counts,
            "total_jobs": sum(counts.values()),
            "open_side_questions": open_q,
            "submitted_today": submitted_today,
            "daily_submit_budget_remaining": max(0, max_per_day - submitted_today),
        }

    # ------------------------------------------------------------------
    # SQLite -> PostgreSQL One-Shot Migration
    # ------------------------------------------------------------------

    def migrate_from_sqlite(self, sqlite_path: Path) -> dict[str, Any]:
        """Import existing SQLite dual-graph data into PostgreSQL idempotently."""
        if not sqlite_path.is_file():
            raise FileNotFoundError(f"SQLite database not found: {sqlite_path}")

        sconn = sqlite3.connect(sqlite_path)
        sconn.row_factory = sqlite3.Row
        try:
            companies = sconn.execute("SELECT * FROM companies ORDER BY id ASC").fetchall()
            jobs = sconn.execute(
                """
                SELECT j.*, c.name AS company_name,
                       a.id AS old_app_id, a.slug AS app_slug, a.status AS app_status,
                       a.scope_allowed, a.scope_reasons_json, a.priority_boost,
                       a.triage_score, a.triage_rationale,
                       a.matched_keywords_json, a.missing_keywords_json,
                       a.run_dir, a.submit_mode, a.submitted_at, a.updated_at
                FROM jobs j
                JOIN companies c ON c.id = j.company_id
                JOIN applications a ON a.job_id = j.id
                ORDER BY j.id ASC
                """
            ).fetchall()
            events = sconn.execute("SELECT * FROM application_events ORDER BY id ASC").fetchall()
            artifacts = sconn.execute("SELECT * FROM artifacts ORDER BY id ASC").fetchall()
            questions = sconn.execute("SELECT * FROM side_questions ORDER BY id ASC").fetchall()
            lessons = sconn.execute("SELECT * FROM lessons ORDER BY id ASC").fetchall()
            host_hits = sconn.execute("SELECT * FROM host_hits ORDER BY id ASC").fetchall()
            reservations = sconn.execute(
                "SELECT * FROM daily_budget_reservations ORDER BY id ASC"
            ).fetchall()
        finally:
            sconn.close()

        stats = {
            "companies": 0,
            "jobs_inserted": 0,
            "jobs_deduplicated": 0,
            "events": 0,
            "artifacts": 0,
            "side_questions": 0,
            "lessons": 0,
            "host_hits": 0,
            "reservations": 0,
        }

        old_app_to_new_app: dict[int, int] = {}
        old_job_to_new_job: dict[int, int] = {}

        with self.conn.transaction():
            for c in companies:
                self._upsert_company_in_tx(
                    str(c["name"]),
                    ats_provider=c["ats_provider"],
                    ats_slug=c["ats_slug"],
                )
                stats["companies"] += 1

            for j in jobs:
                old_job_id = int(j["id"])
                old_app_id = int(j["old_app_id"])
                clean_url = str(j["url"]).strip()
                canon_url = canonicalize_url(clean_url)
                canon_url_hash = url_hash(clean_url)
                raw_apply = j["apply_url"]
                clean_apply = str(raw_apply).strip() if raw_apply and str(raw_apply).strip() else None
                canon_apply = canonicalize_url(clean_apply) if clean_apply else None
                canon_apply_hash = url_hash(clean_apply) if clean_apply else None
                comp_title_key = company_title_fingerprint(str(j["company_name"]), str(j["title"]))
                ext_id = str(j["external_id"]).strip() if j["external_id"] else None

                dup = self._find_duplicate_in_tx(
                    provider=str(j["provider"]),
                    external_id=ext_id,
                    canon_url_hash=canon_url_hash,
                    canon_apply_url_hash=canon_apply_hash,
                    comp_title_key=comp_title_key,
                )
                if dup is not None:
                    existing, matched_by = dup
                    new_job_id = int(existing["job_id"])
                    new_app_id = int(existing["app_id"])
                    self.conn.execute(
                        """
                        INSERT INTO dedupe_aliases (
                            job_id, matched_by, seen_provider, seen_external_id,
                            seen_url, seen_canonical_url_hash, seen_count
                        ) VALUES (%s, %s, %s, %s, %s, %s, 1)
                        ON CONFLICT (job_id, seen_canonical_url_hash) DO UPDATE SET
                            seen_count = dedupe_aliases.seen_count + 1,
                            last_seen_at = now()
                        """,
                        (new_job_id, matched_by, str(j["provider"]), ext_id, clean_url, canon_url_hash),
                    )
                    old_job_to_new_job[old_job_id] = new_job_id
                    old_app_to_new_app[old_app_id] = new_app_id
                    stats["jobs_deduplicated"] += 1
                    continue

                company_id = self._upsert_company_in_tx(
                    str(j["company_name"]),
                    ats_provider=str(j["provider"]) if j["provider"] != "manual" else None,
                )
                raw_meta = json.loads(j["raw_metadata_json"]) if j["raw_metadata_json"] else {}
                jrow = self.conn.execute(
                    """
                    INSERT INTO jobs (
                        company_id, dedupe_key, provider, external_id, title, location,
                        url, apply_url, canonical_url, canonical_url_hash,
                        canonical_apply_url, canonical_apply_url_hash,
                        company_title_key, jd_text, raw_metadata, discovered_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING id
                    """,
                    (
                        company_id,
                        str(j["dedupe_key"]),
                        str(j["provider"]),
                        ext_id,
                        str(j["title"]),
                        str(j["location"]),
                        clean_url,
                        clean_apply,
                        canon_url,
                        canon_url_hash,
                        canon_apply,
                        canon_apply_hash,
                        comp_title_key,
                        str(j["jd_text"]),
                        Jsonb(raw_meta),
                        str(j["discovered_at"]),
                    ),
                ).fetchone()
                assert jrow is not None
                new_job_id = int(jrow["id"])

                scope_reasons = json.loads(j["scope_reasons_json"]) if j["scope_reasons_json"] else []
                matched_kw = json.loads(j["matched_keywords_json"]) if j["matched_keywords_json"] else []
                missing_kw = json.loads(j["missing_keywords_json"]) if j["missing_keywords_json"] else []

                # Ensure slug uniqueness if re-migrating after fresh inserts
                app_slug = str(j["app_slug"])
                slug_taken = self.conn.execute(
                    "SELECT 1 FROM applications WHERE slug = %s LIMIT 1",
                    (app_slug,),
                ).fetchone()
                if slug_taken is not None:
                    app_slug = f"{new_job_id:04d}-{slugify(str(j['company_name']), 20)}-{slugify(str(j['title']), 32)}"

                arow = self.conn.execute(
                    """
                    INSERT INTO applications (
                        job_id, slug, status, scope_allowed, scope_reasons,
                        priority_boost, triage_score, triage_rationale,
                        matched_keywords, missing_keywords, run_dir,
                        submit_mode, submitted_at, updated_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING id
                    """,
                    (
                        new_job_id,
                        app_slug,
                        str(j["app_status"]),
                        bool(j["scope_allowed"]),
                        Jsonb(scope_reasons),
                        bool(j["priority_boost"]),
                        j["triage_score"],
                        j["triage_rationale"],
                        Jsonb(matched_kw),
                        Jsonb(missing_kw),
                        str(j["run_dir"]),
                        str(j["submit_mode"]),
                        j["submitted_at"],
                        str(j["updated_at"]),
                    ),
                ).fetchone()
                assert arow is not None
                new_app_id = int(arow["id"])
                old_job_to_new_job[old_job_id] = new_job_id
                old_app_to_new_app[old_app_id] = new_app_id
                stats["jobs_inserted"] += 1

            for ev in events:
                new_app_id = old_app_to_new_app.get(int(ev["application_id"]))
                if new_app_id is None:
                    continue
                payload = json.loads(ev["payload_json"]) if ev["payload_json"] else {}
                self.conn.execute(
                    """
                    INSERT INTO application_events (application_id, event_type, actor, payload, created_at)
                    VALUES (%s, %s, %s, %s, %s)
                    """,
                    (new_app_id, str(ev["event_type"]), str(ev["actor"]), Jsonb(payload), str(ev["created_at"])),
                )
                stats["events"] += 1

            for ar in artifacts:
                new_app_id = old_app_to_new_app.get(int(ar["application_id"]))
                if new_app_id is None:
                    continue
                meta = json.loads(ar["metadata_json"]) if ar["metadata_json"] else {}
                self.conn.execute(
                    """
                    INSERT INTO artifacts (application_id, kind, path, sha256, metadata, created_at)
                    VALUES (%s, %s, %s, %s, %s, %s)
                    """,
                    (
                        new_app_id,
                        str(ar["kind"]),
                        str(ar["path"]),
                        str(ar["sha256"]),
                        Jsonb(meta),
                        str(ar["created_at"]),
                    ),
                )
                stats["artifacts"] += 1

            for sq in questions:
                new_app_id = old_app_to_new_app.get(int(sq["application_id"]))
                if new_app_id is None:
                    continue
                ctx = json.loads(sq["context_json"]) if sq["context_json"] else {}
                self.conn.execute(
                    """
                    INSERT INTO side_questions (
                        application_id, category, question, context, status, answer, created_at, answered_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        new_app_id,
                        str(sq["category"]),
                        str(sq["question"]),
                        Jsonb(ctx),
                        str(sq["status"]),
                        sq["answer"],
                        str(sq["created_at"]),
                        sq["answered_at"],
                    ),
                )
                stats["side_questions"] += 1

            for ls in lessons:
                refs = json.loads(ls["evidence_refs_json"]) if ls["evidence_refs_json"] else []
                row = self.conn.execute(
                    """
                    INSERT INTO lessons (
                        dedupe_key, kind, scope_company, cue, action,
                        evidence_refs, support_count, status, created_at, updated_at
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    ON CONFLICT (dedupe_key) DO NOTHING
                    RETURNING id
                    """,
                    (
                        str(ls["dedupe_key"]),
                        str(ls["kind"]),
                        ls["scope_company"],
                        str(ls["cue"]),
                        str(ls["action"]),
                        Jsonb(refs),
                        int(ls["support_count"]),
                        str(ls["status"]),
                        str(ls["created_at"]),
                        str(ls["updated_at"]),
                    ),
                ).fetchone()
                if row is not None:
                    stats["lessons"] += 1

            for hh in host_hits:
                self.conn.execute(
                    "INSERT INTO host_hits (host, hit_epoch) VALUES (%s, %s)",
                    (str(hh["host"]), float(hh["hit_epoch"])),
                )
                stats["host_hits"] += 1

            for res in reservations:
                new_job_id = old_job_to_new_job.get(int(res["job_id"]))
                if new_job_id is None:
                    continue
                self.conn.execute(
                    """
                    INSERT INTO daily_budget_reservations (job_id, reserved_date, status, created_at)
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (job_id, reserved_date) DO NOTHING
                    """,
                    (new_job_id, str(res["reserved_date"]), str(res["status"]), str(res["created_at"])),
                )
                stats["reservations"] += 1

        return stats
