# JobSwarm

**An ARTEX-inspired autonomous job-search, grounded resume-tailoring, and ATS application system with Antigravity (`agy`) as the brain, local Docker PostgreSQL as the dual-graph ledger, a local MCP server for any chat session, and a Next.js control dashboard.**

---

## Architecture Overview

| Layer | Responsibility | Key Files |
| --- | --- | --- |
| **PostgreSQL Dual-Graph Ledger** | Multi-key deduplication (`provider+external_id`, canonical URL, apply URL, `company+title`), application lifecycle, immutable events, SHA-256 artifacts, side questions, Loop B lessons, dynamic `job_boards`, dynamic `targeting_filters`, and `candidate_context` | `docker-compose.yml`, `db/schema.sql`, `src/jobswarm/db.py`, `src/jobswarm/dedupe.py` |
| **Deterministic Toolbelt (`jobswarm`)** | ATS board fetchers (Greenhouse, Lever, Ashby, Rippling, Workable, SmartRecruiters, Custom HTML), word-boundary Scope Gate, truth-receipt + unit-aware verifier, 1-page Chrome PDF renderer, multi-frame CDP/Playwright inspector & static JSON action flow engine, resume auto-distiller | `src/jobswarm/*.py`, `flows/*/*.json` |
| **Isolated Headful Browser (`jobswarm-browser`)** | Dockerized headful Google Chrome running inside Linux `Xvfb` (`1280×900`) + `openbox`, exposed over local CDP (`127.0.0.1:9224`) for zero macOS focus stealing and `noVNC` (`http://localhost:6080`) for on-demand live viewing | `docker-compose.yml`, `docker/browser/Dockerfile`, `docker/browser/entrypoint.sh`, `src/jobswarm/browser.py` |
| **MCP Server (Any LLM Session)** | Zero-dependency JSON-RPC 2.0 stdio MCP server exposing 18 typed tools, 4 resources, and 2 onboarding/swarm prompts | `src/jobswarm/mcp_server.py`, `.agents/plugins/jobswarm/`, `docs/mcp.md` |
| **`agy` Brain Layer** | Progressive-disclosure skills + token-optimized parallel `run_workflow` DAG pipelines (batched triage, zero-tool pure-JSON tailoring, host-sharded headless apply) | `AGENTS.md`, `.agents/skills/*/SKILL.md`, `workflows/*.py` |
| **Next.js 15 Dashboard (`web/`)** | Linear/Attio/folk-inspired local UI over live Docker Postgres: Applications + Split Resume Inspector, Dedupe URL/ID Lookup, Job Boards, Live Filters & Auto-Distill, Profile Discovery & Achievements, Questions Inbox, Static Flows & Lessons | `web/src/app/**`, `web/src/components/**` |

---

## Quick Start

### 1. Start Local Docker PostgreSQL & Isolated Headful Browser (Xvfb + noVNC)
```bash
cp .env.example .env
docker compose up -d
```
- **PostgreSQL:** `127.0.0.1:5432` (`jobswarm` + `jobswarm_test`).
- **Headful Browser (`jobswarm-browser`):** Runs true headful Google Chrome inside an in-memory Linux `Xvfb` display exposed over CDP (`JOBSWARM_CDP_URL=http://127.0.0.1:9224`) so macOS windows never pop over your screen or steal focus. Open **http://localhost:6080/vnc.html?autoconnect=true&resize=scale** (or click **Live browser** in the dashboard sidebar) whenever you want to watch or manually interact with a session. Pass `--cdp-url local` (or set `JOBSWARM_CDP_URL=local`) to use local macOS Chrome instead.

### 2. Install Python Toolbelt & Initialize Schema + Seed Data
```bash
pip install --no-build-isolation --no-deps -e .
python3 -m jobswarm init
```
`init` applies `db/schema.sql`, seeds your 30 verified ATS boards from `profile/boards.yaml`, seeds the active Senior-only filter from `profile/targeting.yaml`, and seeds your 12 Personal Discovery rubric prompts + verified achievements from `profile/candidate_context.yaml`.

