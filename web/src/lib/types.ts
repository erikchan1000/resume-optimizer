export type SortDir = "asc" | "desc";

export type ApplicationSortKey =
  | "id"
  | "company"
  | "title"
  | "location"
  | "score"
  | "status"
  | "provider"
  | "updated";

export type BoardSortKey =
  | "company"
  | "provider"
  | "slug"
  | "enabled"
  | "jobs"
  | "last_synced"
  | "updated";

export type QuestionSortKey =
  | "job_id"
  | "company"
  | "title"
  | "category"
  | "status"
  | "created"
  | "answered";

export type FlowSortKey =
  | "provider"
  | "company"
  | "url_pattern"
  | "steps"
  | "custom_fields"
  | "verified";

export type LessonSortKey =
  | "cue"
  | "action"
  | "scope"
  | "kind"
  | "support"
  | "status"
  | "updated";

export type DedupeAliasSortKey =
  | "job_id"
  | "company"
  | "title"
  | "matched_by"
  | "seen_url"
  | "seen_count"
  | "last_seen";

export const APPLICATION_STATUSES = [
  "discovered",
  "scoped_out",
  "triaged",
  "skipped",
  "tailored",
  "verified",
  "staged",
  "blocked",
  "applied",
  "interview",
  "rejected",
  "offer",
] as const;

export type ApplicationStatus = (typeof APPLICATION_STATUSES)[number];

export type SubmitMode = "dry-run" | "stage" | "auto";
export type SideQuestionCategory =
  | "missing_profile"
  | "custom_question"
  | "blocker"
  | "approval";
export type SideQuestionStatus = "open" | "answered" | "dismissed";
export type LessonKind = "positive" | "negative" | "caution";
export type LessonStatus = "candidate" | "adopted" | "retired";
export type DedupeMatchBy =
  | "provider_external_id"
  | "canonical_url"
  | "canonical_apply_url"
  | "company_title";

export interface RecentActivityItem {
  id: number;
  application_id: number;
  job_id: number;
  company: string;
  title: string;
  event_type: string;
  actor: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface OverviewStats {
  total_jobs: number;
  status_counts: Record<ApplicationStatus, number>;
  open_questions_count: number;
  boards_count: number;
  enabled_boards_count: number;
  duplicate_aliases_count: number;
  duplicate_seen_total: number;
  daily_submits_used: number;
  profile_answered_count: number;
  profile_total_prompts: number;
  recent_activity: RecentActivityItem[];
}

export interface ApplicationRow {
  job_id: number;
  application_id: number;
  slug: string;
  company_id: number;
  company: string;
  company_slug: string;
  provider: string;
  external_id: string | null;
  title: string;
  location: string;
  url: string;
  apply_url: string | null;
  canonical_url: string;
  status: ApplicationStatus;
  scope_allowed: boolean;
  scope_reasons: string[];
  priority_boost: boolean;
  triage_score: number | null;
  triage_rationale: string | null;
  matched_keywords: string[];
  missing_keywords: string[];
  run_dir: string;
  submit_mode: SubmitMode;
  submitted_at: string | null;
  discovered_at: string;
  updated_at: string;
  open_questions_count: number;
  artifacts_count: number;
}

export interface ArtifactRecord {
  id: number;
  application_id: number;
  kind: string;
  path: string;
  sha256: string;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface ApplicationEventRecord {
  id: number;
  application_id: number;
  event_type: string;
  actor: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface SideQuestionRow {
  id: number;
  application_id: number;
  job_id: number;
  company: string;
  title: string;
  application_status: ApplicationStatus;
  category: SideQuestionCategory;
  question: string;
  context: Record<string, unknown>;
  status: SideQuestionStatus;
  answer: string | null;
  created_at: string;
  answered_at: string | null;
}

export interface DedupeAliasRow {
  id: number;
  job_id: number;
  matched_by: DedupeMatchBy;
  seen_provider: string;
  seen_external_id: string | null;
  seen_url: string;
  seen_canonical_url_hash: string;
  seen_count: number;
  first_seen_at: string;
  last_seen_at: string;
  canonical_company: string;
  canonical_title: string;
  canonical_url: string;
  application_status: ApplicationStatus;
}

export interface ApplicationDetail extends ApplicationRow {
  jd_text: string;
  canonical_apply_url: string | null;
  company_title_key: string;
  raw_metadata: Record<string, unknown>;
  artifacts: ArtifactRecord[];
  events: ApplicationEventRecord[];
  side_questions: SideQuestionRow[];
  dedupe_aliases: DedupeAliasRow[];
}

export interface DedupeCheckResult {
  duplicate: boolean;
  matched_by: DedupeMatchBy | null;
  job_id: number | null;
  application_id: number | null;
  status: ApplicationStatus | null;
  company: string | null;
  title: string | null;
  url: string | null;
  apply_url: string | null;
  canonical_url: string | null;
  submitted_at: string | null;
  within_cooldown: boolean;
  cooldown_days: number;
}

export interface JobBoardRow {
  id: number;
  company: string;
  provider: string;
  slug: string;
  board_url: string | null;
  enabled: boolean;
  auto_detected: boolean;
  last_synced_at: string | null;
  last_job_count: number;
  last_error: string | null;
  created_at: string;
  updated_at: string;
}

export interface TargetingFilterConfig {
  id?: number;
  name: string;
  is_active: boolean;
  include_titles: string[];
  exclude_titles: string[];
  preferred_locations: string[];
  exclude_locations: string[];
  allow_remote: boolean;
  company_blocklist: string[];
  priority_companies: string[];
  must_have_keywords: string[];
  nice_to_have_keywords: string[];
  min_triage_score: number;
  reapply_cooldown_days: number;
  min_host_delay_seconds: number;
  submit_default_mode: SubmitMode;
  source: "manual" | "yaml_seed" | "resume_auto";
  seed_role_text: string | null;
  updated_at?: string;
}

export interface FlowCustomQuestion {
  key: string;
  label: string;
  required: boolean;
}

export interface FlowStep {
  id: string;
  action: string;
  selector: string | null;
  fallback_selectors: string[];
  frame_url: string | null;
  value: string | boolean | null;
  trigger_selector: string | null;
  option_selector: string | null;
  optional: boolean;
  timeout_ms: number;
}

export interface StaticFlowSummary {
  id: string;
  file_path: string;
  provider: string;
  company: string;
  description: string;
  url_pattern: string | null;
  default_frame_url: string | null;
  verified_at: string | null;
  step_count: number;
  custom_questions: FlowCustomQuestion[];
  steps: FlowStep[];
}

export interface LessonRow {
  id: number;
  dedupe_key: string;
  kind: LessonKind;
  scope_company: string | null;
  cue: string;
  action: string;
  evidence_refs: string[];
  support_count: number;
  status: LessonStatus;
  created_at: string;
  updated_at: string;
}

export interface CandidateContextPrompt {
  id: number;
  prompt_key: string;
  category: string;
  question: string;
  rubric_guidance: string;
  evidence_hints: string[];
  answer: string;
  sort_order: number;
  updated_at: string;
}

export interface CandidateAchievement {
  id: number;
  slug: string;
  title: string;
  project_or_company: string;
  timeframe: string;
  category: string;
  summary: string;
  technical_details: string;
  impact: string;
  truth_caveats: string;
  tags: string[];
  source_ref: string;
  created_at: string;
  updated_at: string;
}

export interface CandidateContextResponse {
  answered_count: number;
  total_prompts: number;
  prompts: CandidateContextPrompt[];
  achievements: CandidateAchievement[];
}
