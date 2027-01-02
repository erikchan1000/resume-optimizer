"""Unit tests for the Gmail Apps Script OTP bridge client and FlowStep validation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import ValidationError

from jobswarm.flows import AtsFlow, FlowStep
from jobswarm.otp import (
    OtpPingResult,
    OtpResult,
    expand_company_hints,
    ping_otp_bridge,
    resolve_otp_config,
    wait_for_otp,
)


class _FakeOtpDB:
    """In-memory fake of JobSwarmDB's OTP consume-once methods."""

    def __init__(self, *, initial_ids: list[str] | None = None, reject_ids: set[str] | None = None) -> None:
        self.consumed_ids: list[str] = list(initial_ids or [])
        self.reject_ids: set[str] = set(reject_ids or set())
        self.recorded_calls: list[dict[str, Any]] = []

    def recent_consumed_otp_ids(self, *, limit: int = 100) -> list[str]:
        return list(reversed(self.consumed_ids))[:limit]

    def record_consumed_otp(
        self,
        message_id: str,
        *,
        provider: str | None = None,
        company: str | None = None,
        code_length: int,
        received_at_epoch: int | None = None,
    ) -> bool:
        self.recorded_calls.append(
            {
                "message_id": message_id,
                "provider": provider,
                "company": company,
                "code_length": code_length,
                "received_at_epoch": received_at_epoch,
            }
        )
        if message_id in self.reject_ids or message_id in self.consumed_ids:
            return False
        self.consumed_ids.append(message_id)
        return True


def test_resolve_otp_config_precedence_and_validation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("JOBSWARM_OTP_URL", raising=False)
    monkeypatch.delenv("JOBSWARM_OTP_TOKEN", raising=False)

    # Missing completely -> RuntimeError
    with pytest.raises(RuntimeError, match="JOBSWARM_OTP_URL"):
        resolve_otp_config(tmp_path)

    # .env fallback
    (tmp_path / ".env").write_text(
        'JOBSWARM_OTP_URL="https://script.google.com/macros/s/abc/exec"\n'
        "JOBSWARM_OTP_TOKEN=secret-from-dotenv\n",
        encoding="utf-8",
    )
    assert resolve_otp_config(tmp_path) == (
        "https://script.google.com/macros/s/abc/exec",
        "secret-from-dotenv",
    )

    # Env overrides .env
    monkeypatch.setenv("JOBSWARM_OTP_URL", "http://127.0.0.1:8787/otp")
    monkeypatch.setenv("JOBSWARM_OTP_TOKEN", "secret-from-env")
    assert resolve_otp_config(tmp_path) == ("http://127.0.0.1:8787/otp", "secret-from-env")

    # Explicit args override env and .env
    assert resolve_otp_config(
        tmp_path,
        url="https://example.com/exec",
        token="explicit-tok",
    ) == ("https://example.com/exec", "explicit-tok")

    # Non-HTTP(S) URL rejected
    with pytest.raises(RuntimeError, match="must start with https:// or http://"):
        resolve_otp_config(tmp_path, url="ftp://example.com/exec", token="tok")

    # Empty env value fails loudly instead of falling back to .env
    monkeypatch.setenv("JOBSWARM_OTP_TOKEN", "   ")
    with pytest.raises(RuntimeError, match="JOBSWARM_OTP_TOKEN"):
        resolve_otp_config(tmp_path)


def test_ping_otp_bridge_success_and_redirect(tmp_path: Path) -> None:
    seen_methods: list[str] = []
    seen_bodies: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_methods.append(request.method)
        if request.method == "POST":
            seen_bodies.append(json.loads(request.content.decode("utf-8")))
            return httpx.Response(
                302,
                headers={"Location": "https://script.googleusercontent.com/macros/echo?lib=123"},
            )
        if request.method == "GET" and "script.googleusercontent.com" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "pong": True,
                    "label": "jobswarm-otp",
                    "label_exists": True,
                    "server_time_epoch": 1735000000,
                },
            )
        raise AssertionError(f"Unexpected request: {request.method} {request.url}")

    with httpx.Client(transport=httpx.MockTransport(handler), follow_redirects=True) as client:
        res = ping_otp_bridge(
            url="https://script.google.com/macros/s/test/exec",
            token="tok-123",
            repo_root=tmp_path,
            client=client,
        )

    assert isinstance(res, OtpPingResult)
    assert res.ok is True
    assert res.pong is True
    assert res.label == "jobswarm-otp"
    assert res.label_exists is True
    assert res.server_time_epoch == 1735000000
    assert seen_methods == ["POST", "GET"]
    assert seen_bodies == [{"token": "tok-123", "ping": True}]


