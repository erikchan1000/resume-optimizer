"""Local client for the Gmail Apps Script OTP pull bridge (`scripts/apps_script_otp_bridge.gs`)."""

from __future__ import annotations

import contextlib
import os
import re
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx

from jobswarm import get_repo_root
from jobswarm.models import StrictModel

if TYPE_CHECKING:
    from jobswarm.db import JobSwarmDB

_OTP_CODE_RE = re.compile(r"^[A-Za-z0-9]{4,12}$")
_OTP_SEP_RE = re.compile(r"[-_.]+")
_OTP_CAMEL_BOUNDARY_RE = re.compile(r"([a-z0-9])([A-Z])|([A-Z]+)([A-Z][a-z])")
_OTP_COMPACT_SUFFIX_RE = re.compile(
    r"^([a-z0-9]+?)(robotics|health|cloud|labs|tech|data|app|inc|ai|io|hq|co)$",
    re.IGNORECASE,
)


def _append_unique_ci(out: list[str], seen_lower: set[str], value: str) -> None:
    cleaned = " ".join(value.split()).strip()
    if not cleaned:
        return
    key = cleaned.lower()
    if key not in seen_lower:
        seen_lower.add(key)
        out.append(cleaned)


def expand_company_hints(company: str) -> list[str]:
    """Expand a company name or slug into case-insensitively deduplicated OTP hints.

    - Always includes the raw trimmed company string first.
    - Adds a space-separated form for hyphen/underscore/dot slugs (e.g. ``acme-labs`` -> ``acme labs``).
    - Splits camelCase or trailing compact suffixes (``ai``, ``io``, ``hq``, ``labs``, ``app``,
      ``inc``, ``co``, ``tech``, ``robotics``, ``health``, ``cloud``, ``data``) on single-word
      slugs only when the stem length is ``>= 4``.
    - Adds the standalone first token as a fallback only when its length is ``>= 5``.
    """
    raw = company.strip()
    if not raw:
        return []

    out: list[str] = []
    seen_lower: set[str] = set()
    _append_unique_ci(out, seen_lower, raw)

    sep_expanded: str | None = None
    if _OTP_SEP_RE.search(raw) is not None:
        candidate = " ".join(_OTP_SEP_RE.sub(" ", raw).split())
        if candidate:
            sep_expanded = candidate
            _append_unique_ci(out, seen_lower, candidate)

    spaced_forms: list[str] = []
    if sep_expanded is not None:
        spaced_forms.append(sep_expanded)

    if " " not in raw and sep_expanded is None:
        camel_spaced = " ".join(_OTP_CAMEL_BOUNDARY_RE.sub(r"\1\3 \2\4", raw).split())
        if camel_spaced.lower() != raw.lower():
            stem = camel_spaced.split()[0]
            if len(stem) >= 4:
                _append_unique_ci(out, seen_lower, camel_spaced)
                spaced_forms.append(camel_spaced)

        if raw.islower() or (raw[0].isupper() and raw[1:].islower()):
            suffix_match = _OTP_COMPACT_SUFFIX_RE.match(raw)
            if suffix_match is not None:
                stem, suffix = suffix_match.group(1), suffix_match.group(2)
                if len(stem) >= 4:
                    split_form = f"{stem} {suffix}"
                    _append_unique_ci(out, seen_lower, split_form)
                    spaced_forms.append(split_form)

    for form in spaced_forms:
        parts = form.split()
        if len(parts) >= 2 and len(parts[0]) >= 5:
            _append_unique_ci(out, seen_lower, parts[0])

    return out


class OtpPingResult(StrictModel):
    ok: bool
    pong: bool
    label: str
    label_exists: bool
    server_time_epoch: int


class OtpResult(StrictModel):
    code: str
    message_id: str
    sender: str = ""
    subject: str = ""
    received_at: int | None = None
    elapsed_seconds: float


