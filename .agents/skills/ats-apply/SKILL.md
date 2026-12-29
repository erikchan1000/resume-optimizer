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
2. **Zero-Focus Background Execution** — `browser-inspect`, `browser-stage`, and `flow-replay` connect to the Docker headful Chrome (`JOBSWARM_CDP_URL`, Xvfb + noVNC) by default, or launch local headful Chrome parked offscreen when no CDP URL is set. Never use `--headed` GUI windows on macOS unless the user explicitly asks for manual handoff.
3. **Invisible reCAPTCHA is probed; email OTP codes are auto-retrieved; CAPTCHAs/SMS 2FA fail closed.** `jobswarm/captcha.py` calls the page's own `grecaptcha.enterprise.execute()` and treats an issued token as passable. When an ATS asks for an **email verification/security code** (e.g., Greenhouse 8-char code or Ashby/Workday/Lever email OTP), retrieve it via the Gmail Apps Script OTP bridge (`python3 -m jobswarm wait-for-otp` / MCP `jobswarm_wait_for_otp` / Tier-1 `fill_email_otp`) before marking blocked. Any **displayed** CAPTCHA challenge (image grid), interactive CAPTCHA widget, anti-bot wall, SMS/authenticator 2FA, or OTP timeout/error MUST fail closed: log in `side_questions` and mark the job `blocked`.
4. **Never guess `null` profile fields or unprofiled legal disclosures.** Check `profile/application_answers.yaml` and `src/jobswarm/form_rules.py` (`detect_unprofiled_or_legal_blocker`). If a required field or `{{...}}` flow variable resolves to `null` / missing (e.g., `earliest_start_date`, `postal_code`, `passport_country`) or asks about FINRA/OBA, binding arbitration, or government-official relations without explicit profile backing, log it via `python3 -m jobswarm ask-question <job_id> --category missing_profile --question "..."` and stop.
5. **Form-Field Polarity & EEO Rules (`src/jobswarm/form_rules.py`):**
   - **U.S. Citizenship (`work_authorization.us_citizen: true`, `identity.passport_country: "United States"`):** Always select **U.S. Citizen** / **U.S. Person** / **Yes** on U.S. citizenship, ITAR/EAR export-control, FedRAMP, CJIS, and work-authorization status dropdowns (`classify_work_auth_question`, `pick_us_citizen_option`, `pick_work_auth_option`). Never let trailing helper notes (`Please note: Visa holders...`) or parenthetical examples (`(e.g. you have a visa)`) invert U.S. Person or work-authorization prompts to `No`. Still answer `No` on OFAC / sanctioned-country citizenship questions (`sanctioned_country_citizenship`, e.g., Cuba/Iran/North Korea/Syria/Crimea).
   - Check explicit sponsorship intent *before* generic work authorization / employment eligibility — never invert `requires_sponsorship: false` to `Yes` (`classify_work_auth_question`, `pick_sponsorship_option`).
   - Keep `<input type="text">` location matchers separate from boolean rules (`classify_text_location_question`, `is_location_text_prompt`) so city/state text inputs never receive `"Yes"`.
   - Intersect multi-select city/office fields with the job's actual open locations (`select_job_locations`).
   - Map unprofiled demographic questions strictly to explicit decline options (`Prefer not` / `I don't wish to answer` via `pick_eeo_option("unprofiled", ...)`) — never `"Not listed"`, guessed `"No"`, inferred pronouns, or `"I identify as a non-protected veteran"`.
6. **Grounded Custom Essays & Verbatim Receipts (`src/jobswarm/essay_drafter.py`):**
   - Draft open-ended custom answers via grounded LLM generation (`draft_custom_answer`) using PostgreSQL candidate context (`context-show`) + `experience_bank.yaml`, wrapped with `wrap_untrusted`, passing `prior_answers` to avoid duplicate answers across fields, honoring explicit word-count hints, and rejecting internal repo slugs. Fail closed (`EssayDraftError`) on LLM failure — never fall back to generic boilerplate.
   - Every `receipt.json` MUST record `resume_pdf_sha256` and **verbatim** submitted Q&A `value` strings (never length-only placeholders like `textarea_len`).
7. **Strict Confirmation Verification (Ashby):** Never mark an Ashby submission `applied` by matching substrings in `document.body.innerText` / JD copy. Require `verify_ashby_confirmation` (dedicated confirmation container/heading, zero active spinner, zero validation errors, and form/submit button gone).
8. **Default mode is `stage`:** Fill fields, upload the verified PDF, capture `staged.png`, and STOP before Submit unless the user explicitly passed `--submit` / authorized `auto` mode.

## Procedure