def test_ping_otp_bridge_failures(tmp_path: Path) -> None:
    def unauthorized_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": False, "error": "unauthorized"})

    with httpx.Client(transport=httpx.MockTransport(unauthorized_handler)) as client:
        with pytest.raises(RuntimeError, match="unauthorized"):
            ping_otp_bridge(
                url="https://script.google.com/macros/s/test/exec",
                token="bad-tok",
                repo_root=tmp_path,
                client=client,
            )

    def http_500_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="Internal Server Error")

    with httpx.Client(transport=httpx.MockTransport(http_500_handler)) as client:
        with pytest.raises(RuntimeError, match="HTTP 500"):
            ping_otp_bridge(
                url="https://script.google.com/macros/s/test/exec",
                token="tok",
                repo_root=tmp_path,
                client=client,
            )

    def bad_json_handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>Sign in</html>")

    with httpx.Client(transport=httpx.MockTransport(bad_json_handler)) as client:
        with pytest.raises(RuntimeError, match="invalid JSON"):
            ping_otp_bridge(
                url="https://script.google.com/macros/s/test/exec",
                token="tok",
                repo_root=tmp_path,
                client=client,
            )


def test_wait_for_otp_polls_and_enforces_consume_once(tmp_path: Path) -> None:
    calls: list[dict[str, Any]] = []
    db = _FakeOtpDB(initial_ids=["msg-old-0"], reject_ids={"msg-raced-1"})

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        calls.append(payload)
        idx = len(calls)
        if idx == 1:
            return httpx.Response(200, json={"ok": True, "found": False})
        if idx == 2:
            # Simulates another worker claiming msg-raced-1 right before our DB insert
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "found": True,
                    "code": "111222",
                    "message_id": "msg-raced-1",
                    "sender": "no-reply@ashbyhq.com",
                    "subject": "Verification code",
                    "received_at": 1735000100,
                },
            )
        return httpx.Response(
            200,
            json={
                "ok": True,
                "found": True,
                "code": "Ab12Cd34",
                "message_id": "msg-fresh-2",
                "sender": "no-reply@greenhouse.io",
                "subject": "Your security code",
                "received_at": 1735000105,
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        res = wait_for_otp(
            since_epoch=1735000090,
            db=db,
            provider="greenhouse",
            company="Stripe",
            timeout_s=2.0,
            poll_interval_s=0.0,
            url="https://script.google.com/macros/s/test/exec",
            token="tok-abc",
            repo_root=tmp_path,
            client=client,
        )

    assert isinstance(res, OtpResult)
    assert res.code == "Ab12Cd34"
    assert res.message_id == "msg-fresh-2"
    assert res.sender == "no-reply@greenhouse.io"
    assert res.subject == "Your security code"
    assert res.received_at == 1735000105
    assert len(calls) == 3

    assert calls[0]["hints"] == ["greenhouse", "Stripe"]
    assert calls[0]["exclude_ids"] == ["msg-old-0"]
    assert calls[2]["exclude_ids"] == ["msg-old-0", "msg-raced-1"]
    assert db.consumed_ids == ["msg-old-0", "msg-fresh-2"]
    assert db.recorded_calls[-1]["code_length"] == 8


@pytest.mark.parametrize(
    "bad_payload",
    [
        {"ok": True, "found": True, "code": "abc", "message_id": "m1"},
        {"ok": True, "found": True, "code": "has space", "message_id": "m1"},
        {"ok": True, "found": True, "code": "1234-5678", "message_id": "m1"},
        {"ok": True, "found": True, "code": "1234567890123", "message_id": "m1"},
        {"ok": True, "found": True, "code": "482910", "message_id": ""},
    ],
)
def test_wait_for_otp_rejects_malformed_bridge_data(
    tmp_path: Path, bad_payload: dict[str, Any]
) -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=bad_payload)

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(RuntimeError):
            wait_for_otp(
                since_epoch=1735000000,
                timeout_s=1.0,
                poll_interval_s=0.0,
                url="https://script.google.com/macros/s/test/exec",
                token="tok",
                repo_root=tmp_path,
                client=client,
            )


def test_wait_for_otp_timeout(tmp_path: Path) -> None:
    def handler(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True, "found": False})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(TimeoutError, match="No matching email OTP received"):
            wait_for_otp(
                since_epoch=1735000000,
                hints=["stripe"],
                timeout_s=0.05,
                poll_interval_s=0.02,
                url="https://script.google.com/macros/s/test/exec",
                token="tok",
                repo_root=tmp_path,
                client=client,
            )


