import { NextRequest, NextResponse } from "next/server";
import { z } from "zod";
import { query, queryOne, withTransaction } from "@/lib/db";
import {
  APPLICATION_STATUSES,
  type ApplicationDetail,
  type ApplicationEventRecord,
  type ApplicationStatus,
  type ArtifactRecord,
  type DedupeAliasRow,
  type SideQuestionRow,
} from "@/lib/types";

const PatchStatusSchema = z.object({
  status: z.enum(APPLICATION_STATUSES),
  note: z.string().trim().max(1000).optional(),
});

async function loadApplicationDetail(
  jobId: number,
): Promise<ApplicationDetail | null> {
  const row = await queryOne<{
    job_id: string;
    application_id: string;
    slug: string;
    company_id: string;
    company: string;
    company_slug: string;
    provider: string;
    external_id: string | null;
    title: string;
    location: string;
    url: string;
    apply_url: string | null;
    canonical_url: string;
    canonical_apply_url: string | null;
    company_title_key: string;
    jd_text: string;
    raw_metadata: Record<string, unknown>;
    status: ApplicationStatus;
    scope_allowed: boolean;
    scope_reasons: string[];
    priority_boost: boolean;
    triage_score: string | null;
    triage_rationale: string | null;
    matched_keywords: string[];
    missing_keywords: string[];
    run_dir: string;
    submit_mode: "dry-run" | "stage" | "auto";
    submitted_at: string | null;
    discovered_at: string;
    updated_at: string;
  }>(
    `SELECT j.id::text AS job_id,
            a.id::text AS application_id,
            a.slug,
            c.id::text AS company_id,
            c.name AS company,
            c.slug AS company_slug,
            j.provider,
            j.external_id,
            j.title,
            j.location,
            j.url,
            COALESCE(j.apply_url, j.url) AS apply_url,
            j.canonical_url,
            j.canonical_apply_url,
            j.company_title_key,
            j.jd_text,
            j.raw_metadata,
            a.status,
            a.scope_allowed,
            a.scope_reasons,
            a.priority_boost,
            a.triage_score::text,
            a.triage_rationale,
            a.matched_keywords,
            a.missing_keywords,
            a.run_dir,
            a.submit_mode,
            a.submitted_at,
            j.discovered_at,
            a.updated_at
     FROM jobs j
     JOIN companies c ON c.id = j.company_id
     JOIN applications a ON a.job_id = j.id
     WHERE j.id = $1`,
    [jobId],
  );

  if (!row) return null;

  const appId = Number(row.application_id);

  const [artifactRows, eventRows, questionRows, aliasRows] = await Promise.all([
    query<{
      id: string;
      application_id: string;
      kind: string;
      path: string;
      sha256: string;
      metadata: Record<string, unknown>;
      created_at: string;
    }>(
      `SELECT id::text, application_id::text, kind, path, sha256, metadata, created_at
       FROM artifacts
       WHERE application_id = $1
       ORDER BY id DESC`,
      [appId],
    ),
    query<{
      id: string;
      application_id: string;
      event_type: string;
      actor: string;
      payload: Record<string, unknown>;
      created_at: string;
    }>(
      `SELECT id::text, application_id::text, event_type, actor, payload, created_at
       FROM application_events
       WHERE application_id = $1
       ORDER BY created_at DESC, id DESC`,
      [appId],
    ),
    query<{
      id: string;
      application_id: string;
      category: SideQuestionRow["category"];
      question: string;
      context: Record<string, unknown>;
      status: SideQuestionRow["status"];
      answer: string | null;
      created_at: string;
      answered_at: string | null;
    }>(
      `SELECT id::text, application_id::text, category, question, context, status, answer, created_at, answered_at
       FROM side_questions
       WHERE application_id = $1
       ORDER BY created_at ASC`,
      [appId],
    ),
    query<{
      id: string;
      job_id: string;
      matched_by: DedupeAliasRow["matched_by"];
      seen_provider: string;
      seen_external_id: string | null;
      seen_url: string;
      seen_canonical_url_hash: string;
      seen_count: number;
      first_seen_at: string;
      last_seen_at: string;
    }>(
      `SELECT id::text, job_id::text, matched_by, seen_provider, seen_external_id,
              seen_url, seen_canonical_url_hash, seen_count, first_seen_at, last_seen_at
       FROM dedupe_aliases
       WHERE job_id = $1
       ORDER BY last_seen_at DESC`,
      [jobId],
    ),
  ]);

  const artifacts: ArtifactRecord[] = artifactRows.rows.map((a) => ({
    id: Number(a.id),
    application_id: Number(a.application_id),
    kind: a.kind,
    path: a.path,
    sha256: a.sha256,
    metadata: a.metadata ?? {},
    created_at: a.created_at,
  }));

  const events: ApplicationEventRecord[] = eventRows.rows.map((e) => ({
    id: Number(e.id),
    application_id: Number(e.application_id),
    event_type: e.event_type,
    actor: e.actor,
    payload: e.payload ?? {},
    created_at: e.created_at,
  }));

  const sideQuestions: SideQuestionRow[] = questionRows.rows.map((q) => ({
    id: Number(q.id),
    application_id: Number(q.application_id),
    job_id: Number(row.job_id),
    company: row.company,
    title: row.title,
    application_status: row.status,
    category: q.category,
    question: q.question,
    context: q.context ?? {},
    status: q.status,
    answer: q.answer,
    created_at: q.created_at,
    answered_at: q.answered_at,
  }));

  const dedupeAliases: DedupeAliasRow[] = aliasRows.rows.map((d) => ({
    id: Number(d.id),
    job_id: Number(d.job_id),
    matched_by: d.matched_by,
    seen_provider: d.seen_provider,
    seen_external_id: d.seen_external_id,
    seen_url: d.seen_url,
    seen_canonical_url_hash: d.seen_canonical_url_hash,
    seen_count: d.seen_count,
    first_seen_at: d.first_seen_at,
    last_seen_at: d.last_seen_at,
    canonical_company: row.company,
    canonical_title: row.title,
    canonical_url: row.canonical_url,
    application_status: row.status,
  }));

  return {
    job_id: Number(row.job_id),
    application_id: appId,
    slug: row.slug,
    company_id: Number(row.company_id),
    company: row.company,
    company_slug: row.company_slug,
    provider: row.provider,
    external_id: row.external_id,
    title: row.title,
    location: row.location,
    url: row.url,
    apply_url: row.apply_url,
    canonical_url: row.canonical_url,
    canonical_apply_url: row.canonical_apply_url,
    company_title_key: row.company_title_key,
    jd_text: row.jd_text,
    raw_metadata: row.raw_metadata ?? {},
    status: row.status,
    scope_allowed: row.scope_allowed,
    scope_reasons: row.scope_reasons ?? [],
    priority_boost: row.priority_boost,
    triage_score: row.triage_score === null ? null : Number(row.triage_score),
    triage_rationale: row.triage_rationale,
    matched_keywords: row.matched_keywords ?? [],
    missing_keywords: row.missing_keywords ?? [],
    run_dir: row.run_dir,
    submit_mode: row.submit_mode,
    submitted_at: row.submitted_at,
    discovered_at: row.discovered_at,
    updated_at: row.updated_at,
    open_questions_count: sideQuestions.filter((q) => q.status === "open").length,
    artifacts_count: artifacts.length,
    artifacts,
    events,
    side_questions: sideQuestions,
    dedupe_aliases: dedupeAliases,
  };
}

