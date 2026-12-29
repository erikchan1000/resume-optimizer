"""Spec-compliant local JobSwarm MCP Server (stdio JSON-RPC 2.0).

Implements MCP protocol versions ``2025-03-26`` and ``2024-11-05`` over
newline-delimited JSON-RPC 2.0 on ``sys.stdin`` / ``sys.stdout``, with
diagnostics written strictly to ``sys.stderr``.

Heavy ``jobswarm`` submodules are imported lazily inside handlers so
``python3 -m jobswarm.mcp_server`` cold-boots into its read loop in <50ms.
"""

from __future__ import annotations

import contextlib
import json
import math
import sys
import traceback
from pathlib import Path
from typing import Any, Callable, Literal
from urllib.parse import urlparse

SERVER_NAME = "jobswarm"
SERVER_VERSION = "0.1.0"
SUPPORTED_PROTOCOL_VERSIONS = ("2025-03-26", "2024-11-05")
DEFAULT_PROTOCOL_VERSION = "2025-03-26"

# JSON-RPC 2.0 & MCP error codes
PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603
RESOURCE_NOT_FOUND = -32002

_VALID_STATUSES = [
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
]

_BOARD_PROVIDERS = [
    "greenhouse",
    "lever",
    "ashby",
    "rippling",
    "workable",
    "smartrecruiters",
    "custom",
]


def _log(msg: str) -> None:
    sys.stderr.write(f"[jobswarm-mcp] {msg}\n")
    sys.stderr.flush()


