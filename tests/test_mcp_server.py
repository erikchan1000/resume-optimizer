"""Unit & PostgreSQL integration tests for the JobSwarm stdio MCP server."""

from __future__ import annotations

import io
import json
from pathlib import Path
from typing import Any, Iterator

import pytest

from jobswarm.db import DEFAULT_TEST_DATABASE_URL, JobSwarmDB
from jobswarm.mcp_server import (
    DEFAULT_PROTOCOL_VERSION,
    INVALID_PARAMS,
    PARSE_ERROR,
    RESOURCE_NOT_FOUND,
    JobSwarmMCPServer,
    serve_stdio,
)

REPO_ROOT = Path(__file__).resolve().parents[1]

EXPECTED_TOOLS = {
    "jobswarm_status",
    "jobswarm_list_boards",
    "jobswarm_add_board",
    "jobswarm_discover",
    "jobswarm_rescope",
    "jobswarm_check_dedupe",
    "jobswarm_list_jobs",
    "jobswarm_get_job",
    "jobswarm_save_triage_batch",
    "jobswarm_verify_resume",
    "jobswarm_get_filters",
    "jobswarm_update_filters",
    "jobswarm_distill_filters",
    "jobswarm_get_candidate_context",
    "jobswarm_answer_context_prompt",
    "jobswarm_onboarding_next",
    "jobswarm_set_application_answers",
    "jobswarm_add_achievement",
    "jobswarm_prepare_swarm_run",
    "jobswarm_otp_ping",
    "jobswarm_wait_for_otp",
}


@pytest.fixture()
def pg_db() -> Iterator[JobSwarmDB]:
    with JobSwarmDB(dsn=DEFAULT_TEST_DATABASE_URL, repo_root=REPO_ROOT) as db:
        with db.conn.transaction():
            db.conn.execute(
                "TRUNCATE TABLE host_hits, lessons, "
                "side_questions, artifacts, application_events, applications, "
                "dedupe_aliases, jobs, companies, job_boards, targeting_filters, "
                "candidate_context_prompts, candidate_achievements "
                "RESTART IDENTITY CASCADE"
            )
        yield db


def _call_tool(server: JobSwarmMCPServer, name: str, arguments: dict[str, Any] | None = None) -> tuple[dict[str, Any], bool]:
    resp = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 100,
            "method": "tools/call",
            "params": {"name": name, "arguments": arguments or {}},
        }
    )
    assert resp is not None
    assert "result" in resp, f"Unexpected JSON-RPC error: {resp}"
    result = resp["result"]
    payload = json.loads(result["content"][0]["text"])
    return payload, bool(result["isError"])


def test_initialize_ping_and_notifications() -> None:
    server = JobSwarmMCPServer(repo_root=REPO_ROOT, dsn=DEFAULT_TEST_DATABASE_URL)

    init_resp = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-03-26",
                "capabilities": {},
                "clientInfo": {"name": "pytest", "version": "1.0"},
            },
        }
    )
    assert init_resp == {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {
            "protocolVersion": "2025-03-26",
            "serverInfo": {"name": "jobswarm", "version": "0.1.0"},
            "capabilities": {"tools": {}, "resources": {}, "prompts": {}},
        },
    }

    init_legacy = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "initialize",
            "params": {"protocolVersion": "2024-11-05"},
        }
    )
    assert init_legacy is not None
    assert init_legacy["result"]["protocolVersion"] == "2024-11-05"

    init_unknown = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "initialize",
            "params": {"protocolVersion": "1999-01-01"},
        }
    )
    assert init_unknown is not None
    assert init_unknown["result"]["protocolVersion"] == DEFAULT_PROTOCOL_VERSION

    notif_resp = server.handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert notif_resp is None
    assert server._initialized is True

    ping_resp = server.handle_message({"jsonrpc": "2.0", "id": 4, "method": "ping"})
    assert ping_resp == {"jsonrpc": "2.0", "id": 4, "result": {}}


def test_tools_list_has_all_16_valid_schemas() -> None:
    server = JobSwarmMCPServer(repo_root=REPO_ROOT, dsn=DEFAULT_TEST_DATABASE_URL)
    resp = server.handle_message({"jsonrpc": "2.0", "id": 10, "method": "tools/list"})
    assert resp is not None
    tools = resp["result"]["tools"]
    names = [t["name"] for t in tools]
    assert len(names) == len(EXPECTED_TOOLS)
    assert set(names) == EXPECTED_TOOLS

    for tool in tools:
        assert isinstance(tool["description"], str) and tool["description"].strip()
        schema = tool["inputSchema"]
        assert schema["type"] == "object"
        assert isinstance(schema["properties"], dict)
        assert isinstance(schema["required"], list)
        assert schema["additionalProperties"] is False
        for req_key in schema["required"]:
            assert req_key in schema["properties"]