def _read_dotenv_value(repo_root: Path, key: str) -> str | None:
    env_path = repo_root / ".env"
    if not env_path.is_file():
        return None
    for line in env_path.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or "=" not in stripped:
            continue
        k, v = stripped.split("=", 1)
        if k.strip() == key:
            val = v.strip().strip('"').strip("'")
            return val or None
    return None


def _resolve_setting(explicit: str | None, env_key: str, root: Path) -> str | None:
    if explicit is not None:
        return explicit.strip() or None
    if env_key in os.environ:
        return os.environ[env_key].strip() or None
    return _read_dotenv_value(root, env_key)


def resolve_otp_config(
    repo_root: Path | None = None,
    *,
    url: str | None = None,
    token: str | None = None,
) -> tuple[str, str]:
    """Resolve `(JOBSWARM_OTP_URL, JOBSWARM_OTP_TOKEN)` from explicit args, env, or `.env`."""
    root = repo_root if repo_root is not None else get_repo_root()
    resolved_url = _resolve_setting(url, "JOBSWARM_OTP_URL", root)
    resolved_token = _resolve_setting(token, "JOBSWARM_OTP_TOKEN", root)

    missing: list[str] = []
    if not resolved_url:
        missing.append("JOBSWARM_OTP_URL")
    if not resolved_token:
        missing.append("JOBSWARM_OTP_TOKEN")
    if missing:
        raise RuntimeError(
            f"Missing {', '.join(missing)}. Configure the Gmail Apps Script OTP bridge in "
            "environment or .env (see scripts/apps_script_otp_bridge.gs)."
        )

    assert resolved_url is not None and resolved_token is not None
    if not (resolved_url.startswith("https://") or resolved_url.startswith("http://")):
        raise RuntimeError(
            f"JOBSWARM_OTP_URL must start with https:// or http:// (got {resolved_url!r})"
        )
    return resolved_url, resolved_token


def _post_bridge(
    url: str,
    payload: dict[str, Any],
    *,
    timeout_s: float = 15.0,
    client: httpx.Client | None = None,
) -> dict[str, Any]:
    """POST JSON to the Apps Script bridge and return the validated JSON object."""
    try:
        cm = (
            contextlib.nullcontext(client)
            if client is not None
            else httpx.Client(follow_redirects=True, timeout=timeout_s)
        )
        with cm as active_client:
            resp = active_client.post(url, json=payload, timeout=timeout_s)
    except httpx.HTTPError as exc:
        raise RuntimeError(f"OTP bridge HTTP request failed: {exc}") from exc

    if resp.status_code < 200 or resp.status_code >= 300:
        raise RuntimeError(f"OTP bridge returned HTTP {resp.status_code}: {resp.text[:300]}")

    try:
        data = resp.json()
    except ValueError as exc:
        raise RuntimeError(f"OTP bridge returned invalid JSON: {exc}") from exc

    if not isinstance(data, dict):
        raise RuntimeError(f"OTP bridge returned non-object JSON: {type(data).__name__}")
    if data.get("ok") is not True:
        raise RuntimeError(f"OTP bridge error: {data.get('error') or data}")
    return data


def ping_otp_bridge(
    *,
    url: str | None = None,
    token: str | None = None,
    repo_root: Path | None = None,
    timeout_s: float = 15.0,
    client: httpx.Client | None = None,
) -> OtpPingResult:
    """Verify bridge URL, shared token, and Gmail `jobswarm-otp` label presence."""
    resolved_url, resolved_token = resolve_otp_config(repo_root, url=url, token=token)
    data = _post_bridge(
        resolved_url,
        {"token": resolved_token, "ping": True},
        timeout_s=timeout_s,
        client=client,
    )
    return OtpPingResult.model_validate(data)


def _normalize_hints(
    hints: list[str] | None,
    *,
    provider: str | None,
    company: str | None,
) -> list[str]:
    if hints is not None:
        raw_hints = list(hints)
    else:
        raw_hints = []
        if provider and provider.strip() and provider.strip() != "_default":
            raw_hints.append(provider)
        if company and company.strip() and company.strip() != "_default":
            raw_hints.extend(expand_company_hints(company))

    cleaned: list[str] = []
    seen_lower: set[str] = set()
    for item in raw_hints:
        _append_unique_ci(cleaned, seen_lower, item)
    return cleaned