class JsonRpcError(Exception):
    """Structured JSON-RPC 2.0 protocol error."""

    def __init__(self, code: int, message: str, data: Any = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.data = data


# ---------------------------------------------------------------------------
# Tool Definitions (static JSON Schemas for instant tools/list cold-boot)
# ---------------------------------------------------------------------------

def _obj_schema(
    properties: dict[str, Any],
    required: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
        "additionalProperties": False,
    }


TOOLS_CATALOG: list[dict[str, Any]] = [
    {
        "name": "jobswarm_status",
        "description": (
            "Get JobSwarm dual-graph dashboard counts, open side questions, "
            "and candidate onboarding completion."
        ),
        "inputSchema": _obj_schema({}),
    },
    {
        "name": "jobswarm_list_boards",
        "description": "List configured ATS job boards stored in PostgreSQL.",
        "inputSchema": _obj_schema(
            {
                "enabled_only": {
                    "type": "boolean",
                    "description": "If true, return only enabled boards (default false).",
                    "default": False,
                }
            }
        ),
    },
    {
        "name": "jobswarm_add_board",
        "description": (
            "Register or update an ATS job board from any URL; auto-detects "
            "provider (greenhouse, lever, ashby, rippling, workable, smartrecruiters, or custom) and slug."
        ),
        "inputSchema": _obj_schema(
            {
                "board_url": {"type": "string", "minLength": 1, "description": "Job board or careers page URL."},
                "company": {"type": "string", "description": "Optional explicit company name override."},
                "provider": {"type": "string", "enum": _BOARD_PROVIDERS, "description": "Optional ATS provider override."},
                "slug": {"type": "string", "description": "Optional ATS board slug override."},
                "disabled": {"type": "boolean", "default": False, "description": "If true, store board disabled."},
            },
            required=["board_url"],
        ),
    },
    {
        "name": "jobswarm_discover",
        "description": (
            "Run ATS discovery across all enabled boards or a single company, "
            "applying Scope Gate and multi-key dedupe. Returns compact stats and in_scope_job_ids."
        ),
        "inputSchema": _obj_schema(
            {
                "company": {"type": "string", "description": "Optional company name to restrict discovery to one board."},
            }
        ),
    },
    {
        "name": "jobswarm_rescope",
        "description": (
            "Re-evaluate the Scope Gate across existing PostgreSQL jobs after targeting filter changes."
        ),
        "inputSchema": _obj_schema(
            {
                "include_triaged": {
                    "type": "boolean",
                    "default": False,
                    "description": "If true, also re-evaluate already-triaged jobs.",
                }
            }
        ),
    },
    {
        "name": "jobswarm_check_dedupe",
        "description": (
            "Multi-key deduplication lookup by job URL, provider+external_id, or company+title."
        ),
        "inputSchema": _obj_schema(
            {
                "url": {"type": "string", "description": "Job posting or apply URL."},
                "provider": {"type": "string", "description": "ATS provider name."},
                "external_id": {"type": "string", "description": "Provider-specific external job ID."},
                "company": {"type": "string", "description": "Company name (used with title)."},
                "title": {"type": "string", "description": "Job title (used with company)."},
            }
        ),
    },
    {
        "name": "jobswarm_list_jobs",
        "description": "Query jobs in the PostgreSQL dual-graph ledger filtered by status and/or company.",
        "inputSchema": _obj_schema(
            {
                "status": {"type": "string", "enum": _VALID_STATUSES, "description": "Optional application status filter."},
                "company": {"type": "string", "description": "Optional case-insensitive company substring filter."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 500, "default": 50},
            }
        ),
    },
    {
        "name": "jobswarm_get_job",
        "description": (
            "Fetch a compact or full job bundle including nonce-framed untrusted JD, "
            "evidence-gated lessons, and candidate context."
        ),
        "inputSchema": _obj_schema(
            {
                "job_id": {"type": "integer", "minimum": 1, "description": "Target job_id in PostgreSQL."},
                "compact": {
                    "type": "boolean",
                    "default": True,
                    "description": "If true (default), strip JD boilerplate and return lean bundle.",
                },
                "max_jd_chars": {"type": "integer", "minimum": 200, "maximum": 50000, "default": 6000},
            },
            required=["job_id"],
        ),
    },
    {
        "name": "jobswarm_save_triage_batch",
        "description": (
            "Atomically save an array of triage verdicts (score 0-10, rationale, matched/missing keywords) to PostgreSQL."
        ),
        "inputSchema": _obj_schema(
            {
                "verdicts": {
                    "type": "array",
                    "minItems": 1,
                    "items": _obj_schema(
                        {
                            "job_id": {"type": "integer", "minimum": 1},
                            "score": {"type": "number", "minimum": 0.0, "maximum": 10.0},
                            "rationale": {"type": "string", "minLength": 1},
                            "matched_keywords": {"type": "array", "items": {"type": "string"}, "default": []},
                            "missing_keywords": {"type": "array", "items": {"type": "string"}, "default": []},
                        },
                        required=["job_id", "score", "rationale"],
                    ),
                },
                "actor": {"type": "string", "minLength": 1, "default": "triage-batch-agent"},
            },
            required=["verdicts"],
        ),
    },
    {
        "name": "jobswarm_verify_resume",
        "description": (
            "Validate tailored resume JSON against experience_bank.yaml, render 1-page Chrome PDF + PNG, "
            "and register SHA-256 artifacts in PostgreSQL."
        ),
        "inputSchema": _obj_schema(
            {
                "job_id": {"type": "integer", "minimum": 1, "description": "Target job_id in PostgreSQL."},
                "resume_json_dict": {"type": "object", "description": "TailoredResume JSON object."},
                "also_docx": {"type": "boolean", "default": False, "description": "Also render DOCX output."},
            },
            required=["job_id", "resume_json_dict"],
        ),
    },
    {
        "name": "jobswarm_get_filters",
        "description": "Fetch active targeting filters from PostgreSQL (or targeting.yaml fallback if unseeded).",
        "inputSchema": _obj_schema({}),
    },
    {
        "name": "jobswarm_update_filters",
        "description": "Update active PostgreSQL targeting filters and optionally rescope existing jobs.",
        "inputSchema": _obj_schema(
            {
                "name": {"type": "string", "minLength": 1, "default": "default"},
                "is_active": {"type": "boolean", "default": True},
                "include_titles": {"type": "array", "items": {"type": "string"}},
                "exclude_titles": {"type": "array", "items": {"type": "string"}},
                "preferred_locations": {"type": "array", "items": {"type": "string"}},
                "exclude_locations": {"type": "array", "items": {"type": "string"}},
                "allow_remote": {"type": "boolean"},
                "company_blocklist": {"type": "array", "items": {"type": "string"}},
                "priority_companies": {"type": "array", "items": {"type": "string"}},
                "must_have_keywords": {"type": "array", "items": {"type": "string"}},
                "nice_to_have_keywords": {"type": "array", "items": {"type": "string"}},
                "min_triage_score": {"type": "number", "minimum": 0.0, "maximum": 10.0},
                "reapply_cooldown_days": {"type": "integer", "minimum": 0},
                "max_applications_per_company": {"type": "integer", "minimum": 1},
                "min_host_delay_seconds": {"type": "number", "minimum": 0.0},
                "submit_default_mode": {"type": "string", "enum": ["dry-run", "stage", "auto"]},
                "source": {"type": "string", "default": "manual"},
                "seed_role_text": {"type": "string"},
                "rescope": {"type": "boolean", "default": False, "description": "Re-evaluate Scope Gate after saving."},
                "include_triaged": {"type": "boolean", "default": False, "description": "Include triaged jobs when rescoping."},
            }
        ),
    },
    {
        "name": "jobswarm_distill_filters",
        "description": (
            "Auto-distill search targeting filters from experience_bank.yaml and optional seed_role_text; "
            "optionally persists to PostgreSQL."
        ),
        "inputSchema": _obj_schema(
            {
                "seed_role_text": {"type": "string", "description": "Optional target job title or JD snippet."},
                "seed_title": {"type": "string", "description": "Optional explicit target job title."},
                "save": {"type": "boolean", "default": False, "description": "If true, save as active filter in PostgreSQL."},
            }
        ),
    },
    {
        "name": "jobswarm_get_candidate_context",
        "description": (
            "Fetch the 12 personal discovery prompts (answered + unanswered) and verified engineering achievements bank."
        ),
        "inputSchema": _obj_schema({}),
    },
    {
        "name": "jobswarm_answer_context_prompt",
        "description": "Save the candidate's answer to one of the personal discovery prompts in PostgreSQL.",
        "inputSchema": _obj_schema(
            {
                "prompt_key": {"type": "string", "minLength": 1, "description": "Discovery prompt key (e.g. standout_edge)."},
                "answer": {"type": "string", "minLength": 1, "description": "Candidate's grounded answer."},
            },
            required=["prompt_key", "answer"],
        ),
    },
    {
        "name": "jobswarm_onboarding_next",
        "description": (
            "Interactive LLM-session onboarding stepper: returns onboarding progress, any missing "
            "ATS eligibility/legal defaults (work authorization, sponsorship, passport country, "
            "non-compete, arbitration agreement), and the next unanswered Personal Discovery prompt(s) "
            "with rubric guidance and verified achievement evidence hints."
        ),
        "inputSchema": _obj_schema(
            {
                "batch_size": {
                    "type": "integer",
                    "minimum": 1,
                    "maximum": 12,
                    "default": 1,
                    "description": "How many unanswered prompts to return at once (1 for one-by-one interview, 3 for compact batch).",
                },
                "category": {
                    "type": "string",
                    "description": "Optional category filter (Positioning, Technical depth, Leadership & collaboration, Goals & fit).",
                },
                "include_optional_legal": {
                    "type": "boolean",
                    "default": False,
                    "description": "Also surface optional legal disclosure prompts (FINRA/OBA, government official) when unset.",
                },
            }
        ),
    },
    {
        "name": "jobswarm_set_application_answers",
        "description": (
            "Validate and atomically save candidate ATS form defaults (work_authorization.us_citizen, "
            "work_authorization.authorized_in_us, work_authorization.requires_sponsorship, "
            "work_authorization.willing_to_relocate, identity.passport_country, legal.non_compete, "
            "legal.arbitration_agreement, etc.) into profile/application_answers.yaml."
        ),
        "inputSchema": _obj_schema(
            {
                "updates": {
                    "type": "object",
                    "description": (
                        "Mapping of dotted 'section.field' keys (e.g. {'work_authorization.requires_sponsorship': false, "
                        "'legal.non_compete': false, 'legal.arbitration_agreement': true, 'identity.passport_country': 'United States'}) "
                        "or nested section dicts."
                    ),
                },
            },
            required=["updates"],
        ),
    },
    {
        "name": "jobswarm_add_achievement",
        "description": (
            "Save or update a verified engineering achievement in PostgreSQL candidate_achievements "
            "so the swarm can draw on it when answering custom ATS questions."
        ),
        "inputSchema": _obj_schema(
            {
                "slug": {"type": "string", "minLength": 1},
                "title": {"type": "string", "minLength": 1},
                "project_or_company": {"type": "string", "minLength": 1},
                "category": {"type": "string", "minLength": 1},
                "summary": {"type": "string", "minLength": 1},
                "timeframe": {"type": "string", "default": ""},
                "technical_details": {"type": "string", "default": ""},
                "impact": {"type": "string", "default": ""},
                "truth_caveats": {"type": "string", "default": ""},
                "tags": {"type": "array", "items": {"type": "string"}, "default": []},
                "source_ref": {"type": "string", "default": ""},
            },
            required=["slug", "title", "project_or_company", "category", "summary"],
        ),
    },
    {
        "name": "jobswarm_prepare_swarm_run",
        "description": (
            "Swarm-launcher helper: queries PostgreSQL for eligible job_ids for a workflow stage, "
            "checks onboarding & open blockers, and returns the exact run_workflow ScriptPath, Args payload, "
            "and recommended concurrency/budget settings."
        ),
        "inputSchema": _obj_schema(
            {
                "stage": {"type": "string", "enum": ["triage", "tailor", "apply", "full"]},
                "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 40},
                "company": {"type": "string", "description": "Optional company substring filter."},
                "batch_size": {"type": "integer", "minimum": 1, "maximum": 20, "default": 8},
                "submit": {"type": "boolean", "default": False, "description": "Auto-submit flag for apply/full stages."},
                "headed": {"type": "boolean", "default": False, "description": "Headed browser flag for apply/full stages."},
            },
            required=["stage"],
        ),
    },
    {
        "name": "jobswarm_otp_ping",
        "description": (
            "Ping the Gmail Apps Script OTP bridge to verify URL, shared secret auth, "
            "and `jobswarm-otp` Gmail label health before starting ATS applications."
        ),
        "inputSchema": _obj_schema({}),
    },
    {
        "name": "jobswarm_wait_for_otp",
        "description": (
            "Poll the Gmail Apps Script OTP bridge for a matching, unconsumed email verification/security "
            "code (e.g., Greenhouse 8-char code or Ashby/Workday/Lever email OTP) with PostgreSQL "
            "consume-once tracking so the agent can enter the code and continue submitting an application."
        ),
        "inputSchema": _obj_schema(
            {
                "since_epoch": {
                    "type": "integer",
                    "minimum": 0,
                    "description": "Unix epoch lower bound recorded right before clicking Submit/Send Code (default: now - 30s).",
                },
                "provider": {
                    "type": "string",
                    "description": "ATS provider hint / metadata (e.g. greenhouse, ashby, lever, workday).",
                },
                "company": {
                    "type": "string",
                    "description": "Target company name hint / metadata (e.g. Stripe, Anthropic, TaskRabbit).",
                },
                "hints": {
                    "type": "array",
                    "items": {"type": "string", "minLength": 1},
                    "description": "Optional explicit sender/subject/company substring hints (defaults to [provider, company]).",
                },
                "timeout_s": {
                    "type": "number",
                    "minimum": 1.0,
                    "maximum": 300.0,
                    "default": 60.0,
                    "description": "Maximum seconds to poll for the email OTP (default 60).",
                },
                "poll_interval_s": {
                    "type": "number",
                    "minimum": 0.0,
                    "maximum": 30.0,
                    "default": 3.0,
                    "description": "Seconds between bridge polls (default 3).",
                },
                "no_db": {
                    "type": "boolean",
                    "default": False,
                    "description": "If true, skip PostgreSQL consume-once tracking in consumed_otp_messages.",
                },
            }
        ),
    },
]

RESOURCES_CATALOG: list[dict[str, Any]] = [
    {
        "uri": "jobswarm://profile/experience-bank",
        "name": "Experience Bank",
        "description": "Canonical candidate experience bank (profile/experience_bank.yaml).",
        "mimeType": "text/yaml",
    },
    {
        "uri": "jobswarm://profile/candidate-context",
        "name": "Candidate Context",
        "description": "Personal discovery prompts (answered + unanswered) and verified engineering achievements from PostgreSQL.",
        "mimeType": "application/json",
    },
    {
        "uri": "jobswarm://filters/active",
        "name": "Active Targeting Filters",
        "description": "Active PostgreSQL targeting filters (or targeting.yaml fallback).",
        "mimeType": "application/json",
    },
    {
        "uri": "jobswarm://status",
        "name": "Pipeline Status",
        "description": "Dual-graph pipeline counts and onboarding completion.",
        "mimeType": "application/json",
    },
]

PROMPTS_CATALOG: list[dict[str, Any]] = [
    {
        "name": "swarm_discover_and_tailor",
        "description": "Discover ATS jobs, run parallel batched triage, and tailor verified 1-page resumes.",
        "arguments": [
            {"name": "company", "description": "Optional company name to focus on.", "required": False},
            {"name": "limit", "description": "Maximum jobs per stage (default 24).", "required": False},
        ],
    },
    {
        "name": "onboard_profile",
        "description": "Complete personal discovery prompts, auto-distill targeting filters, and onboard ATS boards.",
        "arguments": [
            {"name": "board_url", "description": "Optional ATS board or careers page URL to add.", "required": False},
            {"name": "seed_role_text", "description": "Optional target role title or JD text.", "required": False},
        ],
    },
]


# ---------------------------------------------------------------------------
# Lazy Pydantic Input Models (built once on first tools/call)
# ---------------------------------------------------------------------------

def _build_validators() -> dict[str, Any]:
    from pydantic import BaseModel, ConfigDict, Field

    class StrictArgs(BaseModel):
        model_config = ConfigDict(extra="forbid")

    class EmptyArgs(StrictArgs):
        pass

    class ListBoardsArgs(StrictArgs):
        enabled_only: bool = False

    class AddBoardArgs(StrictArgs):
        board_url: str = Field(min_length=1)
        company: str | None = None
        provider: Literal[
            "greenhouse", "lever", "ashby", "rippling", "workable", "smartrecruiters", "custom"
        ] | None = None
        slug: str | None = None
        disabled: bool = False

    class DiscoverArgs(StrictArgs):
        company: str | None = None

    class RescopeArgs(StrictArgs):
        include_triaged: bool = False

    class CheckDedupeArgs(StrictArgs):
        url: str | None = None
        provider: str | None = None
        external_id: str | None = None
        company: str | None = None
        title: str | None = None

    class ListJobsArgs(StrictArgs):
        status: Literal[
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
        ] | None = None
        company: str | None = None
        limit: int = Field(default=50, ge=1, le=500)

    class GetJobArgs(StrictArgs):
        job_id: int = Field(ge=1)
        compact: bool = True
        max_jd_chars: int = Field(default=6000, ge=200, le=50000)

    class TriageVerdictArg(StrictArgs):
        job_id: int = Field(ge=1)
        score: float = Field(ge=0.0, le=10.0)
        rationale: str = Field(min_length=1)
        matched_keywords: list[str] = Field(default_factory=list)
        missing_keywords: list[str] = Field(default_factory=list)

    class SaveTriageBatchArgs(StrictArgs):
        verdicts: list[TriageVerdictArg] = Field(min_length=1)
        actor: str = Field(default="triage-batch-agent", min_length=1)

    class VerifyResumeArgs(StrictArgs):
        job_id: int = Field(ge=1)
        resume_json_dict: dict[str, Any]
        also_docx: bool = False

    class UpdateFiltersArgs(StrictArgs):
        name: str = Field(default="default", min_length=1)
        is_active: bool = True
        include_titles: list[str] | None = None
        exclude_titles: list[str] | None = None
        preferred_locations: list[str] | None = None
        exclude_locations: list[str] | None = None
        allow_remote: bool | None = None
        company_blocklist: list[str] | None = None
        priority_companies: list[str] | None = None
        must_have_keywords: list[str] | None = None
        nice_to_have_keywords: list[str] | None = None
        min_triage_score: float | None = Field(default=None, ge=0.0, le=10.0)
        reapply_cooldown_days: int | None = Field(default=None, ge=0)
        max_applications_per_company: int | None = Field(default=None, ge=1)
        min_host_delay_seconds: float | None = Field(default=None, ge=0.0)
        submit_default_mode: Literal["dry-run", "stage", "auto"] | None = None
        source: str = Field(default="manual", min_length=1)
        seed_role_text: str | None = None
        rescope: bool = False
        include_triaged: bool = False

    class DistillFiltersArgs(StrictArgs):
        seed_role_text: str | None = None
        seed_title: str | None = None
        save: bool = False

    class AnswerContextPromptArgs(StrictArgs):
        prompt_key: str = Field(min_length=1)
        answer: str = Field(min_length=1)

    class OnboardingNextArgs(StrictArgs):
        batch_size: int = Field(default=1, ge=1, le=12)
        category: str | None = None
        include_optional_legal: bool = False

    class SetApplicationAnswersArgs(StrictArgs):
        updates: dict[str, Any] = Field(min_length=1)

    class AddAchievementArgs(StrictArgs):
        slug: str = Field(min_length=1)
        title: str = Field(min_length=1)
        project_or_company: str = Field(min_length=1)
        category: str = Field(min_length=1)
        summary: str = Field(min_length=1)
        timeframe: str = ""
        technical_details: str = ""
        impact: str = ""
        truth_caveats: str = ""
        tags: list[str] = Field(default_factory=list)
        source_ref: str = ""

    class PrepareSwarmRunArgs(StrictArgs):
        stage: Literal["triage", "tailor", "apply", "full"]
        limit: int = Field(default=40, ge=1, le=200)
        company: str | None = None
        batch_size: int = Field(default=8, ge=1, le=20)
        submit: bool = False
        headed: bool = False

    class WaitForOtpArgs(StrictArgs):
        since_epoch: int | None = Field(default=None, ge=0)
        provider: str | None = None
        company: str | None = None
        hints: list[str] | None = None
        timeout_s: float = Field(default=60.0, ge=1.0, le=300.0)
        poll_interval_s: float = Field(default=3.0, ge=0.0, le=30.0)
        no_db: bool = False

    return {
        "jobswarm_status": EmptyArgs,
        "jobswarm_list_boards": ListBoardsArgs,
        "jobswarm_add_board": AddBoardArgs,
        "jobswarm_discover": DiscoverArgs,
        "jobswarm_rescope": RescopeArgs,
        "jobswarm_check_dedupe": CheckDedupeArgs,
        "jobswarm_list_jobs": ListJobsArgs,
        "jobswarm_get_job": GetJobArgs,
        "jobswarm_save_triage_batch": SaveTriageBatchArgs,
        "jobswarm_verify_resume": VerifyResumeArgs,
        "jobswarm_get_filters": EmptyArgs,
        "jobswarm_update_filters": UpdateFiltersArgs,
        "jobswarm_distill_filters": DistillFiltersArgs,
        "jobswarm_get_candidate_context": EmptyArgs,
        "jobswarm_answer_context_prompt": AnswerContextPromptArgs,
        "jobswarm_onboarding_next": OnboardingNextArgs,
        "jobswarm_set_application_answers": SetApplicationAnswersArgs,
        "jobswarm_add_achievement": AddAchievementArgs,
        "jobswarm_prepare_swarm_run": PrepareSwarmRunArgs,
        "jobswarm_otp_ping": EmptyArgs,
        "jobswarm_wait_for_otp": WaitForOtpArgs,
    }


# ---------------------------------------------------------------------------
# Server Implementation
# ---------------------------------------------------------------------------

class JobSwarmMCPServer:
    """In-process & stdio JSON-RPC 2.0 MCP server for JobSwarm."""

    def __init__(self, *, repo_root: Path | None = None, dsn: str | None = None) -> None:
        self._explicit_repo_root = repo_root
        self._dsn = dsn
        self._validators: dict[str, Any] | None = None
        self._initialized = False

    def _get_repo_root(self) -> Path:
        if self._explicit_repo_root is not None:
            return self._explicit_repo_root
        from jobswarm import get_repo_root

        return get_repo_root()

    def _open_db(self, root: Path) -> Any:
        from jobswarm.db import JobSwarmDB

        return JobSwarmDB(repo_root=root, dsn=self._dsn)

    def _get_validators(self) -> dict[str, Any]:
        if self._validators is None:
            self._validators = _build_validators()
        return self._validators

    # ------------------------------------------------------------------
    # Tool Handlers
    # ------------------------------------------------------------------

    def _tool_status(self, _args: Any) -> tuple[dict[str, Any], bool]:
        from jobswarm.profile import (
            find_unset_answer_fields,
            get_missing_onboarding_answers,
            load_application_answers,
            load_effective_targeting,
        )

        root = self._get_repo_root()
        answers = load_application_answers(root)
        unset_answers = find_unset_answer_fields(answers)
        missing_onboarding_answers = get_missing_onboarding_answers(answers)
        with self._open_db(root) as db:
            policy = load_effective_targeting(db, root)
            summary = db.status_summary()
            prompts = db.list_context_prompts()
            achievements = db.list_achievements()
            boards = db.list_boards(enabled_only=True)

        answered_prompts = sum(1 for p in prompts if str(p.get("answer") or "").strip())
        total_prompts = len(prompts)
        completion_pct = round((answered_prompts / total_prompts) * 100.0, 1) if total_prompts else 0.0
        return (
            {
                "ok": True,
                **summary,
                "enabled_boards": len(boards),
                "default_submit_mode": policy.submit_policy.default_mode,
                "onboarding": {
                    "answered_prompts": answered_prompts,
                    "total_prompts": total_prompts,
                    "completion_pct": completion_pct,
                    "achievements_count": len(achievements),
                    "unset_application_answers": unset_answers,
                    "missing_onboarding_answers": missing_onboarding_answers,
                    "application_answers_complete": len(missing_onboarding_answers) == 0,
                },
            },
            False,
        )

    def _tool_list_boards(self, args: Any) -> tuple[dict[str, Any], bool]:
        root = self._get_repo_root()
        with self._open_db(root) as db:
            boards = db.list_boards(enabled_only=args.enabled_only)
        return {"ok": True, "count": len(boards), "boards": boards}, False

    def _tool_add_board(self, args: Any) -> tuple[dict[str, Any], bool]:
        from jobswarm.dedupe import detect_board_from_url

        root = self._get_repo_root()
        detected = detect_board_from_url(args.board_url)
        provider = args.provider or detected["provider"]
        slug = args.slug or detected["slug"]
        company = args.company or detected["company"]
        resolved_url = detected["board_url"] or args.board_url
        with self._open_db(root) as db:
            board = db.upsert_board(
                company=company,
                provider=provider,
                slug=slug,
                board_url=resolved_url,
                enabled=not args.disabled,
                auto_detected=bool(args.provider is None and args.slug is None),
            )
        return {"ok": True, "board": board}, False

    def _tool_discover(self, args: Any) -> tuple[dict[str, Any], bool]:
        from jobswarm.ingest import fetch_board_jobs, ingest_postings
        from jobswarm.profile import load_boards, load_effective_targeting

        root = self._get_repo_root()
        results: list[dict[str, Any]] = []
        in_scope_job_ids: list[int] = []
        total_fetched = 0
        total_inserted = 0

        with self._open_db(root) as db:
            policy = load_effective_targeting(db, root)
            board_list = db.list_boards(enabled_only=True)
            if not board_list:
                db.seed_boards_from_yaml(load_boards(root).boards)
                board_list = db.list_boards(enabled_only=True)
            if args.company:
                board_list = [b for b in board_list if b["company"].lower() == args.company.lower()]
                if not board_list:
                    raise ValueError(f"No enabled board configured for company {args.company!r}")

            for board in board_list:
                board_id = board.get("id")
                try:
                    postings = fetch_board_jobs(board, db=db, policy=policy)
                    stats = ingest_postings(postings, db=db, policy=policy)
                    if board_id is not None:
                        db.update_board_sync_stats(int(board_id), job_count=int(stats["fetched"]), error=None)
                    total_fetched += int(stats["fetched"])
                    total_inserted += int(stats["inserted"])
                    in_scope_job_ids.extend(int(jid) for jid in stats["in_scope_job_ids"])
                    results.append({"company": board["company"], "provider": board["provider"], "ok": True, **stats})
                except Exception as exc:
                    if board_id is not None:
                        db.update_board_sync_stats(int(board_id), job_count=0, error=str(exc))
                    results.append(
                        {"company": board["company"], "provider": board["provider"], "ok": False, "error": str(exc)}
                    )

        all_ok = all(r["ok"] for r in results)
        return (
            {
                "ok": all_ok,
                "total_fetched": total_fetched,
                "total_inserted": total_inserted,
                "total_in_scope": len(in_scope_job_ids),
                "in_scope_job_ids": in_scope_job_ids,
                "boards": results,
            },
            not all_ok,
        )

    def _tool_rescope(self, args: Any) -> tuple[dict[str, Any], bool]:
        from jobswarm.profile import load_effective_targeting

        root = self._get_repo_root()
        with self._open_db(root) as db:
            policy = load_effective_targeting(db, root)
            stats = db.rescope_discovered_jobs(policy, include_triaged=args.include_triaged)
        return {"ok": True, **stats}, False

    def _tool_check_dedupe(self, args: Any) -> tuple[dict[str, Any], bool]:
        from jobswarm.profile import load_effective_targeting

        has_url = bool(args.url and args.url.strip())
        has_provider_id = bool(args.provider and args.external_id)
        has_company_title = bool(args.company and args.title)
        if not (has_url or has_provider_id or has_company_title):
            raise ValueError(
                "Provide at least one lookup key: `url`, `provider`+`external_id`, or `company`+`title`."
            )

        root = self._get_repo_root()
        with self._open_db(root) as db:
            policy = load_effective_targeting(db, root)
            res = db.check_dedupe(
                url=args.url,
                provider=args.provider,
                external_id=args.external_id,
                company=args.company,
                title=args.title,
                cooldown_days=policy.thresholds.reapply_cooldown_days,
            )
        return {"ok": True, **res}, False

    def _tool_list_jobs(self, args: Any) -> tuple[dict[str, Any], bool]:
        root = self._get_repo_root()
        with self._open_db(root) as db:
            rows = db.list_jobs(status=args.status, company=args.company, limit=args.limit)
        return {"ok": True, "count": len(rows), "jobs": rows}, False

    def _tool_get_job(self, args: Any) -> tuple[dict[str, Any], bool]:
        root = self._get_repo_root()
        with self._open_db(root) as db:
            if args.compact:
                bundle = db.get_compact_job_bundle(args.job_id, max_jd_chars=args.max_jd_chars)
            else:
                bundle = db.get_job_bundle(args.job_id)
        return {"ok": True, "job": bundle}, False

    def _tool_save_triage_batch(self, args: Any) -> tuple[dict[str, Any], bool]:
        from jobswarm.profile import load_effective_targeting

        root = self._get_repo_root()
        verdicts = [v.model_dump() for v in args.verdicts]
        with self._open_db(root) as db:
            policy = load_effective_targeting(db, root)
            results = db.save_triage_batch(
                verdicts,
                min_score=policy.thresholds.min_triage_score,
                actor=args.actor,
            )
        return {"ok": True, "count": len(results), "results": results}, False

    def _tool_verify_resume(self, args: Any) -> tuple[dict[str, Any], bool]:
        from jobswarm.models import TailoredResume
        from jobswarm.profile import load_experience_bank
        from jobswarm.render import render_resume_docx, render_resume_pdf
        from jobswarm.verify import build_semantic_diff, verify_tailored_resume

        root = self._get_repo_root()
        bank = load_experience_bank(root)
        tailored = TailoredResume.model_validate(args.resume_json_dict)

        report = verify_tailored_resume(tailored, bank)
        if not report.ok:
            return (
                {
                    "ok": False,
                    "stage": "truth_verification",
                    "verification": report.model_dump(),
                },
                True,
            )

        semantic_diff = build_semantic_diff(tailored, bank)
        with self._open_db(root) as db:
            bundle = db.get_job_bundle(args.job_id)
            run_dir = Path(bundle["run_dir"])
            run_dir.mkdir(parents=True, exist_ok=True)
            saved_json = run_dir / "tailored_resume.json"
            saved_json.write_text(tailored.model_dump_json(indent=2), encoding="utf-8")

            layout = render_resume_pdf(tailored, run_dir)
            docx_path: Path | None = None
            if args.also_docx:
                docx_path = render_resume_docx(tailored, run_dir / "Erik_Chan_Resume.docx")

            db.register_artifact(args.job_id, kind="tailored_json", path=saved_json)
            db.register_artifact(
                args.job_id,
                kind="resume_pdf",
                path=Path(layout.pdf_path),
                metadata={
                    "page_count": layout.page_count,
                    "extracted_chars": layout.extracted_char_count,
                    "vertical_fill_pct": layout.vertical_fill_pct,
                    "orphan_count": len(layout.orphan_lines),
                },
            )
            db.register_artifact(args.job_id, kind="resume_png", path=Path(layout.png_path))
            if docx_path is not None:
                db.register_artifact(args.job_id, kind="resume_docx", path=docx_path)

            if not layout.ok:
                db.transition_status(
                    args.job_id,
                    "tailored",
                    actor="verify-gate",
                    payload={"layout_errors": layout.errors},
                )
                return (
                    {
                        "ok": False,
                        "stage": "layout_verification",
                        "verification": report.model_dump(),
                        "layout": layout.model_dump(),
                        "semantic_diff": semantic_diff,
                    },
                    True,
                )

            transition = db.transition_status(
                args.job_id,
                "verified",
                actor="verify-gate",
                payload={
                    "pdf_sha256": layout.pdf_sha256,
                    "page_count": layout.page_count,
                    "vertical_fill_pct": layout.vertical_fill_pct,
                },
            )

        return (
            {
                "ok": True,
                "verification": report.model_dump(),
                "layout": layout.model_dump(),
                "semantic_diff": semantic_diff,
                "transition": transition,
            },
            False,
        )

    def _tool_get_filters(self, _args: Any) -> tuple[dict[str, Any], bool]:
        from jobswarm.profile import load_targeting

        root = self._get_repo_root()
        with self._open_db(root) as db:
            row = db.get_active_targeting_filter()
            if row is None:
                policy = load_targeting(root)
                return {"ok": True, "source": "targeting.yaml", "filter": policy.model_dump()}, False
        return {"ok": True, "source": "postgres", "filter": row}, False

    def _tool_update_filters(self, args: Any) -> tuple[dict[str, Any], bool]:
        from jobswarm.profile import load_effective_targeting

        root = self._get_repo_root()
        with self._open_db(root) as db:
            fallback = load_effective_targeting(db, root)
            existing = db.get_active_targeting_filter() or {}
            saved = db.upsert_targeting_filter(
                name=args.name,
                is_active=args.is_active,
                include_titles=list(
                    args.include_titles if args.include_titles is not None else fallback.target_titles.include_keywords
                ),
                exclude_titles=list(
                    args.exclude_titles if args.exclude_titles is not None else fallback.target_titles.exclude_keywords
                ),
                preferred_locations=list(
                    args.preferred_locations
                    if args.preferred_locations is not None
                    else fallback.locations.preferred_cities
                ),
                exclude_locations=list(
                    args.exclude_locations
                    if args.exclude_locations is not None
                    else fallback.locations.exclude_locations
                ),
                allow_remote=args.allow_remote if args.allow_remote is not None else fallback.locations.allow_remote,
                company_blocklist=list(
                    args.company_blocklist if args.company_blocklist is not None else fallback.companies.blocklist
                ),
                priority_companies=list(
                    args.priority_companies if args.priority_companies is not None else fallback.companies.priority
                ),
                must_have_keywords=list(
                    args.must_have_keywords
                    if args.must_have_keywords is not None
                    else (existing.get("must_have_keywords") or [])
                ),
                nice_to_have_keywords=list(
                    args.nice_to_have_keywords
                    if args.nice_to_have_keywords is not None
                    else (existing.get("nice_to_have_keywords") or [])
                ),
                min_triage_score=(
                    args.min_triage_score
                    if args.min_triage_score is not None
                    else fallback.thresholds.min_triage_score
                ),
                reapply_cooldown_days=(
                    args.reapply_cooldown_days
                    if args.reapply_cooldown_days is not None
                    else fallback.thresholds.reapply_cooldown_days
                ),
                max_applications_per_company=(
                    args.max_applications_per_company
                    if args.max_applications_per_company is not None
                    else fallback.thresholds.max_applications_per_company
                ),
                min_host_delay_seconds=(
                    args.min_host_delay_seconds
                    if args.min_host_delay_seconds is not None
                    else fallback.thresholds.min_host_delay_seconds
                ),
                submit_default_mode=(
                    args.submit_default_mode
                    if args.submit_default_mode is not None
                    else fallback.submit_policy.default_mode
                ),
                source=args.source,
                seed_role_text=args.seed_role_text if args.seed_role_text is not None else existing.get("seed_role_text"),
            )
            rescope_stats = None
            if args.rescope:
                new_policy = load_effective_targeting(db, root)
                rescope_stats = db.rescope_discovered_jobs(new_policy, include_triaged=args.include_triaged)
        return {"ok": True, "filter": saved, "rescope": rescope_stats}, False

    def _tool_distill_filters(self, args: Any) -> tuple[dict[str, Any], bool]:
        from jobswarm.distill import distill_filters_from_resume
        from jobswarm.profile import load_effective_targeting, load_experience_bank

        root = self._get_repo_root()
        bank = load_experience_bank(root)
        saved_filter = None
        with self._open_db(root) as db:
            fallback = load_effective_targeting(db, root)
            distilled = distill_filters_from_resume(
                bank,
                seed_job_text=args.seed_role_text,
                seed_title=args.seed_title,
                current_policy=fallback,
            )
            if args.save:
                payload = distilled.to_filter_payload(
                    name="default",
                    source="resume_auto",
                    seed_role_text=args.seed_role_text or args.seed_title,
                    current_policy=fallback,
                )
                saved_filter = db.upsert_targeting_filter(**payload)
        return {"ok": True, "distilled": distilled.model_dump(), "saved_filter": saved_filter}, False

    def _tool_get_candidate_context(self, _args: Any) -> tuple[dict[str, Any], bool]:
        from jobswarm.db import EXTERNAL_ATS_ANSWER_GUIDELINES

        root = self._get_repo_root()
        with self._open_db(root) as db:
            prompts = db.list_context_prompts()
            achievements = db.list_achievements()
            rendered_block = db.render_candidate_context_block()
        answered_count = sum(1 for p in prompts if str(p.get("answer") or "").strip())
        unanswered_keys = [p["prompt_key"] for p in prompts if not str(p.get("answer") or "").strip()]
        return (
            {
                "ok": True,
                "answered_count": answered_count,
                "total_prompts": len(prompts),
                "unanswered_keys": unanswered_keys,
                "external_answer_guidelines": EXTERNAL_ATS_ANSWER_GUIDELINES,
                "rendered_context_block": rendered_block,
                "prompts": prompts,
                "achievements": achievements,
            },
            False,
        )

    def _tool_answer_context_prompt(self, args: Any) -> tuple[dict[str, Any], bool]:
        root = self._get_repo_root()
        with self._open_db(root) as db:
            updated = db.set_context_prompt_answer(args.prompt_key, args.answer)
        return {"ok": True, "prompt": updated}, False

    def _tool_prepare_swarm_run(self, args: Any) -> tuple[dict[str, Any], bool]:
        from jobswarm.profile import (
            find_unset_answer_fields,
            get_missing_onboarding_answers,
            load_application_answers,
            load_effective_targeting,
        )

        root = self._get_repo_root()
        answers = load_application_answers(root)
        unset_answers = find_unset_answer_fields(answers)
        missing_onboarding_answers = get_missing_onboarding_answers(answers)

        with self._open_db(root) as db:
            policy = load_effective_targeting(db, root)
            summary = db.status_summary()
            prompts = db.list_context_prompts()
            open_questions = db.list_side_questions(status="open")
            boards = db.list_boards(enabled_only=True)

            discovered_jobs = db.list_jobs(status="discovered", company=args.company, limit=args.limit)
            triaged_jobs = db.list_jobs(status="triaged", company=args.company, limit=args.limit)
            verified_jobs = db.list_jobs(status="verified", company=args.company, limit=args.limit)

        answered_prompts = sum(1 for p in prompts if str(p.get("answer") or "").strip())
        total_prompts = len(prompts)

        triage_script = str((root / "workflows" / "discover_and_triage.py").resolve())
        tailor_script = str((root / "workflows" / "tailor_batch.py").resolve())
        apply_script = str((root / "workflows" / "apply_queue.py").resolve())

        discovered_ids = [int(j["job_id"]) for j in discovered_jobs]
        triaged_ids = [int(j["job_id"]) for j in triaged_jobs]
        verified_ids = [int(j["job_id"]) for j in verified_jobs]

        def _distinct_hosts(rows: list[dict[str, Any]]) -> list[str]:
            hosts: set[str] = set()
            for r in rows:
                target = r.get("apply_url") or r.get("url") or ""
                parsed = urlparse(str(target)).hostname
                if parsed:
                    hosts.add(parsed.lower())
            return sorted(hosts)

        triage_batches = math.ceil(len(discovered_ids) / args.batch_size) if discovered_ids else 0
        triage_args: dict[str, Any] = {
            "run_discover": len(discovered_ids) == 0,
            "job_ids": discovered_ids,
            "company": args.company,
            "limit": args.limit,
            "batch_size": args.batch_size,
            "max_jd_chars": 5500,
            "max_seconds": 600,
        }
        tailor_args: dict[str, Any] = {
            "job_ids": triaged_ids,
            "limit": args.limit,
            "max_jd_chars": 6000,
            "qa_model": "flash",
            "max_seconds": 900,
        }
        apply_args: dict[str, Any] = {
            "job_ids": verified_ids,
            "limit": args.limit,
            "submit": args.submit,
            "headed": args.headed,
            "max_seconds": 900,
        }

        blockers: list[str] = []
        warnings: list[str] = []

        if total_prompts == 0:
            warnings.append("candidate_context_prompts is empty in PostgreSQL; run `python3 -m jobswarm init` to seed.")
        elif answered_prompts < total_prompts:
            warnings.append(
                f"Candidate discovery onboarding incomplete ({answered_prompts}/{total_prompts} prompts answered)."
            )

        eligible_id_set = set(discovered_ids + triaged_ids + verified_ids)
        blocking_eligible = [q for q in open_questions if int(q["job_id"]) in eligible_id_set]
        if blocking_eligible:
            blockers.append(
                f"{len(blocking_eligible)} open side_question(s) block eligible jobs in this batch."
            )
        elif open_questions:
            warnings.append(
                f"{len(open_questions)} open side_question(s) exist on other paused jobs."
            )

        if args.stage in ("apply", "full"):
            if missing_onboarding_answers:
                missing_fields = [m["field"] for m in missing_onboarding_answers]
                warnings.append(
                    f"Core ATS onboarding fields are unset ({', '.join(missing_fields)}); "
                    "confirm work authorization, sponsorship, passport country, non-compete, and arbitration defaults "
                    "via jobswarm_set_application_answers before live apply."
                )
            elif unset_answers:
                warnings.append(
                    f"application_answers.yaml has null fields ({', '.join(unset_answers)}); "
                    "forms requiring them will pause cleanly via ask-question."
                )

        if args.stage == "triage":
            if not boards and not discovered_ids:
                blockers.append("No enabled job boards configured and no discovered jobs queued.")
            eligible = discovered_jobs
            eligible_ids = discovered_ids
            primary_script = triage_script
            primary_args = triage_args
            pipeline_stages = [{"stage": "triage", "ScriptPath": triage_script, "Cwd": str(root), "Args": triage_args}]
            recommended = {
                "worker_model": "flash",
                "batch_size": args.batch_size,
                "parallel_batches": triage_batches,
                "max_agents": max(2, triage_batches + 2),
                "max_seconds": 600,
            }
        elif args.stage == "tailor":
            eligible = triaged_jobs
            eligible_ids = triaged_ids
            primary_script = tailor_script
            primary_args = tailor_args
            pipeline_stages = [{"stage": "tailor", "ScriptPath": tailor_script, "Cwd": str(root), "Args": tailor_args}]
            recommended = {
                "worker_model": "flash",
                "qa_model": "flash",
                "parallel_jobs": len(triaged_ids),
                "max_agents": max(4, (len(triaged_ids) * 3) + 4),
                "max_seconds": 900,
            }
        elif args.stage == "apply":
            eligible = verified_jobs
            eligible_ids = verified_ids
            hosts = _distinct_hosts(verified_jobs)
            primary_script = apply_script
            primary_args = apply_args
            pipeline_stages = [{"stage": "apply", "ScriptPath": apply_script, "Cwd": str(root), "Args": apply_args}]
            recommended = {
                "tier1_replay": "deterministic_0_tokens",
                "tier2_fallback_model": "inherit",
                "host_lanes": len(hosts),
                "distinct_hosts": hosts,
                "max_agents": max(2, len(verified_ids) + 4),
                "max_seconds": 900,
                "min_host_delay_seconds": policy.thresholds.min_host_delay_seconds,
            }
        else:  # "full"
            if not boards and not discovered_ids and not triaged_ids and not verified_ids:
                blockers.append("No enabled job boards configured and no jobs queued in any stage.")
            eligible = discovered_jobs
            eligible_ids = discovered_ids
            full_triage_args = {**triage_args, "run_discover": True}
            full_tailor_args = {**tailor_args, "job_ids": []}
            full_apply_args = {**apply_args, "job_ids": []}
            primary_script = triage_script
            primary_args = full_triage_args
            pipeline_stages = [
                {"stage": "discover_and_triage", "ScriptPath": triage_script, "Cwd": str(root), "Args": full_triage_args},
                {"stage": "tailor", "ScriptPath": tailor_script, "Cwd": str(root), "Args": full_tailor_args},
                {"stage": "apply", "ScriptPath": apply_script, "Cwd": str(root), "Args": full_apply_args},
            ]
            recommended = {
                "triage_model": "flash",
                "tailor_model": "flash",
                "apply_tier2_model": "inherit",
                "batch_size": args.batch_size,
                "enabled_boards": len(boards),
                "min_host_delay_seconds": policy.thresholds.min_host_delay_seconds,
                "stage_counts": {
                    "discovered": len(discovered_ids),
                    "triaged": len(triaged_ids),
                    "verified": len(verified_ids),
                },
            }

        ready = len(blockers) == 0 and (len(eligible_ids) > 0 or args.stage in ("triage", "full"))
        return (
            {
                "ok": True,
                "stage": args.stage,
                "ready": ready,
                "eligible_count": len(eligible_ids),
                "eligible_job_ids": eligible_ids,
                "eligible_jobs": [
                    {
                        "job_id": j["job_id"],
                        "company": j["company"],
                        "title": j["title"],
                        "status": j["status"],
                        "triage_score": j["triage_score"],
                    }
                    for j in eligible
                ],
                "script_path": primary_script,
                "args": primary_args,
                "run_workflow_payload": {
                    "ScriptPath": primary_script,
                    "Cwd": str(root),
                    "Args": primary_args,
                },
                "pipeline_stages": pipeline_stages,
                "recommended_settings": recommended,
                "onboarding": {
                    "answered_prompts": answered_prompts,
                    "total_prompts": total_prompts,
                    "unset_application_answers": unset_answers,
                    "missing_onboarding_answers": missing_onboarding_answers,
                    "application_answers_complete": len(missing_onboarding_answers) == 0,
                },
                "open_blockers_count": len(open_questions),
                "open_blockers": open_questions[:10],
                "blockers": blockers,
                "warnings": warnings,
                "status_summary": summary,
            },
            False,
        )

    def _tool_onboarding_next(self, args: Any) -> tuple[dict[str, Any], bool]:
        from jobswarm.profile import get_missing_onboarding_answers, load_application_answers

        root = self._get_repo_root()
        answers = load_application_answers(root)
        missing_app_answers = get_missing_onboarding_answers(
            answers,
            include_optional=bool(args.include_optional_legal),
        )
        with self._open_db(root) as db:
            prompts = db.list_context_prompts()
            if not prompts:
                ctx_yaml = root / "profile" / "candidate_context.yaml"
                if ctx_yaml.is_file():
                    db.seed_candidate_context_from_yaml(ctx_yaml)
                    prompts = db.list_context_prompts()
        answered = [p for p in prompts if str(p.get("answer") or "").strip()]
        unanswered = [p for p in prompts if not str(p.get("answer") or "").strip()]
        if args.category:
            cat_l = args.category.strip().lower()
            unanswered = [p for p in unanswered if str(p.get("category") or "").strip().lower() == cat_l]
        batch = unanswered[: args.batch_size]
        app_answers_complete = len(missing_app_answers) == 0
        done = len(unanswered) == 0 and app_answers_complete
        if done:
            instruction = (
                "All ATS eligibility/legal defaults (work authorization, sponsorship, passport country, "
                "non-compete, arbitration) and personal discovery prompts are answered."
            )
        elif not app_answers_complete and not batch:
            instruction = (
                "Ask the user for the unset ATS eligibility/legal fields in missing_application_answers "
                "(work authorization, sponsorship, passport country, non-compete, arbitration agreement) "
                "and persist them via jobswarm_set_application_answers."
            )
        elif not app_answers_complete:
            instruction = (
                "Confirm the unset ATS eligibility/legal fields in missing_application_answers via "
                "jobswarm_set_application_answers AND ask the discovery question(s) in next_batch "
                "(persisting each reply with jobswarm_answer_context_prompt)."
            )
        else:
            instruction = (
                "Ask the user the question(s) in next_batch using evidence_hints as memory joggers, "
                "then persist each reply with jobswarm_answer_context_prompt."
            )
        return (
            {
                "ok": True,
                "done": done,
                "answered_count": len(answered),
                "total_prompts": len(prompts),
                "remaining_count": len(unanswered),
                "application_answers_complete": app_answers_complete,
                "missing_application_answers": missing_app_answers,
                "next_prompt": batch[0] if batch else None,
                "next_batch": batch,
                "instruction": instruction,
            },
            False,
        )

    def _tool_set_application_answers(self, args: Any) -> tuple[dict[str, Any], bool]:
        from jobswarm.profile import (
            find_unset_answer_fields,
            get_missing_onboarding_answers,
            update_application_answers,
        )

        root = self._get_repo_root()
        saved = update_application_answers(args.updates, repo_root=root)
        missing_app_answers = get_missing_onboarding_answers(saved)
        return (
            {
                "ok": True,
                "application_answers": saved.model_dump(),
                "unset_application_answers": find_unset_answer_fields(saved),
                "missing_application_answers": missing_app_answers,
                "application_answers_complete": len(missing_app_answers) == 0,
            },
            False,
        )

    def _tool_add_achievement(self, args: Any) -> tuple[dict[str, Any], bool]:
        root = self._get_repo_root()
        with self._open_db(root) as db:
            saved = db.upsert_achievement(
                slug=args.slug,
                title=args.title,
                project_or_company=args.project_or_company,
                timeframe=args.timeframe,
                category=args.category,
                summary=args.summary,
                technical_details=args.technical_details,
                impact=args.impact,
                truth_caveats=args.truth_caveats,
                tags=args.tags,
                source_ref=args.source_ref,
            )
        return {"ok": True, "achievement": saved}, False

    def _tool_otp_ping(self, _args: Any) -> tuple[dict[str, Any], bool]:
        from jobswarm.otp import ping_otp_bridge

        root = self._get_repo_root()
        res = ping_otp_bridge(repo_root=root)
        return {"ok": True, **res.model_dump()}, False

    def _tool_wait_for_otp(self, args: Any) -> tuple[dict[str, Any], bool]:
        import time

        from jobswarm.otp import wait_for_otp

        root = self._get_repo_root()
        since_epoch = args.since_epoch if args.since_epoch is not None else int(time.time()) - 30
        if args.no_db:
            res = wait_for_otp(
                since_epoch=since_epoch,
                hints=args.hints,
                db=None,
                provider=args.provider,
                company=args.company,
                timeout_s=args.timeout_s,
                poll_interval_s=args.poll_interval_s,
                repo_root=root,
            )
        else:
            with self._open_db(root) as db:
                res = wait_for_otp(
                    since_epoch=since_epoch,
                    hints=args.hints,
                    db=db,
                    provider=args.provider,
                    company=args.company,
                    timeout_s=args.timeout_s,
                    poll_interval_s=args.poll_interval_s,
                    repo_root=root,
                )
        return {"ok": True, **res.model_dump()}, False

    def _tool_dispatch(self) -> dict[str, Callable[[Any], tuple[dict[str, Any], bool]]]:
        return {
            "jobswarm_status": self._tool_status,
            "jobswarm_list_boards": self._tool_list_boards,
            "jobswarm_add_board": self._tool_add_board,
            "jobswarm_discover": self._tool_discover,
            "jobswarm_rescope": self._tool_rescope,
            "jobswarm_check_dedupe": self._tool_check_dedupe,
            "jobswarm_list_jobs": self._tool_list_jobs,
            "jobswarm_get_job": self._tool_get_job,
            "jobswarm_save_triage_batch": self._tool_save_triage_batch,
            "jobswarm_verify_resume": self._tool_verify_resume,
            "jobswarm_get_filters": self._tool_get_filters,
            "jobswarm_update_filters": self._tool_update_filters,
            "jobswarm_distill_filters": self._tool_distill_filters,
            "jobswarm_get_candidate_context": self._tool_get_candidate_context,
            "jobswarm_answer_context_prompt": self._tool_answer_context_prompt,
            "jobswarm_onboarding_next": self._tool_onboarding_next,
            "jobswarm_set_application_answers": self._tool_set_application_answers,
            "jobswarm_add_achievement": self._tool_add_achievement,
            "jobswarm_prepare_swarm_run": self._tool_prepare_swarm_run,
            "jobswarm_otp_ping": self._tool_otp_ping,
            "jobswarm_wait_for_otp": self._tool_wait_for_otp,
        }

    # ------------------------------------------------------------------
    # Resources & Prompts
    # ------------------------------------------------------------------

    def _read_resource(self, uri: str) -> dict[str, Any]:
        root = self._get_repo_root()
        if uri == "jobswarm://profile/experience-bank":
            from jobswarm.profile import load_experience_bank, profile_dir

            load_experience_bank(root)  # Validate contract strictly before returning YAML
            yaml_text = (profile_dir(root) / "experience_bank.yaml").read_text(encoding="utf-8")
            return {"contents": [{"uri": uri, "mimeType": "text/yaml", "text": yaml_text}]}

        if uri == "jobswarm://profile/candidate-context":
            payload, _ = self._tool_get_candidate_context(None)
            return {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps(payload, indent=2, default=str)}]}

        if uri == "jobswarm://filters/active":
            payload, _ = self._tool_get_filters(None)
            return {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps(payload, indent=2, default=str)}]}

        if uri == "jobswarm://status":
            payload, _ = self._tool_status(None)
            return {"contents": [{"uri": uri, "mimeType": "application/json", "text": json.dumps(payload, indent=2, default=str)}]}

        raise JsonRpcError(RESOURCE_NOT_FOUND, f"Unknown resource URI: {uri!r}")

    def _get_prompt(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if name == "swarm_discover_and_tailor":
            company = str(arguments.get("company") or "").strip()
            raw_limit = arguments.get("limit")
            try:
                limit = int(raw_limit) if raw_limit not in (None, "") else 24
            except (TypeError, ValueError) as exc:
                raise JsonRpcError(INVALID_PARAMS, f"Invalid `limit` argument: {raw_limit!r}") from exc
            company_clause = f" for company={company!r}" if company else " across all enabled boards"
            text = (
                f"Run JobSwarm discovery, parallel triage, and grounded 1-page resume tailoring{company_clause} "
                f"(limit={limit}):\n"
                "1. Call `jobswarm_status` and `jobswarm_get_filters` to inspect active scope & budget.\n"
                f"2. Call `jobswarm_discover`{f' with company={company!r}' if company else ''}.\n"
                f"3. Call `jobswarm_prepare_swarm_run` with stage='triage', limit={limit}"
                f"{f', company={company!r}' if company else ''}, then execute its `run_workflow_payload` via `run_workflow`.\n"
                f"4. Call `jobswarm_prepare_swarm_run` with stage='tailor', limit={limit}"
                f"{f', company={company!r}' if company else ''}, then execute its `run_workflow_payload` via `run_workflow`.\n"
                "5. Summarize verified PDFs and any open blockers via `jobswarm_status`."
            )
            return {
                "description": "Discover ATS jobs, triage in parallel batches, and tailor verified 1-page resumes.",
                "messages": [{"role": "user", "content": {"type": "text", "text": text}}],
            }

        if name == "onboard_profile":
            board_url = str(arguments.get("board_url") or "").strip()
            seed_role = str(arguments.get("seed_role_text") or "").strip()
            lines = [
                "Run an interactive candidate onboarding interview and calibrate JobSwarm:",
                "1. Call `jobswarm_onboarding_next` (batch_size=1 or 3) to inspect both `missing_application_answers` (work authorization, visa sponsorship, relocation, passport country, non-compete, arbitration agreement) and the next unanswered Personal Discovery prompt(s).",
                "2. If `missing_application_answers` is non-empty, ask the user explicitly for their work-authorization/sponsorship status, passport country, non-compete disclosure, and candidate arbitration agreement preference (never guess!), then persist them via `jobswarm_set_application_answers`.",
                "3. Present each unanswered discovery question concisely to the user (offering the factual evidence hints as memory joggers), wait for their reply, and persist each answer with `jobswarm_answer_context_prompt`. If they mention new projects/stories, record them with `jobswarm_add_achievement`. Repeat until `done: true` or the user pauses.",
                (
                    f"4. Call `jobswarm_distill_filters` with seed_role_text={seed_role!r} and save=true."
                    if seed_role
                    else "4. Call `jobswarm_distill_filters` with save=true to distill Senior-only targeting filters from experience_bank.yaml."
                ),
            ]
            if board_url:
                lines.append(f"5. Call `jobswarm_add_board` with board_url={board_url!r}, then `jobswarm_discover`.")
            else:
                lines.append("5. Call `jobswarm_rescope` to re-evaluate discovered jobs against the updated filters.")
            return {
                "description": "Onboard work-auth/sponsorship/legal defaults, personal discovery prompts, targeting filters, and ATS boards.",
                "messages": [{"role": "user", "content": {"type": "text", "text": "\n".join(lines)}}],
            }

        raise JsonRpcError(INVALID_PARAMS, f"Unknown prompt: {name!r}")

    # ------------------------------------------------------------------
    # JSON-RPC 2.0 Request Dispatcher
    # ------------------------------------------------------------------

    def handle_message(self, message: Any) -> dict[str, Any] | None:
        """Process a parsed JSON-RPC 2.0 message; return response dict or None for notifications."""
        if not isinstance(message, dict):
            return self._error_response(None, INVALID_REQUEST, "Request must be a JSON object")

        req_id = message.get("id")
        is_notification = "id" not in message

        if message.get("jsonrpc") != "2.0":
            if is_notification:
                return None
            return self._error_response(req_id, INVALID_REQUEST, "Missing or invalid jsonrpc='2.0'")

        method = message.get("method")
        if not isinstance(method, str) or not method:
            if is_notification:
                return None
            return self._error_response(req_id, INVALID_REQUEST, "Missing or invalid method")

        params = message.get("params")
        if params is None:
            params = {}
        elif not isinstance(params, dict):
            if is_notification:
                return None
            return self._error_response(req_id, INVALID_PARAMS, "params must be an object")

        # Notifications produce zero stdout output
        if is_notification:
            if method == "notifications/initialized":
                self._initialized = True
            return None

        try:
            result = self._dispatch_method(method, params)
            return {"jsonrpc": "2.0", "id": req_id, "result": result}
        except JsonRpcError as exc:
            return self._error_response(req_id, exc.code, exc.message, exc.data)
        except Exception as exc:
            _log(f"Unhandled error in method={method!r}: {traceback.format_exc()}")
            return self._error_response(req_id, INTERNAL_ERROR, f"{type(exc).__name__}: {exc}")

    def _dispatch_method(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
        if method == "initialize":
            requested = params.get("protocolVersion")
            if isinstance(requested, str) and requested in SUPPORTED_PROTOCOL_VERSIONS:
                negotiated = requested
            else:
                negotiated = DEFAULT_PROTOCOL_VERSION
            return {
                "protocolVersion": negotiated,
                "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
                "capabilities": {
                    "tools": {},
                    "resources": {},
                    "prompts": {},
                },
            }

        if method == "ping":
            return {}

        if method == "tools/list":
            return {"tools": TOOLS_CATALOG}

        if method == "tools/call":
            name = params.get("name")
            if not isinstance(name, str) or not name:
                raise JsonRpcError(INVALID_PARAMS, "tools/call requires non-empty string `name`")
            raw_args = params.get("arguments")
            if raw_args is None:
                raw_args = {}
            if not isinstance(raw_args, dict):
                raise JsonRpcError(INVALID_PARAMS, "tools/call `arguments` must be an object")

            validators = self._get_validators()
            handlers = self._tool_dispatch()
            if name not in handlers:
                raise JsonRpcError(INVALID_PARAMS, f"Unknown tool: {name!r}")

            validator_cls = validators[name]
            handler = handlers[name]
            try:
                validated_args = validator_cls.model_validate(raw_args)
                with contextlib.redirect_stdout(sys.stderr):
                    payload, is_err = handler(validated_args)
            except Exception as exc:
                err_payload = {
                    "ok": False,
                    "tool": name,
                    "error": f"{type(exc).__name__}: {exc}",
                }
                return {
                    "content": [{"type": "text", "text": json.dumps(err_payload, indent=2, default=str)}],
                    "isError": True,
                }

            return {
                "content": [{"type": "text", "text": json.dumps(payload, indent=2, default=str)}],
                "isError": is_err,
            }

        if method == "resources/list":
            return {"resources": RESOURCES_CATALOG}

        if method == "resources/read":
            uri = params.get("uri")
            if not isinstance(uri, str) or not uri:
                raise JsonRpcError(INVALID_PARAMS, "resources/read requires non-empty string `uri`")
            with contextlib.redirect_stdout(sys.stderr):
                return self._read_resource(uri)

        if method == "prompts/list":
            return {"prompts": PROMPTS_CATALOG}

        if method == "prompts/get":
            name = params.get("name")
            if not isinstance(name, str) or not name:
                raise JsonRpcError(INVALID_PARAMS, "prompts/get requires non-empty string `name`")
            prompt_args = params.get("arguments")
            if prompt_args is None:
                prompt_args = {}
            if not isinstance(prompt_args, dict):
                raise JsonRpcError(INVALID_PARAMS, "prompts/get `arguments` must be an object")
            return self._get_prompt(name, prompt_args)

        raise JsonRpcError(METHOD_NOT_FOUND, f"Method not found: {method!r}")

    @staticmethod
    def _error_response(req_id: Any, code: int, message: str, data: Any = None) -> dict[str, Any]:
        err: dict[str, Any] = {"code": code, "message": message}
        if data is not None:
            err["data"] = data
        return {"jsonrpc": "2.0", "id": req_id, "error": err}


def serve_stdio(
    *,
    stdin: Any = None,
    stdout: Any = None,
    repo_root: Path | None = None,
    dsn: str | None = None,
) -> None:
    """Run the newline-delimited JSON-RPC 2.0 MCP loop on stdio."""
    in_stream = stdin if stdin is not None else sys.stdin
    out_stream = stdout if stdout is not None else sys.stdout
    server = JobSwarmMCPServer(repo_root=repo_root, dsn=dsn)

    for raw_line in in_stream:
        line = raw_line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            resp = server._error_response(None, PARSE_ERROR, f"Parse error: {exc}")
        else:
            resp = server.handle_message(msg)

        if resp is not None:
            out_stream.write(json.dumps(resp, default=str) + "\n")
            out_stream.flush()


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", line_buffering=True)
    serve_stdio()


if __name__ == "__main__":
    main()
