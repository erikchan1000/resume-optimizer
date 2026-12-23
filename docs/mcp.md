# JobSwarm Local MCP Server

JobSwarm includes a zero-external-SDK, pure-Python stdio JSON-RPC 2.0 MCP server (`src/jobswarm/mcp_server.py`) supporting MCP protocol versions `2025-03-26` and `2024-11-05`.

Any Antigravity (`agy`), Claude Desktop, or Cursor session can inspect status, manage ATS boards, update PostgreSQL targeting filters, answer onboarding prompts, verify tailored resumes, and launch `run_workflow` swarms through typed MCP tools and resources without memorizing CLI flags.

---

## 1. Workspace Plugin Auto-Discovery (Antigravity)

This repository ships an Antigravity workspace plugin bundle at:

- `.agents/plugins/jobswarm/plugin.json`
- `.agents/plugins/jobswarm/mcp_config.json`

When opening `/Users/erikchan/Documents/code/resume-opt` in `agy`, the `jobswarm` MCP server is discovered automatically and runs:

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

Ensure the package is installed editable in your `python3` environment once:

```bash
pip install -e .
```

---

## 2. Global Setup (`~/.gemini/config/mcp_config.json`)

To make JobSwarm tools available in **every** `agy` session (regardless of current working directory), add `jobswarm` to `~/.gemini/config/mcp_config.json`:

```json
{
  "mcpServers": {
    "jobswarm": {
      "command": "python3",
      "args": ["-m", "jobswarm.mcp_server"],
      "env": {
        "DATABASE_URL": "postgresql://jobswarm:jobswarm@127.0.0.1:5432/jobswarm",
        "PYTHONPATH": "/Users/erikchan/Documents/code/resume-opt/src"
      }
    }
  }
}
```

*(Setting `PYTHONPATH` ensures `python3 -m jobswarm.mcp_server` resolves cleanly even if launched from outside the repository or in a Python environment without an editable install.)*

---

## 3. Exposed Tools (16)

| Tool | Purpose |
| :--- | :--- |
| `jobswarm_status` | Pipeline counts by status, open side questions, onboarding completion, and daily submit budget. |
| `jobswarm_list_boards` | List configured ATS boards in PostgreSQL (`enabled_only`). |
| `jobswarm_add_board` | Register/update any ATS or careers URL (`board_url`, optional `company`, `provider`, `slug`). |
| `jobswarm_discover` | Run ATS discovery across all enabled boards or a single `company`; returns stats + `in_scope_job_ids`. |
| `jobswarm_rescope` | Re-evaluate Scope Gate across existing DB jobs after filter changes (`include_triaged`). |
| `jobswarm_check_dedupe` | Multi-key dedupe lookup by `url`, `provider`+`external_id`, or `company`+`title`. |
| `jobswarm_list_jobs` | Query PostgreSQL job ledger (`status`, `company`, `limit`). |
| `jobswarm_get_job` | Fetch compact or full job bundle with nonce-framed untrusted JD, lessons, and candidate context. |
| `jobswarm_save_triage_batch` | Atomically persist an array of triage verdicts (`verdicts`, `actor`). |
| `jobswarm_verify_resume` | Validate tailored resume JSON vs `experience_bank.yaml`, render 1-page PDF+PNG, register SHA-256 artifacts. |
| `jobswarm_get_filters` | Fetch active PostgreSQL targeting filters (or `targeting.yaml` fallback). |
| `jobswarm_update_filters` | Update active PostgreSQL targeting filters and optionally `rescope=true`. |
| `jobswarm_distill_filters` | Auto-distill filters from `experience_bank.yaml` + optional `seed_role_text` (`save`). |
| `jobswarm_get_candidate_context` | Fetch the 12 personal discovery prompts and verified achievements bank. |
| `jobswarm_answer_context_prompt` | Save an answer to a discovery prompt (`prompt_key`, `answer`). |
| `jobswarm_prepare_swarm_run` | Query eligible `job_ids`, check blockers/onboarding, and return ready `run_workflow` `ScriptPath` + `Args`. |

---

## 4. Resources (4) & Prompts (2)

### Resources (`resources/list`, `resources/read`)

- `jobswarm://profile/experience-bank` (`text/yaml`) — canonical `profile/experience_bank.yaml`
- `jobswarm://profile/candidate-context` (`application/json`) — discovery prompts + verified achievements
- `jobswarm://filters/active` (`application/json`) — active PostgreSQL targeting filters
- `jobswarm://status` (`application/json`) — dual-graph pipeline status & onboarding summary

### Prompts (`prompts/list`, `prompts/get`)

- `swarm_discover_and_tailor` — guided discovery -> batched parallel triage -> parallel resume tailoring
- `onboard_profile` — interactive onboarding for discovery prompts, filter distillation, and board setup

---

## 5. Smoke Test

Verify cold boot and JSON-RPC handshake directly over stdio:

```bash
printf '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-03-26","capabilities":{},"clientInfo":{"name":"smoke","version":"1.0"}}}\n{"jsonrpc":"2.0","id":2,"method":"tools/list"}\n' | python3 -m jobswarm.mcp_server
```
