"""Static JSON Action Flow compiler, template resolver, and deterministic replay engine.

Tier 1 (Fast Path, 0 LLM nav tokens):
  Replay a verified static `AtsFlow` stored under `flows/<provider>/<company_slug>.json`
  (or `flows/<provider>/_default.json`) using headless Playwright (`headless=True`).

Tier 2 (Dynamic Discovery -> Auto-Encode):
  When no flow exists or `drift_detected=True`, an agent inspects the live ATS form
  via headless `browser-inspect` / `browser-stage` and saves a reusable `AtsFlow`.
"""

from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any, Literal

from patchright.sync_api import Frame, Page, sync_playwright
from pydantic import Field, model_validator

from jobswarm import get_repo_root
from jobswarm.browser import (
    _detect_blocker,
    _perform_combobox_fill,
    _profile_dir,
    _resolve_target_frame,
    open_browser_session,
    set_file_chooser_for_session,
    set_input_file_for_session,
)
from jobswarm.db import JobSwarmDB, utc_now
from jobswarm.egress import extract_host, pace_host
from jobswarm.models import ApplicationAnswers, StrictModel, TargetingPolicy
from jobswarm.otp import wait_for_otp

StepAction = Literal[
    "goto",
    "click",
    "wait_selector",
    "fill",
    "fill_email_otp",
    "select",
    "combobox",
    "check",
    "upload_resume",
    "assert_no_blocker",
    "screenshot",
    "stop_before_submit",
    "submit",
]

FlowOutcome = Literal[
    "staged",
    "submitted",
    "no_flow",
    "missing_variables",
    "drift_detected",
    "blocker",
    "error",
]

_VAR_RE = re.compile(r"\{\{\s*([a-zA-Z0-9_.-]+)\s*\}\}")
_EXACT_VAR_RE = re.compile(r"^\{\{\s*([a-zA-Z0-9_.-]+)\s*\}\}$")

_SELECTOR_REQUIRED_ACTIONS = {
    "click",
    "wait_selector",
    "fill",
    "fill_email_otp",
    "select",
    "combobox",
    "check",
    "submit",
}


class FlowCustomQuestion(StrictModel):
    key: str = Field(min_length=1)
    label: str = Field(min_length=1)
    required: bool = True


class FlowStep(StrictModel):
    id: str = Field(min_length=1)
    action: StepAction
    selector: str | None = None
    fallback_selectors: list[str] = Field(default_factory=list)
    frame_url: str | None = None
    value: str | bool | None = None
    trigger_selector: str | None = None
    option_selector: str | None = None
    optional: bool = False
    timeout_ms: int = Field(default=8000, ge=500, le=60000)
    otp_hints: list[str] = Field(default_factory=list)
    otp_timeout_s: int = Field(default=60, ge=5, le=300)

    @model_validator(mode="after")
    def _validate_action_requirements(self) -> FlowStep:
        if self.action in _SELECTOR_REQUIRED_ACTIONS and not self.selector:
            raise ValueError(f"Step {self.id!r} with action={self.action!r} requires `selector`")
        if self.action == "upload_resume" and not self.selector and not self.trigger_selector:
            raise ValueError(
                f"Step {self.id!r} with action='upload_resume' requires `selector` or `trigger_selector`"
            )
        return self


class AtsFlow(StrictModel):
    schema_version: Literal[1] = 1
    provider: str = Field(min_length=1)
    company: str = Field(min_length=1)
    description: str = ""
    url_pattern: str | None = None
    default_frame_url: str | None = None
    verified_at: str | None = None
    custom_questions: list[FlowCustomQuestion] = Field(default_factory=list)
    steps: list[FlowStep] = Field(min_length=1)


class FailedStepInfo(StrictModel):
    index: int
    id: str
    action: StepAction
    selector: str | None = None
    frame_url: str | None = None
    error: str


class FlowReplayResult(StrictModel):
    ok: bool
    flow_found: bool
    flow_path: str | None = None
    drift_detected: bool = False
    failed_step: FailedStepInfo | None = None
    missing_variables: list[str] = Field(default_factory=list)
    needs_custom_answers: bool = False
    blocker: str | None = None
    submitted: bool = False
    outcome: FlowOutcome
    screenshot_path: str | None = None
    receipt_path: str | None = None
    error: str | None = None


def _slugify(value: str) -> str:
    cleaned = re.sub(r"[^a-z0-9]+", "-", value.strip().lower()).strip("-")
    if not cleaned:
        raise ValueError(f"Cannot slugify empty value: {value!r}")
    return cleaned


