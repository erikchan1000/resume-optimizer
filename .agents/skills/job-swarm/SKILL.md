---
name: job-swarm
description: >-
  End-to-end orchestrator playbook for running the JobSwarm multi-agent system
  using agy `run_workflow` pipelines (batched parallel triage, lean parallel
  tailoring, and host-sharded simultaneous headless ATS applying with static
  flow caching) or interactive `/swarm` sessions.
---

# JobSwarm Orchestrator Playbook

## Architecture Summary (ARTEX-Inspired)
- **Brain:** Antigravity (`agy`) via `run_workflow` (default for batch pipelines) or `/swarm` (when live peer-to-peer collaboration is requested).
- **Hands:** `python3 -m jobswarm ...` deterministic CLI backed by concurrency-hardened dual-graph SQLite (`data/jobswarm.db`, WAL mode, `busy_timeout=15000`, `BEGIN IMMEDIATE` atomic transactions for `record_host_hit` and `save_triage_batch`).
- **Parallelism & Token-Efficiency Split:**
  - **Stage 1 — Batched Parallel Triage (`workflows/discover_and_triage.py`):** Pre-loads `experience_bank.yaml`, `targeting.yaml`, and boilerplate-stripped compact JDs (`<= 5,500` chars) once; chunks `discovered` jobs into batches of `batch_size=6` across parallel `flash` workers with **zero** worker tool calls; persists verdicts atomically via `triage-batch`.
  - **Stage 2 — Lean Parallel Tailoring (`workflows/tailor_batch.py`):** Fans out 1 `flash` tailor worker per `triaged` job with pre-injected `experience_bank.yaml`, `TailoredResume` skeleton, and compact JD; relies on deterministic `tailor-verify` (`vertical_fill_pct`, `orphan_lines`, `semantic_diff`) without redundant PNG reads in the tailor worker; runs ONE lean Visual + Semantic-Diff QA pass (`MediaResolution: "medium"`) with mandatory re-QA if Turn-2 revision runs.
  - **Stage 3 — Host-Sharded Simultaneous Multi-Host Applying (`workflows/apply_queue.py`):** Groups `verified` jobs by ATS host (`extract_host(apply_url or url)`); runs **distinct ATS hosts concurrently** via `parallel` while keeping jobs on the **same host strictly serial** via `pipeline` (isolated `.playwright-profiles/<host>/`, 100% headless background Chrome `--headless=new` with zero macOS focus stealing). Each job runs a 2-tier dynamic-to-static loop:
    - **Tier 1 (0 LLM nav tokens):** `python3 -m jobswarm flow-replay <job_id>` replays a cached static JSON flow deterministically.
    - **Tier 2 (headless fallback + auto-encode):** Only spawned on `no_flow`, `drift_detected`, or `needs_custom_answers` — runs headless `browser-inspect` / `browser-stage`, drafts grounded custom answers if needed, and compiles a parameterized reusable static flow via `flow-save` for future runs.

## Standard Run Sequence

1. **Check status & profile readiness:**
   ```bash
   python3 -m jobswarm init
   python3 -m jobswarm profile-check
   python3 -m jobswarm context-show
   python3 -m jobswarm otp-ping
   python3 -m jobswarm status
   ```
   If `unset_application_answers` has required fields (like `work_authorization.*`), alert the user before Stage 3 (Stages 1–2 can still run!). Inject `candidate_context` (answered discovery prompts + verified achievements with `truth_caveats`) before drafting custom screening answers in Stage 3, and ALWAYS distill answers concisely for an external audience (2–4 crisp sentences, plain product names and easy-to-understand metrics—never leaking internal repo slugs, PR numbers, file paths, or obscure LOC/test counts). If targeting filters were tightened, run `python3 -m jobswarm rescope` first.

2. **Stage 1 — Discover & Batched Parallel Triage:**
   - Run `workflows/discover_and_triage.py` via `run_workflow` (Args: `run_discover=true`, `limit=24`, `batch_size=6`, `max_jd_chars=5500`).
   - Discovery applies the word-boundary Scope Gate and extracts direct `apply_url`s (Ashby `/application`, Greenhouse direct board URLs, plus Rippling/Workable/SmartRecruiters).
   - Batched `flash` workers score 6 jobs per call with strict `<= 6.5` hard-caps on 5+ yr primary stack gaps and `>= 2x` YoE gaps, persisted atomically via `triage-batch`.

3. **Stage 2 — Lean Parallel Tailor, Truth Gate & Visual/Semantic-Diff QA:**
   - Run `workflows/tailor_batch.py` via `run_workflow` over `triaged` jobs.
   - Each job runs: Tailor (`flash`, pre-injected context) → deterministic `tailor-verify` (truth + unit-aware metrics + `tech_stack` subset + 1-page PDF `vertical_fill_pct`/`orphan_lines` + `semantic_diff`) → Lean Visual & Semantic-Diff QA Critic (`inherit`, medium-res PNG) → Turn-2 revision + re-QA if needed.

4. **Stage 3 — Host-Sharded Headless Stage / Apply + Static Flow Caching:**
   - Run `workflows/apply_queue.py` via `run_workflow` (default `submit=false`, `headed=false` so every application runs silently in the background, stops safely at `staged.png`, and never steals focus).
   - Distinct ATS hosts run simultaneously; same-host jobs stay serial and rate-paced.
   - **Email OTP auto-retrieval:** When submitting (`submit=true`), Greenhouse/Ashby/Workday/Lever email verification codes are retrieved automatically via `python3 -m jobswarm wait-for-otp` (or MCP `jobswarm_wait_for_otp` / Tier-1 `fill_email_otp` step) instead of stopping at `blocked`; only OTP timeouts/errors, displayed CAPTCHAs, and SMS/app 2FA fail closed.
   - Review any open `side_questions` (unset profile fields, CAPTCHA/anti-bot blockers, or custom questions) via `python3 -m jobswarm questions`.

5. **Post-Run — Lessons (ARTEX Loop B):**
   - After real interview/rejection/ATS outcomes arrive, record evidence-gated lessons via `python3 -m jobswarm lesson-add` and promote verified ones with `lesson-status <id> --status adopted`.