### 3. Launch the Next.js Swarm Dashboard
```bash
cd web
npm install
npm run build
npx next start -p 3030   # or: npm run dev -- -p 3030
```
Open **http://localhost:3030**.

---

## Using the System

### A. Personal Discovery Onboarding (Two Ways)
To let the swarm answer custom ATS questions (*"What makes you stand out?"*, *"Describe a hard architecture tradeoff"*, etc.) in your voice—grounded in verified stories with zero fabrication:

1. **In the Web Dashboard:** Open **http://localhost:3030 → Profile**
   - **Discovery tab:** Answer the 12 rubric questions (expand **Evidence** on any question for factual repo hooks) and click **Save answers**.
   - **Achievements tab:** Inspect or add verified engineering stories with impact metrics and truth caveats.
   - **External-ready synthesis:** When agents draft custom ATS screening answers, `EXTERNAL_ATS_ANSWER_GUIDELINES` automatically distills your context into concise 2–4 sentence external responses using plain product names and legible metrics (never leaking internal repo slugs, PR numbers, file paths, or raw LOC/test counts).
2. **Interactively in Any Chat Session (via MCP):**
   - Start a session with the `jobswarm` MCP server enabled and say: *"Run the `onboard_profile` onboarding interview with me."*
   - The agent calls `jobswarm_onboarding_next` to step through unanswered questions 1–3 at a time, saves your replies via `jobswarm_answer_context_prompt`, and records any extra stories via `jobswarm_add_achievement`.

### B. Connecting the JobSwarm MCP Server
The repo includes an Antigravity workspace plugin at `.agents/plugins/jobswarm/mcp_config.json`. To make the 18 JobSwarm MCP tools available globally in **every** `agy` (or Claude/Cursor) session, add this to `~/.gemini/config/mcp_config.json`:

```json
{
  "mcpServers": {
    "jobswarm": {
      "command": "python3",
      "args": ["-m", "jobswarm.mcp_server"],
      "env": {
        "DATABASE_URL": "postgresql://jobswarm:jobswarm@127.0.0.1:5432/jobswarm"
      }
    }
  }
}
```
See [docs/mcp.md](docs/mcp.md) for the full 18-tool, 4-resource, and 2-prompt reference.

### C. Onboarding New Job Boards & Managing Live Filters
- **Add any board URL** in the dashboard (**Job boards**) or via CLI/MCP:
  ```bash
  python3 -m jobswarm board-add --url "https://jobs.ashbyhq.com/temporal"
  python3 -m jobswarm discover --company Temporal
  ```
- **Edit live swarm filters** in the dashboard (**Filters**) or auto-distill from your resume + a sample role:
  ```bash
  python3 -m jobswarm distill-profile --seed-role "Senior Backend Engineer, Go, distributed systems" --save
  python3 -m jobswarm rescope
  ```
- **Check duplicates by URL, ATS ID, or company+title:**
  ```bash
  python3 -m jobswarm check-dedupe --url "https://jobs.ashbyhq.com/temporal/..."
  ```

### D. Running the Multi-Agent Swarm (`run_workflow` or via MCP)
In any `agy` session, ask the agent to run a wave—or call `jobswarm_prepare_swarm_run(stage="triage"|"tailor"|"apply"|"full", limit=40)` via MCP to get the exact `run_workflow` payload:
1. **Stage 1 — Parallel Batched Triage (`workflows/discover_and_triage.py`):** Batches 6–8 boilerplate-stripped JDs per `flash` worker (~6k tokens/job) and saves verdicts atomically to Postgres.
2. **Stage 2 — Parallel Zero-Tool Tailoring (`workflows/tailor_batch.py`):** Produces grounded `TailoredResume` JSONs citing `source_ids` from `profile/experience_bank.yaml`, enforces deterministic truth/tech-stack/unit-number checks + exact 1-page Chrome PDF rendering (`85–95%` vertical fill, `0` orphans), and runs lean Visual/Semantic-Diff QA.
3. **Stage 3 — Host-Sharded Browser Staging (`workflows/apply_queue.py`):** Shards verified jobs across distinct ATS hosts in parallel while keeping same-host traffic serial, replays cached static JSON flows (`flows/<provider>/_default.json`) at **0 LLM nav tokens**, connects through the isolated Docker headful browser (`JOBSWARM_CDP_URL`), and fails closed on CAPTCHAs/anti-bot gates or `null` fields in `profile/application_answers.yaml` into the **Questions** inbox for human completion.

