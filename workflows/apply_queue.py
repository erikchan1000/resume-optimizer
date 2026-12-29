"""Stage 3 Workflow: Host-Sharded Simultaneous Multi-Host ATS Applying + Static Flow Replay.

Concurrency & Zero-Focus-Stealing Architecture:
  - Groups verified jobs by ATS host (`extract_host(apply_url or url)`).
  - Runs DISTINCT ATS hosts concurrently via `parallel(host_lanes, run_host_lane)`
    (each host uses its own isolated `.playwright-profiles/<host>/` directory and
    SQLite WAL + `busy_timeout=15000` + `BEGIN IMMEDIATE` atomic guards).
  - Keeps jobs on the SAME ATS host strictly SERIAL inside `pipeline(host_jobs, apply_one_job)`
    to respect per-host rate pacing and avoid anti-bot rate limits.
  - 100% HEADLESS background execution by default (real Chrome `--headless=new`,
    never stealing macOS focus; NEVER invokes a visible GUI `/browser` subagent).
  - 2-Tier Dynamic-to-Static Loop per job:
      Tier 1 (0 LLM tokens): `python3 -m jobswarm flow-replay <job_id>` replays a cached
             static JSON flow deterministically.
      Tier 2 (headless fallback): Only spawned on `no_flow`, `drift_detected`, or
             `needs_custom_answers` — dynamically inspects/stages via headless
             `browser-inspect` / `browser-stage` and encodes a reusable static JSON flow
             via `flow-save` so future jobs on that board run at 0 LLM navigation tokens.

Run via agy `run_workflow`:
  ScriptPath: <repo>/workflows/apply_queue.py
  Args (optional):
    {
      "job_ids": [],       # Optional explicit list; defaults to `verified` jobs
      "limit": 10,
      "submit": false,     # Default false (`stage` mode — stops before clicking Submit)
      "headed": false,     # Default false (100% headless background execution)
      "max_seconds": 900
    }
"""

import json
import subprocess
from collections import OrderedDict
from pathlib import Path
from urllib.parse import urlparse

explicit_ids = args.get("job_ids") or []
limit = int(args.get("limit", 10))
allow_submit = bool(args.get("submit", False))
headed = bool(args.get("headed", False))
max_seconds = int(args.get("max_seconds", 900))


def extract_host(url):
    host = (urlparse(url).hostname or "").lower()
    if not host:
        raise ValueError(f"Cannot extract hostname from URL: {url!r}")
    return host


def run_cli(cli_args, *, check=True):
    proc = subprocess.run(
        ["python3", "-m", "jobswarm", *cli_args],
        capture_output=True,
        text=True,
        check=check,
    )
    stdout = proc.stdout.strip()
    if not stdout:
        raise RuntimeError(
            f"jobswarm {' '.join(cli_args)} exited {proc.returncode} with empty stdout; stderr={proc.stderr.strip()}"
        )
    return json.loads(stdout), proc.returncode


phase("Load Verified Queue & Shard by Host")
if explicit_ids:
    jobs = [run_cli(["get-job", str(jid), "--compact"])[0]["job"] for jid in explicit_ids]
else:
    jobs = run_cli(["list", "--status", "verified", "--limit", str(limit)])[0]["jobs"]

host_buckets = OrderedDict()
for job in jobs:
    target_url = job.get("apply_url") or job["url"]
    host = extract_host(target_url)
    host_buckets.setdefault(host, []).append(job)

host_lanes = [{"host": host, "jobs": lane_jobs} for host, lane_jobs in host_buckets.items()]
log(
    f"Queued {len(jobs)} verified job(s) across {len(host_lanes)} ATS host lane(s) "
    f"(submit={allow_submit}, headed={headed}): "
    + ", ".join(f"{lane['host']}={len(lane['jobs'])}" for lane in host_lanes)
)

if not jobs:
    log("No verified jobs waiting to stage/apply.")