def wait_for_otp(
    *,
    since_epoch: int,
    hints: list[str] | None = None,
    db: JobSwarmDB | None = None,
    provider: str | None = None,
    company: str | None = None,
    timeout_s: float = 60.0,
    poll_interval_s: float = 3.0,
    url: str | None = None,
    token: str | None = None,
    repo_root: Path | None = None,
    client: httpx.Client | None = None,
) -> OtpResult:
    """Poll the Gmail OTP bridge until a matching, unconsumed OTP arrives or timeout expires."""
    if timeout_s <= 0:
        raise ValueError(f"timeout_s must be > 0, got {timeout_s}")
    if poll_interval_s < 0:
        raise ValueError(f"poll_interval_s must be >= 0, got {poll_interval_s}")

    resolved_url, resolved_token = resolve_otp_config(repo_root, url=url, token=token)
    cleaned_hints = _normalize_hints(hints, provider=provider, company=company)

    started = time.monotonic()
    local_seen: list[str] = []
    request_timeout_s = min(30.0, max(1.0, timeout_s))

    cm = (
        contextlib.nullcontext(client)
        if client is not None
        else httpx.Client(follow_redirects=True, timeout=request_timeout_s)
    )
    with cm as active_client:
        while True:
            db_ids = db.recent_consumed_otp_ids() if db is not None else []
            exclude_ids = list(dict.fromkeys([*db_ids, *local_seen]))

            data = _post_bridge(
                resolved_url,
                {
                    "token": resolved_token,
                    "since_epoch": since_epoch,
                    "hints": cleaned_hints,
                    "exclude_ids": exclude_ids,
                },
                timeout_s=request_timeout_s,
                client=active_client,
            )

            if data.get("found") is True:
                raw_code = data.get("code")
                raw_msg_id = data.get("message_id")
                if not isinstance(raw_code, str) or not _OTP_CODE_RE.match(raw_code):
                    raise RuntimeError(f"OTP bridge returned malformed code: {raw_code!r}")
                if not isinstance(raw_msg_id, str) or not raw_msg_id.strip():
                    raise RuntimeError(f"OTP bridge returned invalid message_id: {raw_msg_id!r}")
                message_id = raw_msg_id.strip()

                raw_received_at = data.get("received_at")
                if raw_received_at is None:
                    received_at: int | None = None
                elif isinstance(raw_received_at, bool) or not isinstance(raw_received_at, int):
                    raise RuntimeError(
                        f"OTP bridge returned invalid received_at: {raw_received_at!r}"
                    )
                else:
                    received_at = raw_received_at

                raw_sender = data.get("sender")
                raw_subject = data.get("subject")
                sender = "" if raw_sender is None else str(raw_sender)
                subject = "" if raw_subject is None else str(raw_subject)

                claimed = True
                if db is not None:
                    claimed = db.record_consumed_otp(
                        message_id,
                        provider=provider,
                        company=company,
                        code_length=len(raw_code),
                        received_at_epoch=received_at,
                    )

                if claimed:
                    return OtpResult(
                        code=raw_code,
                        message_id=message_id,
                        sender=sender,
                        subject=subject,
                        received_at=received_at,
                        elapsed_seconds=round(time.monotonic() - started, 3),
                    )

                if message_id not in local_seen:
                    local_seen.append(message_id)

            remaining = timeout_s - (time.monotonic() - started)
            if remaining <= 0:
                break
            if poll_interval_s > 0:
                time.sleep(min(poll_interval_s, remaining))
                if time.monotonic() - started >= timeout_s:
                    break

    raise TimeoutError(
        f"No matching email OTP received within {timeout_s:.0f}s "
        f"(hints={cleaned_hints}, since_epoch={since_epoch})"
    )