def test_resources_list_and_read(pg_db: JobSwarmDB) -> None:
    pg_db.seed_candidate_context_from_yaml(REPO_ROOT / "profile" / "candidate_context.yaml")
    server = JobSwarmMCPServer(repo_root=REPO_ROOT, dsn=DEFAULT_TEST_DATABASE_URL)

    list_resp = server.handle_message({"jsonrpc": "2.0", "id": 20, "method": "resources/list"})
    assert list_resp is not None
    uris = {r["uri"] for r in list_resp["result"]["resources"]}
    assert uris == {
        "jobswarm://profile/experience-bank",
        "jobswarm://profile/candidate-context",
        "jobswarm://filters/active",
        "jobswarm://status",
    }

    exp_resp = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 21,
            "method": "resources/read",
            "params": {"uri": "jobswarm://profile/experience-bank"},
        }
    )
    assert exp_resp is not None
    exp_content = exp_resp["result"]["contents"][0]
    assert exp_content["mimeType"] == "text/yaml"
    assert "contact:" in exp_content["text"]

    for uri in (
        "jobswarm://profile/candidate-context",
        "jobswarm://filters/active",
        "jobswarm://status",
    ):
        r_resp = server.handle_message(
            {"jsonrpc": "2.0", "id": 22, "method": "resources/read", "params": {"uri": uri}}
        )
        assert r_resp is not None
        content = r_resp["result"]["contents"][0]
        assert content["mimeType"] == "application/json"
        parsed = json.loads(content["text"])
        assert parsed["ok"] is True

    missing_resp = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 23,
            "method": "resources/read",
            "params": {"uri": "jobswarm://unknown"},
        }
    )
    assert missing_resp is not None
    assert missing_resp["error"]["code"] == RESOURCE_NOT_FOUND


def test_prompts_list_and_get() -> None:
    server = JobSwarmMCPServer(repo_root=REPO_ROOT, dsn=DEFAULT_TEST_DATABASE_URL)

    list_resp = server.handle_message({"jsonrpc": "2.0", "id": 30, "method": "prompts/list"})
    assert list_resp is not None
    prompt_names = {p["name"] for p in list_resp["result"]["prompts"]}
    assert {"swarm_discover_and_tailor", "onboard_profile"} <= prompt_names

    get_resp = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 31,
            "method": "prompts/get",
            "params": {
                "name": "swarm_discover_and_tailor",
                "arguments": {"company": "Temporal", "limit": "12"},
            },
        }
    )
    assert get_resp is not None
    msg_text = get_resp["result"]["messages"][0]["content"]["text"]
    assert "Temporal" in msg_text
    assert "jobswarm_prepare_swarm_run" in msg_text

    bad_resp = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 32,
            "method": "prompts/get",
            "params": {"name": "nonexistent"},
        }
    )
    assert bad_resp is not None
    assert bad_resp["error"]["code"] == INVALID_PARAMS


