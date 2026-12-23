---
name: resume-tailor
description: >-
  Tailor a 1-page resume JSON grounded strictly in profile/experience_bank.yaml
  with bullet source_id receipts, pass deterministic truth and PDF layout gates,
  and perform lean Visual + Semantic-Diff QA on resume_page1.png.
---

# Resume Tailoring & Verification Skill

## Hard Truthfulness Invariants
Every tailored resume MUST pass `python3 -m jobswarm tailor-verify <job_id> <json_path>`:
1. `contact`, `experience[].{company,location,dates,role}`, `projects[].title`, and `education[]` MUST match `profile/experience_bank.yaml` **verbatim**. Duplicate `experience_id` or `project_id` entries are rejected.
2. Every `experience[].tech_stack` and `projects[].tech_stack` MUST be a case-insensitive subset of that exact entry's canonical `tech_stack` in `profile/experience_bank.yaml`.
3. Every bullet in `experience` and `projects` MUST include `source_ids: ["..."]` referencing valid bullet IDs from that exact entry in `profile/experience_bank.yaml`.
4. Every numeric/unit claim in a bullet (`3x`, `3M`, `3%`, `100ms`, `600,000+`, `3-repo`, counts) MUST match the normalized magnitude and unit already present in the cited `source_id`(s). **Zero invented metrics or fabricated technologies.**
5. Every entry in `skills` MUST exist in `profile/experience_bank.yaml` (skills or tech stacks).
6. Rendered PDF MUST be **exact 1 page** (`page_count == 1`).

## Anti-Semantic-Inflation & Noun-Preservation Rules (Mandatory)
- **Zero semantic inflation:** NEVER inject ungrounded qualifier or buzzword claims such as `"strict"`, `"AI"`, `"agentic"`, `"distributed workloads"`, `"cross-team"`, `"enterprise-scale"`, `"real-time"`, or `"mission-critical"` unless that exact concept/claim is explicitly present in the cited `source_id` bullet in `profile/experience_bank.yaml`.
- **Never strip concrete technical nouns when `vertical_fill_pct < 88%`:** Preserve specific, high-signal technical nouns from canonical bullets (`PostgreSQL`, `RLS`, `Cloud KMS CMEK`, `Temporal`, `gRPC`, `CEL`, `XState`, `Playwright`, `Wav2Vec`, `BERT`, `Next.js`, `transactional outbox`, `claim-check codec`). Only trim filler phrasing when resolving `page_count > 1` overflow or an explicit `orphan_lines` wrap.

## Procedure

1. **Gather inputs (zero redundant reads in workflow mode):**
   - In `workflows/tailor_batch.py`, `profile/experience_bank.yaml`, the `TailoredResume` JSON skeleton, and the boilerplate-stripped `jd_untrusted` + `lessons_block` are already pre-injected in the prompt—do **not** re-read those files or re-run `get-job`.
   - In standalone mode, run `python3 -m jobswarm get-job <job_id> --compact` and read `profile/experience_bank.yaml`.
2. **Draft `tailored_resume.json`** in `<run_dir>/tailored_resume.json` matching the `TailoredResume` schema:
   - Reorder bullets within each role to lead with the highest-relevance work for the target JD.
   - Mirror legitimate JD terminology ONLY where truthfully supported by the cited `source_id`.
   - Keep bullets crisp (ideally 120–195 chars) so the resume lands at **85%–95% vertical fill** on 1 page with zero orphan lines.
   - Reorder `skills` categories/items to surface the JD's primary stack first.
   - Populate `summary_angle`, `matched_keywords`, and `missing_keywords`.
3. **Run the deterministic truth + layout gate:**
   ```bash
   python3 -m jobswarm tailor-verify <job_id> <run_dir>/tailored_resume.json
   ```
   - Exit code `2` = truth-receipt error (ungrounded metric/unit, invalid `source_id`, unverified `tech_stack`, duplicate ID, altered immutable field, or unverified skill). Fix the JSON honestly—never invent facts or loosen the gate.
   - Exit code `3` = layout overflow (`page_count != 1`). Tighten filler prose and re-run.
   - Inspect deterministic `layout.vertical_fill_pct`, `layout.orphan_lines`, `layout.warnings`, and `semantic_diff` first—the `flash` tailor worker does **not** need to call `read_file` on `resume_page1.png`.
4. **Lean Visual + Semantic-Diff QA Critic Pass:**
   - Pass the deterministic `semantic_diff` table, `vertical_fill_pct`, `orphan_lines`, and `<run_dir>/resume_page1.png` (`ImageOptions={"MediaResolution": "medium"}`) to ONE lean QA pass.
   - Verify balanced margins, zero clipped text, zero orphan wraps, zero semantic inflation in `added_words`, and zero unnecessary noun stripping in `dropped_words`.
   - If revision is required, apply fixes, re-run `tailor-verify`, and re-run QA on the revised PDF so `qa_approved` reflects the final rendered output.
