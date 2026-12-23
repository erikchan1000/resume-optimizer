# JobSwarm

**Autonomous job discovery, grounded resume tailoring, and ATS application staging with `agy` as the brain.**

Inspired by [ARTEX](https://github.com/BaaRai/ARTEX)'s multi-agent architecture—rebuilt from scratch as a clean agentic system ("agentic brain, deterministic hands") where Antigravity (`agy`) orchestrates reasoning, tailoring, and browser decisions while thin Python tools enforce state, receipts, and safety brakes.

## Architecture

| ARTEX Pattern | JobSwarm Equivalent | Implementation |
| --- | --- | --- |
| **Dual-Graph Store** | Target Graph (`companies`, `jobs`) + Application Graph (`applications`, `events`, `artifacts`, `side_questions`, `lessons`) | `src/jobswarm/db.py` (`data/jobswarm.db`) |
| **Findings with Receipts** | Bullet `source_id` truth receipts + SHA-256 PDF/PNG/receipt artifacts | `src/jobswarm/verify.py`, `src/jobswarm/render.py` |
| **Scope & Intercept Brakes** | Deterministic blocklist/title/location/cooldown gate + `stage`-by-default submit brake + daily cap | `src/jobswarm/scope.py`, `src/jobswarm/browser.py` |
| **Untrusted Boundary (ADR-001)** | Cryptographic nonce markers around scraped JDs, ATS pages, and injected lessons | `src/jobswarm/untrusted.py` |
| **Egress Noise Governor** | SQLite-backed per-host request spacing and hourly cap | `src/jobswarm/egress.py` |
| **Side Questions** | Human-in-the-loop queue for `null` profile answers, CAPTCHAs, or 2FA walls | `jobswarm ask-question` / `questions` / `answer-question` |
| **RSI Loop B Lessons** | Evidence-gated cross-run lessons (`cue`, `action`, `evidence_ref`, owner-adopted) | `jobswarm lesson-add` / `lesson-list` / `lesson-status` |

## Directory Layout

- `AGENTS.md` — Operating doctrine and safety invariants loaded by `agy`.
- `profile/` — Your canonical source of truth:
  - `experience_bank.yaml` — Verified roles, projects, skills, education, and bullet `id`s.
  - `application_answers.yaml` — Deterministic ATS form answers (`null` fields trigger a side-question instead of guessing).
  - `targeting.yaml` — Target titles, locations, blocklist, priority companies, score threshold, and rate/daily caps.
  - `boards.yaml` — Seed Greenhouse, Lever, and Ashby job boards.
- `src/jobswarm/` — Deterministic Python CLI (`python3 -m jobswarm ...`).
- `.agents/skills/` — Progressive-disclosure Antigravity skills (`job-discover`, `job-triage`, `resume-tailor`, `ats-apply`, `job-swarm`).
- `workflows/` — Ready-to-run `agy` `run_workflow` scripts (`discover_and_triage.py`, `tailor_batch.py`, `apply_queue.py`).
- `runs/<job_slug>/` — Per-application artifacts (`tailored_resume.json`, `Erik_Chan_Resume.pdf`, `resume_page1.png`, `form_spec.json`, `staged.png`, `receipt.json`).

## Quick Start

1. Install editable package into your Python environment:
   ```bash
   pip install -e ".[dev]"
   ```
2. Validate profile & initialize SQLite ledger:
   ```bash
   python3 -m jobswarm init
   python3 -m jobswarm profile-check
   ```
3. Fill the remaining `null` fields in `profile/application_answers.yaml` (e.g. `work_authorization`, `postal_code`, `eeo_voluntary`) before running live ATS staging.
4. Run tests:
   ```bash
   pytest
   ```
5. Ask `agy` to run the pipeline (e.g. *"Run discover & triage on Stripe and Ramp, then tailor resumes for the top 3 matches"* or *"Stage an application for job 12"*).