export async function GET(
  _request: NextRequest,
  context: { params: Promise<{ jobId: string }> },
) {
  try {
    const { jobId: rawId } = await context.params;
    const jobId = Number(rawId);
    if (!Number.isInteger(jobId) || jobId <= 0) {
      return NextResponse.json({ error: "Invalid job ID." }, { status: 400 });
    }

    const detail = await loadApplicationDetail(jobId);
    if (!detail) {
      return NextResponse.json(
        { error: `Application for job #${jobId} was not found.` },
        { status: 404 },
      );
    }

    return NextResponse.json(detail);
  } catch (err) {
    const message =
      err instanceof Error ? err.message : "Couldn't load application detail.";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}

export async function PATCH(
  request: NextRequest,
  context: { params: Promise<{ jobId: string }> },
) {
  try {
    const { jobId: rawId } = await context.params;
    const jobId = Number(rawId);
    if (!Number.isInteger(jobId) || jobId <= 0) {
      return NextResponse.json({ error: "Invalid job ID." }, { status: 400 });
    }

    const body = await request.json().catch(() => null);
    const parsed = PatchStatusSchema.safeParse(body);
    if (!parsed.success) {
      return NextResponse.json(
        { error: "Provide a valid application status." },
        { status: 400 },
      );
    }

    const { status, note } = parsed.data;

    const updated = await withTransaction(async (client) => {
      const existing = await client.query<{ id: string; status: string }>(
        `SELECT id::text, status FROM applications WHERE job_id = $1 FOR UPDATE`,
        [jobId],
      );
      if (existing.rows.length === 0) {
        return null;
      }

      const appId = Number(existing.rows[0].id);
      const prevStatus = existing.rows[0].status;

      await client.query(
        `UPDATE applications
         SET status = $1,
             submitted_at = CASE WHEN $1 = 'applied' THEN COALESCE(submitted_at, now()) ELSE submitted_at END,
             updated_at = now()
         WHERE id = $2`,
        [status, appId],
      );

      await client.query(
        `INSERT INTO application_events (application_id, event_type, actor, payload)
         VALUES ($1, 'status_changed', 'web_ui', $2::jsonb)`,
        [
          appId,
          JSON.stringify({
            from_status: prevStatus,
            to_status: status,
            ...(note ? { note } : {}),
          }),
        ],
      );

      return appId;
    });

    if (updated === null) {
      return NextResponse.json(
        { error: `Application for job #${jobId} was not found.` },
        { status: 404 },
      );
    }

    const detail = await loadApplicationDetail(jobId);
    return NextResponse.json(detail);
  } catch (err) {
    const message =
      err instanceof Error ? err.message : "Couldn't update application status.";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