else:
    application_answers_yaml = Path("profile/application_answers.yaml").read_text(encoding="utf-8")
    experience_bank_yaml = Path("profile/experience_bank.yaml").read_text(encoding="utf-8")
    context_payload = run_cli(["context-show"])[0]
    candidate_context_block = str(context_payload.get("rendered_context_block") or "").strip()

    phase("Host-Sharded Multi-Host ATS Swarming")

    apply_schema = {
        "type": "object",
        "properties": {
            "job_id": {"type": "integer"},
            "outcome": {"type": "string", "enum": ["staged", "applied", "blocked", "error"]},
            "flow_saved": {"type": "boolean"},
            "screenshot_path": {"type": "string"},
            "note": {"type": "string"},
        },
        "required": ["job_id", "outcome", "flow_saved", "screenshot_path", "note"],
    }

    submit_instruction = (
        "AUTO-SUBMIT IS AUTHORIZED: pass `--submit` (and `--submit-selector <css>` for `browser-stage`) "
        "ONLY if zero CAPTCHAs, zero missing required fields, and zero errors."
        if allow_submit
        else "STAGE MODE (default): DO NOT pass `--submit`. Fill fields, upload tailored PDF, "
        "capture `staged.png`, and stop before clicking Submit."
    )

    mode_flag_note = (
        "HEADED MODE ENABLED: pass `--headed` to browser CLI commands."
        if headed
        else "100% HEADLESS BACKGROUND MODE: NEVER pass `--headed` and NEVER invoke `/browser` GUI. "
        "All `jobswarm browser-inspect`, `browser-stage`, and `flow-replay` calls run silently headless."
    )

    async def apply_one_job(job):
        jid = int(job["job_id"])
        company = job["company"]
        title = job["title"]
        provider = job["provider"]
        target_url = job.get("apply_url") or job["url"]
        host = extract_host(target_url)
        run_dir = job["run_dir"]

        # --------------------------------------------------------------
        # Tier 1: Deterministic Static Flow Replay (0 LLM navigation tokens)
        # --------------------------------------------------------------
        replay_cmd = ["flow-replay", str(jid)]
        if allow_submit:
            replay_cmd.append("--submit")
        if headed:
            replay_cmd.append("--headed")

        replay, rc = run_cli(replay_cmd, check=False)
        outcome = replay.get("outcome")

        tier1_complete = replay.get("ok") and (
            (outcome == "submitted" or bool(replay.get("submitted")))
            if allow_submit
            else outcome in ("staged", "submitted")
        )
        if tier1_complete:
            final_outcome = "applied" if (replay.get("submitted") or outcome == "submitted") else "staged"
            log(f"  [Tier-1 0-token replay] job_id={jid} ({company} @ {host}) -> {final_outcome}")
            return {
                "job_id": jid,
                "company": company,
                "host": host,
                "tier": "static_replay",
                "outcome": final_outcome,
                "flow_saved": False,
                "screenshot_path": replay.get("screenshot_path") or "",
                "note": f"Replayed static flow {replay.get('flow_path', '')}",
            }

        if outcome == "blocker" or replay.get("blocker"):
            blocker_msg = str(replay.get("blocker") or replay.get("error") or "Anti-bot/CAPTCHA blocker")
            log(f"  [Tier-1 blocker] job_id={jid} ({company} @ {host}) -> blocked: {blocker_msg}")
            return {
                "job_id": jid,
                "company": company,
                "host": host,
                "tier": "static_replay",
                "outcome": "blocked",
                "flow_saved": False,
                "screenshot_path": replay.get("screenshot_path") or "",
                "note": blocker_msg,
            }

        missing_vars = list(replay.get("missing_variables") or [])
        non_custom_missing = [v for v in missing_vars if not str(v).startswith("custom.")]
        if non_custom_missing:
            question = f"Missing required profile answers in application_answers.yaml: {', '.join(non_custom_missing)}"
            run_cli(
                [
                    "ask-question",
                    str(jid),
                    "--category",
                    "missing_profile",
                    "--question",
                    question,
                ]
            )
            log(f"  [Tier-1 missing profile] job_id={jid} ({company} @ {host}) -> blocked: {question}")
            return {
                "job_id": jid,
                "company": company,
                "host": host,
                "tier": "static_replay",
                "outcome": "blocked",
                "flow_saved": False,
                "screenshot_path": replay.get("screenshot_path") or "",
                "note": question,
            }

        # --------------------------------------------------------------
        # Tier 2: Headless Dynamic Inspection + Static Flow Auto-Encoding
        # --------------------------------------------------------------
        only_custom_needed = bool(replay.get("needs_custom_answers")) and bool(replay.get("flow_found")) and not replay.get("drift_detected")

        if only_custom_needed:
            tier2_steps = (
                f"Static flow `{replay.get('flow_path')}` exists and matched, but requires custom screening "
                f"answers for variables: {json.dumps(missing_vars)}.\n"
                f"1. Read `{replay.get('flow_path')}` to see the exact `custom_questions` labels/keys.\n"
                f"2. Draft truthful, prompt-specific, external-ready answers via grounded LLM generation "
                f"(`src/jobswarm/essay_drafter.py` / `draft_custom_answer`), grounded in experience_bank.yaml, "
                f"application_answers.yaml, and Candidate Context below (honor any explicit word-count hint "
                f"in the prompt; otherwise 2-4 crisp sentences for open-ended text boxes and 1-2 sentences for "
                f"short fields; pass `prior_answers` so multiple fields on the same form NEVER receive duplicate "
                f"or generic boilerplate; NEVER dump internal repo slugs, PR numbers, file paths, or obscure "
                f"internal counts like LOC/test counts—use plain company/product names and easy-to-understand "
                f"metrics only; fail closed on LLM error instead of substituting generic text; "
                f"NEVER guess any `null` profile field or legal disclosure such as FINRA/OBA or arbitration; "
                f"if a question requires an unknown personal fact, call `python3 -m jobswarm ask-question {jid} "
                f"--category custom_question --question \"...\"` and return outcome='blocked').\n"
                f"3. Write `{run_dir}/custom_answers.json` (`{{\"<key>\": \"<answer>\"}}`) with verbatim answer text.\n"
                f"4. Run `python3 -m jobswarm flow-replay {jid} --custom-answers {run_dir}/custom_answers.json`"
                f"{' --submit' if allow_submit else ''}{' --headed' if headed else ''}.\n"
                f"5. Visually inspect the resulting screenshot via `read_file` with "
                f"ImageOptions={{\"MediaResolution\": \"medium\"}} and return via `finish` (flow_saved=false)."
            )
        else:
            reason = (
                f"Selector drift detected at step {json.dumps(replay.get('failed_step'))} in `{replay.get('flow_path')}`"
                if replay.get("drift_detected")
                else (
                    f"Cached flow `{replay.get('flow_path')}` only supports staging (no submit step / company-specific fields)"
                    if (allow_submit and replay.get("ok") and outcome == "staged")
                    else f"No static flow cached yet for provider={provider!r}, company={company!r}"
                )
            )
            tier2_steps = (
                f"Tier-1 replay fell through ({reason}). Perform headless dynamic inspection and compile a "
                f"reusable static JSON flow:\n"
                f"1. Run `python3 -m jobswarm browser-inspect {jid}`{' --headed' if headed else ''}.\n"
                f"   - If CAPTCHA, anti-bot wall, login wall, or 0 real form fields are reported, STOP immediately "
                f"and return outcome='blocked'.\n"
                f"2. Read `{run_dir}/form_spec.json` (only read `{run_dir}/form_inspect.png` at medium resolution "
                f"if labels are ambiguous).\n"
                f"   - If ANY required field maps to a `null` value in `profile/application_answers.yaml` "
                f"(e.g., `earliest_start_date`, `postal_code`, `passport_country`) or asks a high-stakes legal "
                f"disclosure (FINRA/OBA, binding arbitration, government-official relations), NEVER guess or "
                f"synthesize: call `python3 -m jobswarm ask-question {jid} --category missing_profile "
                f"--question \"...\"` and return outcome='blocked'.\n"
                f"3. Write `{run_dir}/fills.json` mapping exact selectors (with optional `frame_url` and `combobox` "
                f"actions as needed) to deterministic profile answers, verified tailored PDF path, and prompt-specific, "
                f"external-ready custom answers drafted via `src/jobswarm/essay_drafter.py` (honor word-count hints, "
                f"NEVER duplicate or emit generic boilerplate across fields, zero internal repo slugs/PR numbers/file "
                f"paths/LOC counts). Apply `src/jobswarm/form_rules.py` polarity strictly: candidate is a U.S. Citizen "
                f"(`work_authorization.us_citizen: true`, `identity.passport_country: 'United States'`) — ALWAYS "
                f"select U.S. Citizen / U.S. Person / Yes for U.S. citizenship, ITAR/EAR export-control, FedRAMP, "
                f"CJIS, and work-authorization status questions (`pick_us_citizen_option`, `pick_work_auth_option`), "
                f"answer No to OFAC/sanctioned-country citizenship questions, check sponsorship/visa intent BEFORE "
                f"work authorization (never invert `requires_sponsorship: false` to Yes, and never let incidental "
                f"`(e.g. visa)` or `Please note: visa holders...` text invert U.S. Person/work-auth questions to No), "
                f"separate `<input type=text>` location matching (never fill `Yes` in city/state text boxes), "
                f"intersect office/city multi-selects with job open locations, and map unprofiled EEO fields strictly "
                f"to explicit decline options.\n"
                f"4. Run `python3 -m jobswarm browser-stage {jid} {run_dir}/fills.json`"
                f"{' --submit --submit-selector <css>' if allow_submit else ''}.\n"
                f"5. If staging/submission succeeds cleanly with zero blockers/errors, compile a parameterized "
                f"reusable `AtsFlow` JSON at `{run_dir}/learned_flow.json` (use `{{{{identity.first_name}}}}`, "
                f"`{{{{identity.email}}}}`, `{{{{resume_pdf}}}}`, `{{{{custom.<key>}}}}` — ZERO hardcoded personal "
                f"data!) and persist it via `python3 -m jobswarm flow-save {run_dir}/learned_flow.json` (set flow_saved=true).\n"
                f"6. Visually inspect `{run_dir}/staged.png` (or `confirmation.png`) via `read_file` with "
                f"ImageOptions={{\"MediaResolution\": \"medium\"}} and return via `finish`."
            )

        prompt = (
            f"Headless ATS Apply Agent for job_id={jid}: {company} — {title} (provider={provider}, host={host}).\n"
            f"Target apply_url: {target_url}\n"
            f"Run dir: {run_dir}\n"
            f"Follow `.agents/skills/ats-apply/SKILL.md` safety rules strictly (NEVER bypass displayed CAPTCHAs or SMS/app 2FA).\n"
            f"AUDIT SAFETY BRAKES (NON-NEGOTIABLE):\n"
            f"- U.S. Citizenship & Sponsorship polarity: candidate IS a U.S. Citizen (`work_authorization.us_citizen: true`, `identity.passport_country: 'United States'`). Always answer U.S. Citizen / U.S. Person / Yes on U.S. citizenship, ITAR/EAR export-control, FedRAMP, CJIS, and work-authorization status dropdowns (while answering No to OFAC/sanctioned-country citizenship questions like Cuba/Iran/North Korea/Syria/Crimea). Check explicit sponsorship intent BEFORE work authorization/eligibility; NEVER invert `requires_sponsorship: false` to Yes, and NEVER let helper notes (`Please note: Visa holders...`, `(e.g. you have a visa)`) invert U.S. Person or work-authorization questions to No.\n"
            f"- Text location & city hubs: NEVER fill `Yes` into a city/state `<input type=text>`; intersect office/city multi-selects with the job's actual open locations.\n"
            f"- EEO & legal/null fields: unprofiled EEO demographics MUST use explicit decline options only (never `Not listed`, guessed `No`, inferred pronouns, or `I identify as a non-protected veteran`). Fail closed via `ask-question` on `null` fields (`earliest_start_date`, `postal_code`, `passport_country`) and legal disclosures (FINRA/OBA, binding arbitration, government-official relations).\n"
            f"- Custom essays: generate prompt-specific grounded answers using Candidate Context + `experience_bank.yaml` (`src/jobswarm/essay_drafter.py`); honor word-count hints, NEVER duplicate answers across fields, and NEVER fall back to generic boilerplate.\n"
            f"- Strict confirmation & verbatim receipts: on Ashby, verify the dedicated confirmation container/heading with NO active submit spinner and NO visible form+submit button (never match substrings in JD body text). Record `resume_pdf_sha256` and **verbatim** Q&A text values in `receipt.json` (never length-only placeholders like `textarea_len`).\n"
            f"EMAIL OTP RETRIEVAL: If the ATS prompts for an email verification/security code (e.g. Greenhouse 8-char code or email OTP), "
            f"do NOT immediately mark it blocked — record `since_epoch` right before triggering submit/send-code and pull the code via "
            f"`python3 -m jobswarm wait-for-otp --provider {provider} --company \"{company}\" --since <epoch>` (or MCP tool `jobswarm_wait_for_otp`, "
            f"or Tier-1 `fill_email_otp` flow step), enter the code (supporting both single-input and multi-box fields like Greenhouse's 8 `#security-input-*` boxes), "
            f"re-submit, and verify confirmation. Only fail closed (`outcome='blocked'`) if `wait-for-otp` times out or returns an error.\n"
            f"{mode_flag_note}\n"
            f"{submit_instruction}\n\n"
            f"{tier2_steps}\n\n"
            f"--- profile/application_answers.yaml ---\n{application_answers_yaml}\n\n"
            f"--- profile/experience_bank.yaml ---\n{experience_bank_yaml}"
            + (
                f"\n\n--- Candidate Context (Distill Concisely for External Readers) ---\n{candidate_context_block}"
                if candidate_context_block
                else ""
            )
        )

        res = await agent(
            prompt,
            schema=apply_schema,
            role=f"Apply #{jid} {company} ({host})",
            model="inherit",
        )
        return {
            "job_id": jid,
            "company": company,
            "host": host,
            "tier": "custom_replay" if only_custom_needed else "dynamic_headless",
            "outcome": res["outcome"],
            "flow_saved": res["flow_saved"],
            "screenshot_path": res["screenshot_path"],
            "note": res["note"],
        }

    async def run_host_lane(lane):
        log(f"Starting serial host lane `{lane['host']}` ({len(lane['jobs'])} job(s)).")
        return await pipeline(lane["jobs"], apply_one_job)

    async def run_sharded(scope):
        lane_results = await parallel(host_lanes, run_host_lane)
        log("Apply queue total tokens:", tokens_used(scope)["total_tokens"])
        return [item for lane_out in lane_results for item in lane_out]

    outcomes = await with_budget(
        run_sharded,
        max_agents=len(jobs) + 4,
        max_seconds=max_seconds,
    )
    for o in outcomes:
        log(
            f"  job_id={o['job_id']} [{o['tier']}] {o['company']} @ {o['host']} -> "
            f"{o['outcome']} (flow_saved={o['flow_saved']}, {o['note']}) screenshot={o['screenshot_path']}"
        )