### E. Isolated Headful Browser (Zero macOS Focus Stealing + Live noVNC Viewer)
Launching headful Chrome directly on macOS causes macOS WindowServer to activate the window and pop over your active screen. JobSwarm solves this by running true headful Google Chrome (not Playwright's Chromium build, which reCAPTCHA escalates to an image challenge) inside a dedicated Docker container (`jobswarm-browser`):

- **How it works:**
  - `Xvfb` renders a real `1280×900×24` virtual X11 display (`DISPLAY=:99`) managed by `openbox`—completely isolated from your macOS desktop so windows never steal cursor or keyboard focus.
  - Google Chrome binds `--remote-debugging-port=9224` inside the container, bridged via `socat` to **`127.0.0.1:9224`** (`JOBSWARM_CDP_URL=http://127.0.0.1:9224`) so `ws://127.0.0.1:9224/devtools/browser/...` works directly from macOS with zero port-rewriting hacks.
  - `browser-inspect`, `browser-stage`, and `flow-replay` connect via `connect_over_cdp`, open a fresh tab per job (closing it cleanly on exit while keeping the persistent profile volume alive), and stream tailored PDF resume bytes directly over CDP (`set_input_file_for_session`) so file uploads work seamlessly across host/container boundaries.
  - **Fail-closed on unreachable container:** If `JOBSWARM_CDP_URL` is configured and `jobswarm-browser` is stopped, commands raise a clear error instead of silently popping a local macOS Chrome window.
- **Live viewing & manual handoff (`noVNC`):**
  - Open **http://localhost:6080/vnc.html?autoconnect=true&resize=scale**—or click **Live browser** at the bottom of the dashboard sidebar—whenever you want to watch a run live or manually interact with a page.
- **Useful commands & overrides:**
  ```bash
  # Start or rebuild just the browser container
  docker compose up -d --build browser

  # Check CDP and noVNC health
  curl -s http://127.0.0.1:9224/json/version
  curl -sI http://127.0.0.1:6080/vnc.html

  # Override per command or fall back to local macOS Chrome explicitly
  python3 -m jobswarm browser-inspect 328 --cdp-url http://127.0.0.1:9224
  python3 -m jobswarm browser-inspect 328 --cdp-url local
  ```

---

## Development & Tests

```bash
# Run full Python + Postgres + MCP test suite (uses jobswarm_test DB)
pytest -v

# Build Next.js dashboard
cd web && npm run build
```

## Key Safety Invariants
- **Zero Fabrication:** Every tailored bullet must cite valid `source_id`(s) in `profile/experience_bank.yaml`; employer names, dates, titles, tech stacks, and numeric claims with units are checked deterministically before any PDF is verified.
- **No Guessing on `null` Profile Fields:** Missing values in `profile/application_answers.yaml` halt and create a ticket in **Questions**.
- **CAPTCHA Gate Handling (`src/jobswarm/captcha.py`):** Invisible reCAPTCHA (Enterprise/v3 embedded on ATS forms like Ashby) is not a blocker if the real headful Chrome issues a token from `grecaptcha.execute()`. Any **visible** image challenge, interactive CAPTCHA widget, anti-bot wall, or 2FA stops fail-closed and hands off for human completion in the live noVNC browser. In Docker, real Google Chrome is preferred over Playwright's bundled Chromium, and CDP sessions must not call `Emulation.setDeviceMetricsOverride` (`set_viewport_size`).
- **Untrusted Input Boundary:** All scraped JDs, ATS pages, and injected lessons are wrapped in per-call cryptographic nonce envelopes (`<<<UNTRUSTED_*_DATA nonce=...>>>`).