def flows_root(repo_root: Path | None = None) -> Path:
    root = repo_root if repo_root is not None else get_repo_root()
    return root / "flows"


def flow_path_for(provider: str, company: str, repo_root: Path | None = None) -> Path:
    prov = _slugify(provider)
    comp = "_default" if company.strip() == "_default" else _slugify(company)
    return flows_root(repo_root) / prov / f"{comp}.json"


def save_flow(flow: AtsFlow, repo_root: Path | None = None) -> Path:
    """Validate and persist an `AtsFlow` to `flows/<provider>/<company_slug>.json`."""
    target = flow_path_for(flow.provider, flow.company, repo_root)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(flow.model_dump_json(indent=2), encoding="utf-8")
    return target.resolve()


def load_flow(
    provider: str,
    company: str,
    repo_root: Path | None = None,
) -> tuple[AtsFlow, Path] | None:
    """Load company-specific flow, falling back to `flows/<provider>/_default.json`."""
    company_path = flow_path_for(provider, company, repo_root)
    if company_path.is_file():
        flow = AtsFlow.model_validate_json(company_path.read_text(encoding="utf-8"))
        return flow, company_path.resolve()

    default_path = flow_path_for(provider, "_default", repo_root)
    if default_path.is_file():
        flow = AtsFlow.model_validate_json(default_path.read_text(encoding="utf-8"))
        return flow, default_path.resolve()

    return None


def list_flows(repo_root: Path | None = None) -> list[dict[str, Any]]:
    """List all saved static flows under `flows/<provider>/<company>.json`."""
    base = flows_root(repo_root)
    if not base.is_dir():
        return []
    entries: list[dict[str, Any]] = []
    for path in sorted(base.glob("*/*.json")):
        flow = AtsFlow.model_validate_json(path.read_text(encoding="utf-8"))
        entries.append(
            {
                "provider": flow.provider,
                "company": flow.company,
                "is_default": path.stem == "_default",
                "schema_version": flow.schema_version,
                "steps_count": len(flow.steps),
                "verified_at": flow.verified_at,
                "path": str(path.resolve()),
            }
        )
    return entries


def _lookup_variable(
    var_name: str,
    *,
    answers_dict: dict[str, Any],
    custom_answers: dict[str, Any],
    url: str,
    resume_pdf_path: Path | None,
) -> Any:
    if var_name == "url":
        return url or None
    if var_name == "resume_pdf":
        return str(resume_pdf_path.resolve()) if resume_pdf_path is not None else None
    if var_name.startswith("custom."):
        key = var_name[len("custom.") :]
        return custom_answers.get(key)

    cur: Any = answers_dict
    for part in var_name.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def resolve_template_value(
    raw_value: str | bool | None,
    *,
    answers: ApplicationAnswers,
    custom_answers: dict[str, Any] | None = None,
    url: str = "",
    resume_pdf_path: Path | None = None,
) -> tuple[str | bool | None, list[str]]:
    """Resolve `{{var}}` placeholders strictly; return `(resolved, missing_variables)`."""
    if raw_value is None or isinstance(raw_value, bool):
        return raw_value, []

    answers_dict = answers.model_dump()
    custom = custom_answers or {}
    missing: list[str] = []

    exact_match = _EXACT_VAR_RE.match(raw_value.strip())
    if exact_match:
        var_name = exact_match.group(1)
        val = _lookup_variable(
            var_name,
            answers_dict=answers_dict,
            custom_answers=custom,
            url=url,
            resume_pdf_path=resume_pdf_path,
        )
        if val is None:
            return None, [var_name]
        if isinstance(val, bool):
            return val, []
        return str(val), []

    def _replace(match: re.Match[str]) -> str:
        var_name = match.group(1)
        val = _lookup_variable(
            var_name,
            answers_dict=answers_dict,
            custom_answers=custom,
            url=url,
            resume_pdf_path=resume_pdf_path,
        )
        if val is None:
            if var_name not in missing:
                missing.append(var_name)
            return match.group(0)
        return str(val)

    resolved = _VAR_RE.sub(_replace, raw_value)
    return resolved, missing


