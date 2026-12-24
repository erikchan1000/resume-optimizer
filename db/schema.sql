-- JobSwarm Dual-Graph PostgreSQL Schema
-- Follows Postgres best practices:
--   - bigint generated always as identity primary keys
--   - text, timestamptz, boolean, numeric(4,1), jsonb
--   - partial unique indexes for multi-key deduplication (provider+external_id,
--     canonical_url_hash, canonical_apply_url_hash) + company_title_key lookup
--   - partial indexes on hot filtered queries (open questions, active applications)

-- ============================================================================
-- TARGET GRAPH: what exists (deduplicated by ID, URL, apply_url, company+title)
-- ============================================================================

CREATE TABLE IF NOT EXISTS companies (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL,
    slug text NOT NULL UNIQUE,
    ats_provider text,
    ats_slug text,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS jobs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    company_id bigint NOT NULL REFERENCES companies(id) ON DELETE CASCADE,
    dedupe_key text NOT NULL UNIQUE,
    provider text NOT NULL,
    external_id text,
    title text NOT NULL,
    location text NOT NULL,
    url text NOT NULL,
    apply_url text,
    canonical_url text NOT NULL,
    canonical_url_hash text NOT NULL,
    canonical_apply_url text,
    canonical_apply_url_hash text,
    company_title_key text NOT NULL,
    jd_text text NOT NULL,
    raw_metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    discovered_at timestamptz NOT NULL DEFAULT now()
);

-- Multi-key deduplication indexes
CREATE UNIQUE INDEX IF NOT EXISTS uq_jobs_provider_external_id
    ON jobs (provider, external_id)
    WHERE external_id IS NOT NULL AND external_id <> '';

CREATE UNIQUE INDEX IF NOT EXISTS uq_jobs_canonical_url_hash
    ON jobs (canonical_url_hash);

CREATE UNIQUE INDEX IF NOT EXISTS uq_jobs_canonical_apply_url_hash
    ON jobs (canonical_apply_url_hash)
    WHERE canonical_apply_url_hash IS NOT NULL AND canonical_apply_url_hash <> '';

CREATE INDEX IF NOT EXISTS idx_jobs_company_id ON jobs (company_id);
CREATE INDEX IF NOT EXISTS idx_jobs_company_title_key ON jobs (company_title_key);
CREATE INDEX IF NOT EXISTS idx_jobs_provider ON jobs (provider);

-- Audit log of secondary URLs / external IDs that resolved to an existing job
CREATE TABLE IF NOT EXISTS dedupe_aliases (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_id bigint NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    matched_by text NOT NULL CHECK (matched_by IN ('provider_external_id', 'canonical_url', 'canonical_apply_url', 'company_title')),
    seen_provider text NOT NULL,
    seen_external_id text,
    seen_url text NOT NULL,
    seen_canonical_url_hash text NOT NULL,
    seen_count integer NOT NULL DEFAULT 1,
    first_seen_at timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (job_id, seen_canonical_url_hash)
);

CREATE INDEX IF NOT EXISTS idx_dedupe_aliases_job_id ON dedupe_aliases (job_id);
CREATE INDEX IF NOT EXISTS idx_dedupe_aliases_last_seen ON dedupe_aliases (last_seen_at DESC);

-- ============================================================================
-- APPLICATION GRAPH: lifecycle, immutable events, receipts, handoffs, lessons
-- ============================================================================

