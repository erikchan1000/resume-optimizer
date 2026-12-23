---
name: ats-apply
description: >-
  Two-tier headless ATS application workflow: Tier 1 deterministic static JSON
  flow replay (0 LLM navigation tokens), Tier 2 headless browser inspection and
  auto-encoding into reusable static flows, with strict safety brakes and
  CAPTCHA/missing-field handoffs.
---

# ATS Application Skill (2-Tier Headless Workflow)

## Safety Brakes (Non-Negotiable)
1. **Run serially per host** — NEVER fan out concurrent browser sessions against the same ATS host (different hosts may run concurrently in `workflows/apply_queue.py`, each using its own isolated `.playwright-profiles/<host>/`).
2. **100% Headless Background Execution by Default** — `browser-inspect`, `browser-stage`, and `flow-replay` all default to `headless=True` (`channel="chrome"`, `--headless=new`). NEVER use `/browser` GUI windows or `--headed` unless the user explicitly asks for a manual CAPTCHA/2FA handoff.
3. **Never bypass CAPTCHAs, anti-bot gates, or 2FA walls.** Multi-frame `_detect_blocker` checks the main frame and all child iframes. If a blocker is reported, stop immediately; log it in `side_questions` and mark the job `blocked`.
4. **Never guess `null` profile fields.** Check `profile/application_answers.yaml`. If a required field or `{{...}}` flow variable resolves to `null` / missing, log it via `python3 -m jobswarm ask-question <job_id> --category missing_profile --question "..."` and stop.
5. **Default mode is `stage`:** Fill fields, upload the verified PDF, capture `staged.png`, and STOP before Submit unless the user explicitly passed `--submit` / authorized `auto` mode.

## Procedure

### 1. Pre-flight Check
- Run `python3 -m jobswarm get-job <job_id>` and confirm `status == "verified"` and a `resume_pdf` artifact exists.
- Read `profile/application_answers.yaml` and `profile/experience_bank.yaml`.

### 2. Tier 1 — Static JSON Flow Replay (Fast Path, 0 LLM Nav Tokens)
1. Check available static flows:
   ```bash
   python3 -m jobswarm flow-list
   ```
2. If a flow exists for `<provider>/<company>` (or `<provider>/_default`), run deterministic replay:
   ```bash
   python3 -m jobswarm flow-replay <job_id>
   ```
   *(If the flow declares `custom_questions`, draft concise grounded answers in `<run_dir>/custom_answers.json` and pass `--custom-answers <run_dir>/custom_answers.json`. Add `--submit` ONLY if explicitly authorized.)*
3. Inspect the `flow-replay` JSON output:
   - `outcome == "staged"` or `"submitted"` (`ok == true`): View `<run_dir>/staged.png` (or `confirmation.png`) with `read_file` to verify, and finish.
   - `outcome == "missing_variables"`: Call `python3 -m jobswarm ask-question <job_id> --category missing_profile --question "Flow requires missing variables: ..."` and stop.
   - `outcome == "blocker"`: Stop and report the blocker for human handoff.
   - `flow_found == false` or `drift_detected == true`: Fall through to **Tier 2** below.

### 3. Tier 2 — Headless Dynamic Inspection & Auto-Encode
1. **Inspect the live ATS form headlessly:**
   ```bash
   python3 -m jobswarm browser-inspect <job_id>
   ```
   - Read `<run_dir>/form_spec.json` and view `<run_dir>/form_inspect.png` with `read_file`.
   - If `blocker` is non-null or `ok == false` (e.g., 0 real application fields found), stop and report.
2. **Build `<run_dir>/fills.json`:**
   - Map standard fields (`first_name`, `last_name`, `email`, `phone`, `linkedin`, `github`, `website`, etc.) strictly from `profile/application_answers.yaml`.
   - Include `"frame_url"` whenever a field lives inside an iframe (e.g., Greenhouse `grnhse_iframe`).
   - Use `"action": "combobox"` for React-Select / Ashby / Greenhouse ARIA comboboxes.
   - Map resume file input with `{"selector": "...", "action": "file", "value": "<verified_pdf_path>", "frame_url": "..."}`.
   - Draft concise, truthful answers for open-ended screening questions grounded in `profile/experience_bank.yaml` + `tailored_resume.json`.
   - If any required field maps to `null` or cannot be answered definitively, call `ask-question` and stop.
3. **Stage (or submit if explicitly authorized):**
   ```bash
   python3 -m jobswarm browser-stage <job_id> <run_dir>/fills.json
   ```
   *(Add `--submit --submit-selector "<css>"` ONLY when explicitly authorized.)*
4. **Verify receipt & Auto-Encode Static Flow:**
   - View `<run_dir>/staged.png` via `read_file` to confirm every field filled cleanly and the tailored PDF uploaded.
   - Compile the verified selectors and `{{identity.*}}` / `{{resume_pdf}}` / `{{custom.*}}` template placeholders into an `AtsFlow` JSON (`schema_version: 1`, ending with `stop_before_submit` / `submit`) and save it:
     ```bash
     python3 -m jobswarm flow-save <run_dir>/flow.json
     ```
   - Record any reusable ATS quirk or outcome lesson via `python3 -m jobswarm lesson-add`.