def test_tools_call_status_dedupe_context_and_prepare_swarm_run(pg_db: JobSwarmDB) -> None:
    pg_db.seed_candidate_context_from_yaml(REPO_ROOT / "profile" / "candidate_context.yaml")
    pg_db.upsert_board(
        company="Temporal",
        provider="ashby",
        slug="temporal",
        board_url="https://jobs.ashbyhq.com/temporal",
    )

    disc_jid, _, _ = pg_db.upsert_job_and_application(
        company="Temporal",
        provider="ashby",
        external_id="temp-1",
        title="Senior Software Engineer",
        location="San Francisco, CA",
        url="https://jobs.ashbyhq.com/temporal/temp-1",
        jd_text="Build durable workflow orchestration in Go and TypeScript.",
        raw_metadata={},
        scope_allowed=True,
        scope_reasons=[],
        priority_boost=True,
        default_submit_mode="stage",
    )
    triaged_jid, _, _ = pg_db.upsert_job_and_application(
        company="Stripe",
        provider="greenhouse",
        external_id="stripe-1",
        title="Senior Backend Engineer",
        location="Remote",
        url="https://boards.greenhouse.io/stripe/jobs/stripe-1",
        jd_text="Build distributed payment systems.",
        raw_metadata={},
        scope_allowed=True,
        scope_reasons=[],
        priority_boost=True,
        default_submit_mode="stage",
    )
    pg_db.save_triage(
        triaged_jid,
        score=8.8,
        rationale="Strong distributed backend match.",
        matched_keywords=["Go", "PostgreSQL"],
        missing_keywords=[],
        min_score=7.0,
    )

    server = JobSwarmMCPServer(repo_root=REPO_ROOT, dsn=DEFAULT_TEST_DATABASE_URL)

    # 1. jobswarm_status
    status_payload, is_err = _call_tool(server, "jobswarm_status")
    assert is_err is False
    assert status_payload["ok"] is True
    assert status_payload["backend"] == "postgresql"
    assert status_payload["total_jobs"] == 2
    assert status_payload["counts_by_status"] == {"discovered": 1, "triaged": 1}
    assert status_payload["enabled_boards"] == 1
    assert status_payload["onboarding"]["total_prompts"] == 12
    assert status_payload["onboarding"]["answered_prompts"] == 12
    assert status_payload["onboarding"]["achievements_count"] == 8

    # 2. jobswarm_check_dedupe (hit + miss)
    dedupe_hit, is_err = _call_tool(
        server,
        "jobswarm_check_dedupe",
        {"url": "https://jobs.ashbyhq.com/temporal/temp-1?utm_source=linkedin"},
    )
    assert is_err is False
    assert dedupe_hit["duplicate"] is True
    assert dedupe_hit["matched_by"] == "canonical_url"
    assert dedupe_hit["job_id"] == disc_jid

    dedupe_miss, is_err = _call_tool(
        server,
        "jobswarm_check_dedupe",
        {"company": "Acme", "title": "Nonexistent Role"},
    )
    assert is_err is False
    assert dedupe_miss["duplicate"] is False

    # 3. jobswarm_get_candidate_context + jobswarm_answer_context_prompt
    ctx_payload, is_err = _call_tool(server, "jobswarm_get_candidate_context")
    assert is_err is False
    assert ctx_payload["total_prompts"] == 12
    assert ctx_payload["answered_count"] == 12
    assert "External ATS Answer Rules" in ctx_payload["external_answer_guidelines"]
    assert "External ATS Answer Rules" in ctx_payload["rendered_context_block"]
    assert len(ctx_payload["achievements"]) == 8

    # Clear one prompt to verify unanswered tracking + answering via MCP
    pg_db.set_context_prompt_answer("standout_edge", "")
    ctx_missing, _ = _call_tool(server, "jobswarm_get_candidate_context")
    assert ctx_missing["answered_count"] == 11
    assert ctx_missing["unanswered_keys"] == ["standout_edge"]

    ans_payload, is_err = _call_tool(
        server,
        "jobswarm_answer_context_prompt",
        {
            "prompt_key": "standout_edge",
            "answer": "High-velocity AI harness engineering paired with real PG18 RLS and KMS rigor.",
        },
    )
    assert is_err is False
    assert "PG18 RLS" in ans_payload["prompt"]["answer"]

    ctx_after, _ = _call_tool(server, "jobswarm_get_candidate_context")
    assert ctx_after["answered_count"] == 12

    # 4. jobswarm_prepare_swarm_run (triage, tailor, full)
    prep_triage, is_err = _call_tool(
        server,
        "jobswarm_prepare_swarm_run",
        {"stage": "triage", "limit": 20, "batch_size": 4},
    )
    assert is_err is False
    assert prep_triage["ready"] is True
    assert prep_triage["eligible_job_ids"] == [disc_jid]
    assert prep_triage["script_path"].endswith("workflows/discover_and_triage.py")
    assert prep_triage["args"]["run_discover"] is False
    assert prep_triage["args"]["job_ids"] == [disc_jid]
    assert prep_triage["args"]["batch_size"] == 4
    assert prep_triage["run_workflow_payload"]["ScriptPath"] == prep_triage["script_path"]

    prep_tailor, is_err = _call_tool(
        server,
        "jobswarm_prepare_swarm_run",
        {"stage": "tailor", "limit": 10},
    )
    assert is_err is False
    assert prep_tailor["ready"] is True
    assert prep_tailor["eligible_job_ids"] == [triaged_jid]
    assert prep_tailor["script_path"].endswith("workflows/tailor_batch.py")
    assert prep_tailor["args"]["job_ids"] == [triaged_jid]

    prep_full, is_err = _call_tool(
        server,
        "jobswarm_prepare_swarm_run",
        {"stage": "full", "limit": 40, "batch_size": 8},
    )
    assert is_err is False
    assert prep_full["ready"] is True
    assert len(prep_full["pipeline_stages"]) == 3
    assert prep_full["recommended_settings"]["stage_counts"] == {
        "discovered": 1,
        "triaged": 1,
        "verified": 0,
    }