def test_flow_step_fill_email_otp_validation() -> None:
    step = FlowStep(id="otp", action="fill_email_otp", selector="#security_code")
    assert step.otp_hints == []
    assert step.otp_timeout_s == 60

    custom = FlowStep(
        id="otp_custom",
        action="fill_email_otp",
        selector="input[name='code']",
        otp_hints=["greenhouse", "stripe"],
        otp_timeout_s=120,
    )
    assert custom.otp_hints == ["greenhouse", "stripe"]
    assert custom.otp_timeout_s == 120

    flow = AtsFlow(
        provider="greenhouse",
        company="_default",
        steps=[
            FlowStep(id="open", action="goto", value="{{url}}"),
            custom,
            FlowStep(id="halt", action="stop_before_submit"),
        ],
    )
    roundtrip = AtsFlow.model_validate_json(flow.model_dump_json())
    assert roundtrip.steps[1].action == "fill_email_otp"

    # Missing selector fails
    with pytest.raises(ValidationError):
        FlowStep(id="missing_sel", action="fill_email_otp")

    # Out-of-range otp_timeout_s fails
    with pytest.raises(ValidationError):
        FlowStep(id="too_short", action="fill_email_otp", selector="#code", otp_timeout_s=4)

    with pytest.raises(ValidationError):
        FlowStep(id="too_long", action="fill_email_otp", selector="#code", otp_timeout_s=301)


@pytest.mark.parametrize(
    ("company", "expected"),
    [
        ("lightningai", ["lightningai", "lightning ai", "lightning"]),
        ("LightningAI", ["LightningAI", "Lightning AI", "Lightning"]),
        ("chaotic-labs", ["chaotic-labs", "chaotic labs", "chaotic"]),
        ("acme-labs", ["acme-labs", "acme labs"]),
        ("acme_cloud", ["acme_cloud", "acme cloud"]),
        ("lightning.ai", ["lightning.ai", "lightning ai", "lightning"]),
        ("mindrobotics", ["mindrobotics", "mind robotics"]),
        ("openart", ["openart"]),
        ("fooai", ["fooai"]),
        ("FooAI", ["FooAI"]),
        ("myco", ["myco"]),
        ("Stripe", ["Stripe"]),
        ("   ", []),
    ],
)
def test_expand_company_hints(company: str, expected: list[str]) -> None:
    assert expand_company_hints(company) == expected


def test_wait_for_otp_expands_company_slug_hints(tmp_path: Path) -> None:
    seen_hints: list[list[str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        seen_hints.append(payload["hints"])
        return httpx.Response(
            200,
            json={
                "ok": True,
                "found": True,
                "code": "12345678",
                "message_id": "msg-lightning-1",
                "sender": "no-reply@greenhouse.io",
                "subject": "Lightning AI security code",
                "received_at": 1735000200,
            },
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        res = wait_for_otp(
            since_epoch=1735000100,
            provider="greenhouse",
            company="lightningai",
            timeout_s=1.0,
            poll_interval_s=0.0,
            url="https://script.google.com/macros/s/test/exec",
            token="tok",
            repo_root=tmp_path,
            client=client,
        )

    assert res.code == "12345678"
    assert seen_hints == [["greenhouse", "lightningai", "lightning ai", "lightning"]]
