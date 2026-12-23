---
name: job-discover
description: >-
  Discover and ingest job postings from ATS boards (Greenhouse, Lever, Ashby) or
  individual URLs into the JobSwarm dual-graph SQLite ledger, applying the
  deterministic Scope Gate before spending LLM tokens.
---

# Job Discovery Skill

## Goal
Populate the Target Graph (`companies`, `jobs`) with fresh, deduplicated, scope-checked postings.

## Procedure

1. **Check system & profile readiness:**
   ```bash
   python3 -m jobswarm init
   ```
2. **Ingest configured ATS boards (`profile/boards.yaml`):**
   - All boards:
     ```bash
     python3 -m jobswarm discover
     ```
   - Single company from `boards.yaml`:
     ```bash
     python3 -m jobswarm discover --company Stripe
     ```
   - Ad-hoc board without editing `boards.yaml`:
     ```bash
     python3 -m jobswarm discover --company Cursor --provider ashby --slug cursor
     ```
3. **Or ingest an individual job URL or saved JD file:**
   ```bash
   python3 -m jobswarm add-job \
     --company "Kalshi" \
     --title "Software Engineer" \
     --location "New York / Remote" \
     --url "https://jobs.lever.co/kalshi/..."
   ```
4. **Inspect newly discovered in-scope jobs:**
   ```bash
   python3 -m jobswarm list --status discovered --limit 50
   ```

## Guardrails
- `discover` enforces `profile/targeting.yaml` deterministically (blocklist, title keywords, location/remote rules, reapply cooldown) and respects per-host pacing (`egress.py`).
- Out-of-scope jobs are saved as `scoped_out` so they are never re-processed or triaged.
- Never scrape login-walled sites aggressively; prefer official ATS JSON endpoints (`greenhouse`, `lever`, `ashby`) or user-provided URLs.