def test_stdio_loop_handles_roundtrip_and_errors(pg_db: JobSwarmDB) -> None:
    lines = [
        json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}}),
        json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
        "{not-valid-json",
        json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "unknown_tool"}}),
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "jobswarm_get_job", "arguments": {"job_id": 999999}},
            }
        ),
        json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {"name": "jobswarm_status", "arguments": {"unexpected_key": True}},
            }
        ),
    ]
    stdin_buf = io.StringIO("\n".join(lines) + "\n")
    stdout_buf = io.StringIO()

    serve_stdio(
        stdin=stdin_buf,
        stdout=stdout_buf,
        repo_root=REPO_ROOT,
        dsn=DEFAULT_TEST_DATABASE_URL,
    )

    responses = [json.loads(line) for line in stdout_buf.getvalue().splitlines() if line.strip()]
    # notification produces no response, so 5 responses total
    assert len(responses) == 5
    assert responses[0]["id"] == 1
    assert responses[0]["result"]["serverInfo"]["name"] == "jobswarm"
    assert responses[1]["error"]["code"] == PARSE_ERROR
    assert responses[2]["id"] == 2
    assert responses[2]["error"]["code"] == INVALID_PARAMS
    assert responses[3]["id"] == 3
    assert responses[3]["result"]["isError"] is True
    assert "KeyError" in responses[3]["result"]["content"][0]["text"]
    assert responses[4]["id"] == 4
    assert responses[4]["result"]["isError"] is True
    assert "ValidationError" in responses[4]["result"]["content"][0]["text"]


def test_mcp_otp_ping_and_wait_for_otp(
    pg_db: JobSwarmDB, monkeypatch: pytest.MonkeyPatch
) -> None:
    from jobswarm import otp as otp_mod

    server = JobSwarmMCPServer(repo_root=REPO_ROOT, dsn=DEFAULT_TEST_DATABASE_URL)

    def fake_ping(*, repo_root: Path | None = None, **_kwargs: Any) -> otp_mod.OtpPingResult:
        assert repo_root == REPO_ROOT
        return otp_mod.OtpPingResult(
            ok=True,
            pong=True,
            label="jobswarm-otp",
            label_exists=True,
            server_time_epoch=1798083881,
        )

    captured: dict[str, Any] = {}

    def fake_wait(**kwargs: Any) -> otp_mod.OtpResult:
        captured.update(kwargs)
        return otp_mod.OtpResult(
            code="Ab12Cd34",
            message_id="msg-mcp-1",
            sender="no-reply@greenhouse.io",
            subject="Security code for your application",
            received_at=1798083885,
            elapsed_seconds=1.25,
        )

    monkeypatch.setattr(otp_mod, "ping_otp_bridge", fake_ping)
    monkeypatch.setattr(otp_mod, "wait_for_otp", fake_wait)

    ping_payload, ping_err = _call_tool(server, "jobswarm_otp_ping", {})
    assert ping_err is False
    assert ping_payload["ok"] is True
    assert ping_payload["pong"] is True
    assert ping_payload["label"] == "jobswarm-otp"
    assert ping_payload["label_exists"] is True

    otp_payload, otp_err = _call_tool(
        server,
        "jobswarm_wait_for_otp",
        {
            "since_epoch": 1798083880,
            "provider": "greenhouse",
            "company": "Stripe",
            "timeout_s": 45.0,
            "poll_interval_s": 2.0,
        },
    )
    assert otp_err is False
    assert otp_payload["ok"] is True
    assert otp_payload["code"] == "Ab12Cd34"
    assert otp_payload["message_id"] == "msg-mcp-1"
    assert captured["since_epoch"] == 1798083880
    assert captured["provider"] == "greenhouse"
    assert captured["company"] == "Stripe"
    assert captured["timeout_s"] == 45.0
    assert captured["poll_interval_s"] == 2.0
    assert captured["db"] is not None

    # no_db=True passes db=None
    captured.clear()
    otp_no_db, otp_no_db_err = _call_tool(
        server,
        "jobswarm_wait_for_otp",
        {"since_epoch": 1798083880, "hints": ["greenhouse", "Anthropic"], "no_db": True},
    )
    assert otp_no_db_err is False
    assert otp_no_db["code"] == "Ab12Cd34"
    assert captured["db"] is None
    assert captured["hints"] == ["greenhouse", "Anthropic"]

    # Invalid timeout_s rejected cleanly as isError=True
    bad_payload, bad_err = _call_tool(
        server,
        "jobswarm_wait_for_otp",
        {"timeout_s": 0.0},
    )
    assert bad_err is True
    assert "ValidationError" in bad_payload["error"]


