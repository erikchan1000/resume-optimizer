---
name: profile-onboard
description: >-
  Onboard and maintain canonical candidate context in PostgreSQL and ATS
  eligibility/legal defaults in profile/application_answers.yaml: confirm work
  authorization, sponsorship, passport country, non-compete, and arbitration
  preferences, answer the 12 personal-discovery rubric prompts, add/update
  verified engineering achievements with truth caveats, harden Senior-only
  targeting filters, and re-scope existing job queues with `rescope`.
---

# Candidate Context Onboarding & Filter Rescoping Skill

## Goal
Give tailoring and ATS screening-question agents grounded, high-signal candidate stories, positioning, verified engineering achievements, and explicit work-authorization/legal disclosure defaults—while preserving strict truth caveats, fail-closed safety brakes, and Senior-only IC filtering.

## Canonical Sources
- `profile/application_answers.yaml` — Deterministic ATS form profile covering identity (including `passport_country`), `work_authorization` (`us_citizen`, `authorized_in_us`, `requires_sponsorship`, `willing_to_relocate`), compensation, voluntary EEO, and `legal` disclosures (`non_compete`, `arbitration_agreement`, optional `finra_oba`, `government_official`).
- `profile/candidate_context.yaml` — Canonical seed for 12 personal-discovery rubric prompts (`candidate_context_prompts`) and 8 verified engineering achievements (`candidate_achievements`).
- `profile/targeting.yaml` — Senior-only baseline Scope Gate rules (`staff`, `principal`, `distinguished`, `fellow`, `senior staff`, `sr. staff` excluded by default).

## Procedure

### 1. Seed & Inspect Onboarding State
```bash
python3 -m jobswarm init
python3 -m jobswarm profile-check
python3 -m jobswarm context-show
```
- `init` idempotently seeds `candidate_context_prompts` and `candidate_achievements` from `profile/candidate_context.yaml` **without clobbering any existing non-empty prompt answers** in PostgreSQL.
- `profile-check` reports `missing_onboarding_answers` (any unset `work_authorization.*`, `identity.passport_country`, `legal.non_compete`, or `legal.arbitration_agreement` fields).
- `context-show` reports `answered_count`, `total_prompts`, `prompts`, and `achievements`.

### 2. Confirm Work Authorization, Sponsorship, Passport Country & Legal Disclosures
Before running live ATS submissions, interview the candidate on every item in `missing_onboarding_answers` (or via MCP `jobswarm_onboarding_next`) and persist explicit values with `profile-set` (or MCP `jobswarm_set_application_answers`):
```bash
python3 -m jobswarm profile-set \
  --field work_authorization.us_citizen=true \
  --field work_authorization.authorized_in_us=true \
  --field work_authorization.requires_sponsorship=false \
  --field work_authorization.willing_to_relocate=true \
  --field identity.passport_country="United States" \
  --field legal.non_compete=false \
  --field legal.arbitration_agreement=true
```
- **Never guess** any `null` field. Leave `legal.finra_oba` and `legal.government_official` set to `null` unless the candidate explicitly sets them (leaving them `null` keeps those disclosures fail-closed for case-by-case review).

### 3. Answer Discovery Prompts in the Candidate's Own Voice
Interview the candidate on unanswered prompts (check `evidence_hints` and `rubric_guidance` from `context-show` / `jobswarm_onboarding_next`) and save each answer:
```bash
python3 -m jobswarm context-answer standout_edge \
  --answer "..."
```
Never fabricate answers—if the candidate hasn't provided an answer for a prompt, leave it blank until they reply. Keep saved discovery answers concise and external-ready (2–3 crisp sentences, plain product/company names, and universally legible metrics—no internal repo slugs, PR numbers, file paths, or raw LOC/test counts); store deeper technical details and `truth_caveats` in `candidate_achievements` as background context for agents to summarize rather than paste verbatim.

### 4. Add or Update Verified Achievements
Record new project/work achievements (always include `truth_caveats` when scope, team attribution, or production rollout status has nuances):
```bash
python3 -m jobswarm context-achievement-add \
  --slug "my-achievement" \
  --title "Achievement Title" \
  --project "Company or Project" \
  --category "Distributed Systems" \
  --summary "Concise summary of what was shipped." \
  --impact "Verified scale/metrics." \
  --truth-caveats "Exact scope, team split, or rollout caveats."
```

### 5. Re-Evaluate Scope Gate After Filter Updates
Whenever `targeting_filters` or `profile/targeting.yaml` changes (for example after hardening Senior-only exclusions or running `distill-profile --save`), re-score queued jobs immediately:
```bash
python3 -m jobswarm rescope
```
Pass `--include-triaged` to also move previously `triaged` jobs that no longer pass Scope Gate (such as Staff/Principal roles) into `scoped_out` while leaving `verified`, `staged`, `applied`, and `blocked` applications untouched.