CREATE TABLE IF NOT EXISTS applications (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    job_id bigint NOT NULL UNIQUE REFERENCES jobs(id) ON DELETE CASCADE,
    slug text NOT NULL UNIQUE,
    status text NOT NULL CHECK (
        status IN (
            'discovered', 'scoped_out', 'triaged', 'skipped',
            'tailored', 'verified', 'staged', 'blocked',
            'applied', 'interview', 'rejected', 'offer'
        )
    ),
    scope_allowed boolean NOT NULL,
    scope_reasons jsonb NOT NULL DEFAULT '[]'::jsonb,
    priority_boost boolean NOT NULL DEFAULT false,
    triage_score numeric(4,1) CHECK (triage_score IS NULL OR (triage_score >= 0 AND triage_score <= 10)),
    triage_rationale text,
    matched_keywords jsonb NOT NULL DEFAULT '[]'::jsonb,
    missing_keywords jsonb NOT NULL DEFAULT '[]'::jsonb,
    run_dir text NOT NULL,
    submit_mode text NOT NULL DEFAULT 'stage' CHECK (submit_mode IN ('dry-run', 'stage', 'auto')),
    submitted_at timestamptz,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_applications_status_updated
    ON applications (status, updated_at DESC);

CREATE INDEX IF NOT EXISTS idx_applications_active_ranking
    ON applications (priority_boost DESC, triage_score DESC NULLS LAST, job_id DESC)
    WHERE status NOT IN ('scoped_out', 'skipped');

CREATE INDEX IF NOT EXISTS idx_applications_submitted_at
    ON applications (submitted_at DESC)
    WHERE submitted_at IS NOT NULL;

CREATE TABLE IF NOT EXISTS application_events (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    application_id bigint NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
    event_type text NOT NULL,
    actor text NOT NULL,
    payload jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_events_app_created
    ON application_events (application_id, created_at DESC);

CREATE TABLE IF NOT EXISTS artifacts (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    application_id bigint NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
    kind text NOT NULL,
    path text NOT NULL,
    sha256 text NOT NULL,
    metadata jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_artifacts_app_kind
    ON artifacts (application_id, kind, id DESC);

CREATE TABLE IF NOT EXISTS side_questions (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    application_id bigint NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
    category text NOT NULL CHECK (category IN ('missing_profile', 'custom_question', 'blocker', 'approval')),
    question text NOT NULL,
    context jsonb NOT NULL DEFAULT '{}'::jsonb,
    status text NOT NULL DEFAULT 'open' CHECK (status IN ('open', 'answered', 'dismissed')),
    answer text,
    created_at timestamptz NOT NULL DEFAULT now(),
    answered_at timestamptz
);

CREATE INDEX IF NOT EXISTS idx_side_questions_open
    ON side_questions (created_at ASC)
    WHERE status = 'open';

CREATE INDEX IF NOT EXISTS idx_side_questions_app
    ON side_questions (application_id);

CREATE TABLE IF NOT EXISTS lessons (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    dedupe_key text NOT NULL UNIQUE,
    kind text NOT NULL CHECK (kind IN ('positive', 'negative', 'caution')),
    scope_company text,
    cue text NOT NULL,
    action text NOT NULL,
    evidence_refs jsonb NOT NULL DEFAULT '[]'::jsonb,
    support_count integer NOT NULL DEFAULT 1,
    status text NOT NULL DEFAULT 'candidate' CHECK (status IN ('candidate', 'adopted', 'retired')),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_lessons_active
    ON lessons (scope_company, status, support_count DESC)
    WHERE status <> 'retired';

CREATE TABLE IF NOT EXISTS host_hits (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    host text NOT NULL,
    hit_epoch double precision NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_host_hits_host_epoch
    ON host_hits (host, hit_epoch DESC);

-- ============================================================================
-- DYNAMIC CONFIGURATION: job_boards & targeting_filters (CLI + Web UI shared)
-- ============================================================================

CREATE TABLE IF NOT EXISTS job_boards (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    company text NOT NULL,
    provider text NOT NULL,
    slug text NOT NULL,
    board_url text,
    enabled boolean NOT NULL DEFAULT true,
    auto_detected boolean NOT NULL DEFAULT false,
    last_synced_at timestamptz,
    last_job_count integer NOT NULL DEFAULT 0,
    last_error text,
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (provider, slug)
);

CREATE INDEX IF NOT EXISTS idx_job_boards_enabled
    ON job_boards (enabled, company)
    WHERE enabled = true;

CREATE TABLE IF NOT EXISTS targeting_filters (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    name text NOT NULL UNIQUE,
    is_active boolean NOT NULL DEFAULT true,
    include_titles jsonb NOT NULL DEFAULT '[]'::jsonb,
    exclude_titles jsonb NOT NULL DEFAULT '[]'::jsonb,
    preferred_locations jsonb NOT NULL DEFAULT '[]'::jsonb,
    exclude_locations jsonb NOT NULL DEFAULT '[]'::jsonb,
    allow_remote boolean NOT NULL DEFAULT true,
    company_blocklist jsonb NOT NULL DEFAULT '[]'::jsonb,
    priority_companies jsonb NOT NULL DEFAULT '[]'::jsonb,
    must_have_keywords jsonb NOT NULL DEFAULT '[]'::jsonb,
    nice_to_have_keywords jsonb NOT NULL DEFAULT '[]'::jsonb,
    min_triage_score numeric(4,1) NOT NULL DEFAULT 7.0,
    reapply_cooldown_days integer NOT NULL DEFAULT 90,
    max_applications_per_company integer NOT NULL DEFAULT 3 CHECK (max_applications_per_company >= 1),
    min_host_delay_seconds double precision NOT NULL DEFAULT 1.5,
    submit_default_mode text NOT NULL DEFAULT 'stage',
    source text NOT NULL DEFAULT 'manual' CHECK (source IN ('manual', 'yaml_seed', 'resume_auto')),
    seed_role_text text,
    updated_at timestamptz NOT NULL DEFAULT now()
);

ALTER TABLE targeting_filters
    ADD COLUMN IF NOT EXISTS max_applications_per_company integer NOT NULL DEFAULT 3;

CREATE INDEX IF NOT EXISTS idx_targeting_filters_active
    ON targeting_filters (is_active, updated_at DESC)
    WHERE is_active = true;

-- ============================================================================
-- CANDIDATE CONTEXT ONBOARDING: discovery prompts & verified achievements
-- ============================================================================

CREATE TABLE IF NOT EXISTS candidate_context_prompts (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    prompt_key text NOT NULL UNIQUE,
    category text NOT NULL,
    question text NOT NULL,
    rubric_guidance text NOT NULL,
    evidence_hints jsonb NOT NULL DEFAULT '[]'::jsonb,
    answer text NOT NULL DEFAULT '',
    sort_order integer NOT NULL DEFAULT 0,
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_candidate_context_prompts_order
    ON candidate_context_prompts (sort_order ASC, id ASC);

CREATE TABLE IF NOT EXISTS candidate_achievements (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    slug text NOT NULL UNIQUE,
    title text NOT NULL,
    project_or_company text NOT NULL,
    timeframe text NOT NULL DEFAULT '',
    category text NOT NULL,
    summary text NOT NULL,
    technical_details text NOT NULL DEFAULT '',
    impact text NOT NULL DEFAULT '',
    truth_caveats text NOT NULL DEFAULT '',
    tags jsonb NOT NULL DEFAULT '[]'::jsonb,
    source_ref text NOT NULL DEFAULT '',
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_candidate_achievements_category
    ON candidate_achievements (category, id ASC);

-- ============================================================================
-- EMAIL OTP CONSUME-ONCE TRACKING: prevent concurrent workers reusing codes
-- ============================================================================

CREATE TABLE IF NOT EXISTS consumed_otp_messages (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    message_id text NOT NULL UNIQUE,
    provider text,
    company text,
    code_length integer NOT NULL CHECK (code_length >= 4 AND code_length <= 32),
    received_at timestamptz,
    consumed_at timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_consumed_otp_messages_consumed_at
    ON consumed_otp_messages (consumed_at DESC);