def test_onboarding_includes_sponsorship_passport_non_compete_and_arbitration(
    pg_db: JobSwarmDB,
    tmp_path: Path,
) -> None:
    import shutil
    import yaml

    # Copy profile/ to an isolated tmp repo so we never mutate the real profile files.
    shutil.copytree(REPO_ROOT / "profile", tmp_path / "profile")
    answers_path = tmp_path / "profile" / "application_answers.yaml"
    raw = yaml.safe_load(answers_path.read_text(encoding="utf-8"))
    raw["work_authorization"]["requires_sponsorship"] = None
    raw["identity"]["passport_country"] = None
    raw["legal"]["non_compete"] = None
    raw["legal"]["arbitration_agreement"] = None
    answers_path.write_text(yaml.safe_dump(raw, sort_keys=False), encoding="utf-8")

    pg_db.seed_candidate_context_from_yaml(tmp_path / "profile" / "candidate_context.yaml")
    server = JobSwarmMCPServer(repo_root=tmp_path, dsn=DEFAULT_TEST_DATABASE_URL)

    # 1. onboarding_next reports done=False and surfaces missing sponsorship/passport/legal fields
    step, is_err = _call_tool(server, "jobswarm_onboarding_next", {"batch_size": 1})
    assert is_err is False
    assert step["ok"] is True
    assert step["done"] is False
    assert step["application_answers_complete"] is False
    missing_fields = {item["field"] for item in step["missing_application_answers"]}
    assert missing_fields == {
        "work_authorization.requires_sponsorship",
        "identity.passport_country",
        "legal.non_compete",
        "legal.arbitration_agreement",
    }
    assert "sponsorship" in step["instruction"].lower()
    assert "non-compete" in step["instruction"].lower()

    # 2. Optional legal fields (finra_oba, government_official) surfaced only when include_optional_legal=True
    step_opt, is_err = _call_tool(
        server,
        "jobswarm_onboarding_next",
        {"batch_size": 1, "include_optional_legal": True},
    )
    assert is_err is False
    opt_fields = {item["field"] for item in step_opt["missing_application_answers"]}
    assert {"legal.finra_oba", "legal.government_official"} <= opt_fields

    # 3. jobswarm_set_application_answers validates and persists updates atomically
    saved, is_err = _call_tool(
        server,
        "jobswarm_set_application_answers",
        {
            "updates": {
                "work_authorization.requires_sponsorship": False,
                "identity.passport_country": "United States",
                "legal.non_compete": False,
                "legal.arbitration_agreement": True,
            }
        },
    )
    assert is_err is False
    assert saved["ok"] is True
    assert saved["application_answers_complete"] is True
    assert saved["missing_application_answers"] == []
    assert saved["application_answers"]["work_authorization"]["requires_sponsorship"] is False
    assert saved["application_answers"]["identity"]["passport_country"] == "United States"
    assert saved["application_answers"]["legal"]["non_compete"] is False
    assert saved["application_answers"]["legal"]["arbitration_agreement"] is True

    # 4. onboarding_next now reports done=True
    step_done, is_err = _call_tool(server, "jobswarm_onboarding_next", {"batch_size": 1})
    assert is_err is False
    assert step_done["done"] is True
    assert step_done["application_answers_complete"] is True
    assert step_done["missing_application_answers"] == []

    # 5. Invalid key rejected strictly
    bad_save, bad_err = _call_tool(
        server,
        "jobswarm_set_application_answers",
        {"updates": {"legal.not_a_real_field": True}},
    )
    assert bad_err is True
    assert "ValidationError" in bad_save["error"]

    # 6. onboard_profile prompt includes sponsorship, non-compete, arbitration, and passport country
    prompt_resp = server.handle_message(
        {
            "jsonrpc": "2.0",
            "id": 999,
            "method": "prompts/get",
            "params": {"name": "onboard_profile", "arguments": {}},
        }
    )
    assert prompt_resp is not None
    prompt_text = prompt_resp["result"]["messages"][0]["content"]["text"].lower()
    assert "sponsorship" in prompt_text
    assert "non-compete" in prompt_text
    assert "arbitration" in prompt_text
    assert "jobswarm_set_application_answers" in prompt_text