def preflight_resolve_flow(
    flow: AtsFlow,
    *,
    answers: ApplicationAnswers,
    custom_answers: dict[str, Any] | None = None,
    url: str = "",
    resume_pdf_path: Path | None = None,
) -> tuple[dict[str, str | bool | None], list[str], bool]:
    """Resolve all step templates BEFORE launching Chrome.

    Returns `(resolved_step_values, missing_variables, needs_custom_answers)`.
    """
    custom = custom_answers or {}
    missing: list[str] = []
    resolved_values: dict[str, str | bool | None] = {}

    for q in flow.custom_questions:
        if q.required and custom.get(q.key) is None:
            var_key = f"custom.{q.key}"
            if var_key not in missing:
                missing.append(var_key)

    for step in flow.steps:
        resolved, step_missing = resolve_template_value(
            step.value,
            answers=answers,
            custom_answers=custom,
            url=url,
            resume_pdf_path=resume_pdf_path,
        )
        resolved_values[step.id] = resolved
        if step_missing and not step.optional:
            for var_name in step_missing:
                if var_name not in missing:
                    missing.append(var_name)

    needs_custom = any(v.startswith("custom.") for v in missing)
    return resolved_values, missing, needs_custom


def _resolve_selector_in_frame(
    target: Frame | Page,
    step: FlowStep,
    *,
    wait_state: Literal["attached", "visible"] = "visible",
) -> str:
    candidates = [s for s in [step.selector, *step.fallback_selectors] if s]
    last_err: Exception | None = None
    for sel in candidates:
        try:
            target.locator(sel).first.wait_for(state=wait_state, timeout=step.timeout_ms)
            return sel
        except Exception as exc:
            last_err = exc
    raise RuntimeError(f"All selectors failed in target frame ({candidates}): {last_err}")


