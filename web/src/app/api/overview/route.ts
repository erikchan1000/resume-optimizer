import { NextResponse } from "next/server";
import { query, queryOne } from "@/lib/db";
import {
  APPLICATION_STATUSES,
  type ApplicationStatus,
  type OverviewStats,
  type RecentActivityItem,
} from "@/lib/types";

export async function GET() {
  try {
    const [
      statusRows,
      openQuestionsRow,
      boardsRow,
      aliasesRow,
      submitsTodayRow,
      capRow,
      profileContextRow,
      activityRows,
    ] = await Promise.all([
      query<{ status: ApplicationStatus; cnt: string }>(
        `SELECT status, COUNT(*)::text AS cnt FROM applications GROUP BY status`,
      ),
      queryOne<{ cnt: string }>(
        `SELECT COUNT(*)::text AS cnt FROM side_questions WHERE status = 'open'`,
      ),
      queryOne<{ total: string; enabled: string }>(
        `SELECT COUNT(*)::text AS total, COUNT(*) FILTER (WHERE enabled)::text AS enabled FROM job_boards`,
      ),
      queryOne<{ aliases: string; seen_total: string }>(
        `SELECT COUNT(*)::text AS aliases, COALESCE(SUM(seen_count), 0)::text AS seen_total FROM dedupe_aliases`,
      ),
      queryOne<{ cnt: string }>(
        `SELECT COUNT(*)::text AS cnt
         FROM applications
         WHERE submitted_at >= date_trunc('day', now())`,
      ),
      queryOne<{ max_applications_per_day: number }>(
        `SELECT max_applications_per_day
         FROM targeting_filters
         WHERE is_active = true
         ORDER BY updated_at DESC
         LIMIT 1`,
      ),
      queryOne<{ answered: string; total: string }>(
        `SELECT COUNT(*) FILTER (WHERE trim(answer) <> '')::text AS answered,
                COUNT(*)::text AS total
         FROM candidate_context_prompts`,
      ),
      query<{
        id: string;
        application_id: string;
        job_id: string;
        company: string;
        title: string;
        event_type: string;
        actor: string;
        payload: Record<string, unknown>;
        created_at: string;
      }>(
        `SELECT e.id::text, e.application_id::text, a.job_id::text,
                c.name AS company, j.title, e.event_type, e.actor,
                e.payload, e.created_at
         FROM application_events e
         JOIN applications a ON a.id = e.application_id
         JOIN jobs j ON j.id = a.job_id
         JOIN companies c ON c.id = j.company_id
         ORDER BY e.created_at DESC, e.id DESC
         LIMIT 15`,
      ),
    ]);

    const statusCounts = Object.fromEntries(
      APPLICATION_STATUSES.map((s) => [s, 0]),
    ) as Record<ApplicationStatus, number>;

    let totalJobs = 0;
    for (const row of statusRows.rows) {
      const count = Number(row.cnt);
      if (row.status in statusCounts) {
        statusCounts[row.status] = count;
      }
      totalJobs += count;
    }

    const recentActivity: RecentActivityItem[] = activityRows.rows.map((r) => ({
      id: Number(r.id),
      application_id: Number(r.application_id),
      job_id: Number(r.job_id),
      company: r.company,
      title: r.title,
      event_type: r.event_type,
      actor: r.actor,
      payload: r.payload ?? {},
      created_at: r.created_at,
    }));

    const stats: OverviewStats = {
      total_jobs: totalJobs,
      status_counts: statusCounts,
      open_questions_count: Number(openQuestionsRow?.cnt ?? 0),
      boards_count: Number(boardsRow?.total ?? 0),
      enabled_boards_count: Number(boardsRow?.enabled ?? 0),
      duplicate_aliases_count: Number(aliasesRow?.aliases ?? 0),
      duplicate_seen_total: Number(aliasesRow?.seen_total ?? 0),
      daily_submits_used: Number(submitsTodayRow?.cnt ?? 0),
      daily_submits_cap: capRow?.max_applications_per_day ?? 15,
      profile_answered_count: Number(profileContextRow?.answered ?? 0),
      profile_total_prompts: Number(profileContextRow?.total ?? 0),
      recent_activity: recentActivity,
    };

    return NextResponse.json(stats);
  } catch (err) {
    const message =
      err instanceof Error ? err.message : "Couldn't load overview stats.";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