### 1. Pre-flight Check
- Run `python3 -m jobswarm get-job <job_id>` and confirm `status == "verified"`, a `resume_pdf` artifact exists, and inspect `candidate_context_block` (or run `python3 -m jobswarm context-show` for full answered discovery prompts and verified achievements).
- Verify Gmail OTP bridge readiness once per session with `python3 -m jobswarm otp-ping` (or MCP `jobswarm_otp_ping`).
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
   *(If the flow declares `custom_questions`, draft prompt-specific grounded answers via `src/jobswarm/essay_drafter.py` — honoring word-count hints and avoiding duplicates across fields — into `<run_dir>/custom_answers.json` and pass `--custom-answers <run_dir>/custom_answers.json`. Add `--submit` ONLY if explicitly authorized.)*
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
   - Draft prompt-specific, external-ready answers for open-ended screening questions via `src/jobswarm/essay_drafter.py` (`draft_custom_answer`), grounded in `profile/experience_bank.yaml`, `candidate_context` (`context-show` / `candidate_context_block`, respecting `truth_caveats`), and `tailored_resume.json`:
     - **Keep answers prompt-specific & tight:** Honor explicit word-count hints (e.g., `200-400 words`); otherwise 2–4 crisp sentences (~55–120 words) for open-ended text boxes and 1–2 sentences for short fields. Pass `prior_answers` so two fields on the same form never receive duplicate boilerplate.
     - **Zero internal jargon:** NEVER include internal repo slugs (`ai-scribe`, `ehr-integration`, `ai-insurance`, `couples-app`), PR/issue numbers, file paths, linter names, or obscure internal counts (LOC counts, raw test counts, file/artboard counts, hours spent).
     - **Use universally legible references & metrics:** Use plain product/company names (e.g., *Chartflow*, *Stackline*, *a solo iOS app*) and easy-to-understand outcomes (e.g., *3-engineer team*, *daily production releases*, *8–10x faster rendering*, *replacing brittle browser automation with direct APIs*).
   - Enforce `src/jobswarm/form_rules.py` on every sponsorship/auth, location, EEO, and legal-disclosure field; if any required field maps to `null` or cannot be answered definitively, call `ask-question` and stop.
3. **Stage (or submit if explicitly authorized):**
   ```bash
   python3 -m jobswarm browser-stage <job_id> <run_dir>/fills.json
   ```
   *(Add `--submit --submit-selector "<css>"` ONLY when explicitly authorized.)*
4. **Verify receipt & Auto-Encode Static Flow:**
   - View `<run_dir>/staged.png` via `read_file` to confirm every field filled cleanly and the tailored PDF uploaded. Verify `receipt.json` contains `resume_pdf_sha256` and **verbatim** Q&A `value` strings (never length-only placeholders), and on Ashby confirm `verify_ashby_confirmation` passed before recording `applied`.
   - Compile the verified selectors and `{{identity.*}}` / `{{resume_pdf}}` / `{{custom.*}}` template placeholders into an `AtsFlow` JSON (`schema_version: 1`, ending with `stop_before_submit` / `submit`) and save it:
     ```bash
     python3 -m jobswarm flow-save <run_dir>/flow.json
     ```
   - Record any reusable ATS quirk or outcome lesson via `python3 -m jobswarm lesson-add`.

### 4. Email Verification / Security Codes (OTP)
- **Pre-flight:** Verify the Gmail Apps Script OTP bridge is reachable and `label_exists == true` via `python3 -m jobswarm otp-ping` (or MCP tool `jobswarm_otp_ping`).
- **On-the-fly retrieval:** Record `since_epoch` (`int(time.time()) - 5`) right **before** clicking Submit / Send Code. When an ATS asks for an email verification/security code (e.g., Greenhouse 8-character security code or Ashby/Workday/Lever 6-digit email OTP), do **NOT** mark it as a blocker immediately — pull the code using either:
  - **CLI:**
    ```bash
    python3 -m jobswarm wait-for-otp --provider <provider> --company <company> --since <epoch>
    ```
  - **MCP tool:** `jobswarm_wait_for_otp(since_epoch=<epoch>, provider="<provider>", company="<company>", timeout_s=60)`
  - **Tier-1 Static Flow:** Encode `"action": "fill_email_otp"` directly in an `AtsFlow` step (supports both single-input OTP fields and multi-box inputs such as Greenhouse's 8 single-character `input[id^='security-input-']` boxes).
- **Submitting the code:** Fill the retrieved `code` into the OTP field(s) (filling each character across the 8 boxes when Greenhouse renders `#security-input-0`..`#security-input-7`), click Submit again, and verify the post-submit confirmation page before recording `applied`.
- **Fail closed on timeout/error:** If `wait-for-otp` times out or returns an error, record the blocker via `python3 -m jobswarm ask-question <job_id> --category blocker --question "..."` and stop.