def _resolve_frame_and_selector(
    page: Page,
    frame_hint: str | None,
    step: FlowStep,
    *,
    wait_state: Literal["attached", "visible"] = "visible",
) -> tuple[Frame | Page, str]:
    """Resolve target frame + matching selector, auto-scanning child iframes when frame_hint is None."""
    if frame_hint:
        target = _resolve_target_frame(page, frame_hint)
        return target, _resolve_selector_in_frame(target, step, wait_state=wait_state)

    candidates = [s for s in [step.selector, *step.fallback_selectors] if s]
    frames: list[Frame | Page] = [page]
    for f in page.frames:
        if f is page.main_frame:
            continue
        f_url = (f.url or "").lower()
        if not f_url or f_url.startswith("about:") or "recaptcha" in f_url or "hcaptcha" in f_url or "turnstile" in f_url:
            continue
        frames.append(f)

    # Fast pass across all candidate frames first, then full timeout on main/first frame
    fast_timeout = max(500, min(1500, step.timeout_ms // max(1, len(frames) * len(candidates))))
    last_err: Exception | None = None
    for target in frames:
        for sel in candidates:
            try:
                target.locator(sel).first.wait_for(state=wait_state, timeout=fast_timeout)
                return target, sel
            except Exception as exc:
                last_err = exc
                continue

    # Wait briefly for lazily-mounted iframes (e.g. Greenhouse embed) and retry once
    page.wait_for_timeout(1500)
    for f in page.frames:
        f_url = (f.url or "").lower()
        if not f_url or f_url.startswith("about:") or "recaptcha" in f_url or "hcaptcha" in f_url or "turnstile" in f_url:
            continue
        for sel in candidates:
            try:
                f.locator(sel).first.wait_for(state=wait_state, timeout=fast_timeout)
                return f, sel
            except Exception as exc:
                last_err = exc
                continue

    raise RuntimeError(f"All selectors failed across {len(page.frames)} frame(s) ({candidates}): {last_err}")


def _perform_combobox_step(
    target: Frame | Page,
    page: Page,
    selector: str,
    value: str,
    option_selector: str | None,
) -> None:
    if not option_selector:
        _perform_combobox_fill(target, page, selector, value)
        return

    loc = target.locator(selector).first
    loc.scroll_into_view_if_needed(timeout=5000)
    loc.click(timeout=8000)
    tag = ""
    try:
        tag = loc.evaluate("el => el.tagName.toLowerCase()")
    except Exception:
        tag = ""
    if tag in ("input", "textarea"):
        loc.fill(value, timeout=8000)
    else:
        page.keyboard.type(value, delay=25)
    page.wait_for_timeout(400)

    options = target.locator(option_selector)
    opt_count = min(options.count(), 30)
    value_lower = value.strip().lower()
    for idx in range(opt_count):
        opt = options.nth(idx)
        if not opt.is_visible():
            continue
        opt_text = (opt.inner_text(timeout=1000) or "").strip().lower()
        if value_lower == opt_text or value_lower in opt_text:
            opt.click(timeout=5000)
            return
    page.keyboard.press("Enter")


def replay_flow(
    flow: AtsFlow,
    *,
    url: str,
    answers: ApplicationAnswers,
    custom_answers: dict[str, Any] | None,
    resume_pdf_path: Path,
    out_dir: Path,
    db: JobSwarmDB,
    policy: TargetingPolicy,
    flow_path: Path | None = None,
    submit: bool = False,
    headless: bool = True,
    cdp_url: str | None = None,
    repo_root: Path | None = None,
    gate_attempts: int = 6,
) -> FlowReplayResult:
    """Deterministically replay a static `AtsFlow`, retrying fresh browser contexts
    when the invisible reCAPTCHA gate probabilistically refuses a token."""
    res = _replay_flow_once(
        flow,
        url=url,
        answers=answers,
        custom_answers=custom_answers,
        resume_pdf_path=resume_pdf_path,
        out_dir=out_dir,
        db=db,
        policy=policy,
        flow_path=flow_path,
        submit=submit,
        headless=headless,
        cdp_url=cdp_url,
        repo_root=repo_root,
    )
    attempt = 1
    while (
        res.blocker is not None
        and "refused to issue a token" in res.blocker
        and attempt < gate_attempts
    ):
        attempt += 1
        res = _replay_flow_once(
            flow,
            url=url,
            answers=answers,
            custom_answers=custom_answers,
            resume_pdf_path=resume_pdf_path,
            out_dir=out_dir,
            db=db,
            policy=policy,
            flow_path=flow_path,
            submit=submit,
            headless=headless,
            cdp_url=cdp_url,
            repo_root=repo_root,
        )
    return res


def _replay_flow_once(
    flow: AtsFlow,
    *,
    url: str,
    answers: ApplicationAnswers,
    custom_answers: dict[str, Any] | None,
    resume_pdf_path: Path,
    out_dir: Path,
    db: JobSwarmDB,
    policy: TargetingPolicy,
    flow_path: Path | None = None,
    submit: bool = False,
    headless: bool = True,
    cdp_url: str | None = None,
    repo_root: Path | None = None,
) -> FlowReplayResult:
    """Single deterministic replay attempt in a fresh browser context."""
    if not resume_pdf_path.is_file():
        raise FileNotFoundError(f"Tailored resume PDF missing: {resume_pdf_path}")

    flow_path_str = str(flow_path.resolve()) if flow_path is not None else None
    resolved_values, missing_vars, needs_custom = preflight_resolve_flow(
        flow,
        answers=answers,
        custom_answers=custom_answers,
        url=url,
        resume_pdf_path=resume_pdf_path,
    )
    if missing_vars:
        return FlowReplayResult(
            ok=False,
            flow_found=True,
            flow_path=flow_path_str,
            missing_variables=missing_vars,
            needs_custom_answers=needs_custom,
            outcome="missing_variables",
            error=f"Missing required variables: {', '.join(missing_vars)}",
        )

    pace_host(db, url, policy)
    host = extract_host(url)
    out_dir.mkdir(parents=True, exist_ok=True)
    staged_png = out_dir / "staged.png"
    confirm_png = out_dir / "confirmation.png"
    drift_png = out_dir / "drift.png"
    receipt_path = out_dir / "receipt.json"

    executed_steps: list[dict[str, Any]] = []
    submitted = False
    final_screenshot: Path | None = None

    used_cdp_url: str | None = None
    with sync_playwright() as p:
        with open_browser_session(
            p,
            _profile_dir(repo_root, host),
            headless=headless,
            cdp_url=cdp_url,
            repo_root=repo_root,
        ) as session:
            page = session.page
            used_cdp_url = session.cdp_url
            last_trigger_epoch: int = int(time.time())

            for idx, step in enumerate(flow.steps):
                val = resolved_values.get(step.id)
                if step.optional and step.action in ("fill", "select", "combobox", "check") and val is None:
                    executed_steps.append({"id": step.id, "action": step.action, "status": "skipped_null"})
                    continue

                frame_hint = step.frame_url if step.frame_url is not None else flow.default_frame_url
                try:
                    if step.action == "goto":
                        target_url = str(val or url)
                        page.goto(target_url, wait_until="domcontentloaded", timeout=max(step.timeout_ms, 30000))
                        page.wait_for_timeout(1500)
                        blocker = _detect_blocker(page)
                        if blocker is not None:
                            page.screenshot(path=str(staged_png), full_page=True)
                            return FlowReplayResult(
                                ok=False,
                                flow_found=True,
                                flow_path=flow_path_str,
                                blocker=blocker,
                                outcome="blocker",
                                screenshot_path=str(staged_png.resolve()),
                                error=blocker,
                            )

                    elif step.action == "assert_no_blocker":
                        blocker = _detect_blocker(page)
                        if blocker is not None:
                            page.screenshot(path=str(staged_png), full_page=True)
                            return FlowReplayResult(
                                ok=False,
                                flow_found=True,
                                flow_path=flow_path_str,
                                blocker=blocker,
                                outcome="blocker",
                                screenshot_path=str(staged_png.resolve()),
                                error=blocker,
                            )

                    elif step.action == "screenshot":
                        fname = str(val) if val else f"step_{step.id}.png"
                        shot_path = out_dir / fname
                        page.screenshot(path=str(shot_path), full_page=True)
                        final_screenshot = shot_path

                    elif step.action == "stop_before_submit":
                        blocker = _detect_blocker(page)
                        if blocker is not None:
                            page.screenshot(path=str(staged_png), full_page=True)
                            return FlowReplayResult(
                                ok=False,
                                flow_found=True,
                                flow_path=flow_path_str,
                                blocker=blocker,
                                outcome="blocker",
                                screenshot_path=str(staged_png.resolve()),
                                error=blocker,
                            )
                        if not submit:
                            page.screenshot(path=str(staged_png), full_page=True)
                            final_screenshot = staged_png
                            executed_steps.append({"id": step.id, "action": step.action, "status": "ok"})
                            break

                    elif step.action == "submit":
                        blocker = _detect_blocker(page)
                        if blocker is not None:
                            page.screenshot(path=str(staged_png), full_page=True)
                            return FlowReplayResult(
                                ok=False,
                                flow_found=True,
                                flow_path=flow_path_str,
                                blocker=blocker,
                                outcome="blocker",
                                screenshot_path=str(staged_png.resolve()),
                                error=blocker,
                            )
                        if not submit:
                            page.screenshot(path=str(staged_png), full_page=True)
                            final_screenshot = staged_png
                            executed_steps.append({"id": step.id, "action": step.action, "status": "halted_stage"})
                            break
                        target, matched_sel = _resolve_frame_and_selector(
                            page, frame_hint, step, wait_state="visible"
                        )
                        last_trigger_epoch = int(time.time())
                        target.locator(matched_sel).first.click(timeout=step.timeout_ms)
                        page.wait_for_timeout(3000)
                        page.screenshot(path=str(confirm_png), full_page=True)
                        final_screenshot = confirm_png
                        submitted = True

                    elif step.action == "fill_email_otp":
                        target, matched_sel = _resolve_frame_and_selector(
                            page, frame_hint, step, wait_state="visible"
                        )
                        otp_locs = target.locator(matched_sel)
                        hints = (
                            step.otp_hints
                            if step.otp_hints
                            else [h for h in (flow.provider, flow.company) if h and h != "_default"]
                        )
                        try:
                            otp = wait_for_otp(
                                since_epoch=last_trigger_epoch,
                                hints=hints,
                                db=db,
                                provider=flow.provider,
                                company=flow.company,
                                timeout_s=float(step.otp_timeout_s),
                                repo_root=repo_root,
                            )
                        except (TimeoutError, RuntimeError) as otp_exc:
                            page.screenshot(path=str(staged_png), full_page=True)
                            return FlowReplayResult(
                                ok=False,
                                flow_found=True,
                                flow_path=flow_path_str,
                                blocker=str(otp_exc),
                                outcome="blocker",
                                screenshot_path=str(staged_png.resolve()),
                                error=str(otp_exc),
                            )
                        if otp_locs.count() == len(otp.code) and len(otp.code) > 1:
                            for char_idx, ch in enumerate(otp.code):
                                otp_locs.nth(char_idx).fill(ch, timeout=step.timeout_ms)
                        else:
                            otp_locs.first.fill(otp.code, timeout=step.timeout_ms)
                        executed_steps.append(
                            {
                                "id": step.id,
                                "action": step.action,
                                "status": "ok",
                                "otp_message_id": otp.message_id,
                            }
                        )
                        continue

                    else:
                        wait_state: Literal["attached", "visible"] = (
                            "attached" if step.action == "upload_resume" and not step.trigger_selector else "visible"
                        )
                        if step.action == "upload_resume" and step.trigger_selector:
                            target = _resolve_target_frame(page, frame_hint)
                            with page.expect_file_chooser(timeout=step.timeout_ms) as fc_info:
                                target.locator(step.trigger_selector).first.click(timeout=step.timeout_ms)
                            set_file_chooser_for_session(
                                fc_info.value,
                                resume_pdf_path,
                                is_cdp=session.is_cdp,
                            )
                        else:
                            target, matched_sel = _resolve_frame_and_selector(
                                page, frame_hint, step, wait_state=wait_state
                            )
                            loc = target.locator(matched_sel).first
                            if step.action == "wait_selector":
                                pass
                            elif step.action == "click":
                                last_trigger_epoch = int(time.time())
                                loc.click(timeout=step.timeout_ms)
                                page.wait_for_timeout(800)
                            elif step.action == "fill":
                                loc.fill(str(val), timeout=step.timeout_ms)
                            elif step.action == "select":
                                loc.select_option(str(val), timeout=step.timeout_ms)
                            elif step.action == "combobox":
                                _perform_combobox_step(target, page, matched_sel, str(val), step.option_selector)
                            elif step.action == "check":
                                if bool(val):
                                    loc.check(timeout=step.timeout_ms)
                                else:
                                    loc.uncheck(timeout=step.timeout_ms)
                            elif step.action == "upload_resume":
                                set_input_file_for_session(
                                    loc,
                                    resume_pdf_path,
                                    is_cdp=session.is_cdp,
                                    timeout=step.timeout_ms,
                                )
                            else:
                                raise ValueError(f"Unhandled step action: {step.action!r}")

                    executed_steps.append({"id": step.id, "action": step.action, "status": "ok"})
                except Exception as exc:
                    if step.optional:
                        executed_steps.append(
                            {"id": step.id, "action": step.action, "status": "skipped_optional", "error": str(exc)}
                        )
                        continue
                    page.screenshot(path=str(drift_png), full_page=True)
                    receipt_payload = {
                        "timestamp": utc_now(),
                        "url": url,
                        "flow_path": flow_path_str,
                        "outcome": "drift_detected",
                        "steps": executed_steps,
                        "failed_step": {
                            "index": idx,
                            "id": step.id,
                            "action": step.action,
                            "selector": step.selector,
                            "frame_url": frame_hint,
                            "error": str(exc),
                        },
                    }
                    receipt_path.write_text(json.dumps(receipt_payload, indent=2), encoding="utf-8")
                    return FlowReplayResult(
                        ok=False,
                        flow_found=True,
                        flow_path=flow_path_str,
                        drift_detected=True,
                        failed_step=FailedStepInfo(
                            index=idx,
                            id=step.id,
                            action=step.action,
                            selector=step.selector,
                            frame_url=frame_hint,
                            error=str(exc),
                        ),
                        outcome="drift_detected",
                        screenshot_path=str(drift_png.resolve()),
                        receipt_path=str(receipt_path.resolve()),
                        error=f"Selector drift at step {step.id!r}: {exc}",
                    )

            post_blocker = _detect_blocker(page)
            if post_blocker is not None:
                page.screenshot(path=str(staged_png), full_page=True)
                return FlowReplayResult(
                    ok=False,
                    flow_found=True,
                    flow_path=flow_path_str,
                    blocker=post_blocker,
                    outcome="blocker",
                    screenshot_path=str(staged_png.resolve()),
                    error=post_blocker,
                )

            if final_screenshot is None:
                page.screenshot(path=str(staged_png), full_page=True)
                final_screenshot = staged_png
            final_url = page.url

    outcome: FlowOutcome = "submitted" if submitted else "staged"
    receipt = {
        "timestamp": utc_now(),
        "url": url,
        "final_url": final_url,
        "cdp_url": used_cdp_url,
        "flow_path": flow_path_str,
        "resume_pdf_path": str(resume_pdf_path.resolve()),
        "mode": "auto" if submit else "stage",
        "submitted": submitted,
        "outcome": outcome,
        "steps": executed_steps,
        "screenshot_path": str(final_screenshot.resolve()),
    }
    receipt_path.write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    return FlowReplayResult(
        ok=True,
        flow_found=True,
        flow_path=flow_path_str,
        submitted=submitted,
        outcome=outcome,
        screenshot_path=str(final_screenshot.resolve()),
        receipt_path=str(receipt_path.resolve()),
    )
