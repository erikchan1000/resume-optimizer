import { NextRequest, NextResponse } from "next/server";
import { query, queryOne } from "@/lib/db";
import {
  buildOrderBy,
  parsePagination,
  parseSortParams,
  type SortColumnSpec,
} from "@/lib/sorting";
import {
  APPLICATION_STATUSES,
  type ApplicationRow,
  type ApplicationSortKey,
  type ApplicationStatus,
} from "@/lib/types";

const STATUS_SET = new Set<string>(APPLICATION_STATUSES);

const SORT_MAP: Readonly<Record<ApplicationSortKey, SortColumnSpec>> = {
  id: { expr: "j.id" },
  company: { expr: "LOWER(c.name)" },
  title: { expr: "LOWER(j.title)" },
  location: { expr: "LOWER(j.location)" },
  score: { expr: "a.triage_score", nullable: true },
  status: { expr: "a.status" },
  provider: { expr: "LOWER(j.provider)" },
  updated: { expr: "a.updated_at", nullable: true },
};

const CALIFORNIA_LOCATION_SQL = `(
  j.location ILIKE '%california%'
  OR j.location ~* '(^|[,\\s(/])CA($|[,\\s)/-])'
  OR j.location ILIKE '%san francisco%'
  OR j.location ILIKE '%bay area%'
  OR j.location ILIKE '%los angeles%'
  OR j.location ILIKE '%san jose%'
  OR j.location ILIKE '%palo alto%'
  OR j.location ILIKE '%mountain view%'
  OR j.location ILIKE '%san diego%'
  OR j.location ILIKE '%sunnyvale%'
  OR j.location ILIKE '%oakland%'
  OR j.location ILIKE '%irvine%'
  OR j.location ILIKE '%berkeley%'
  OR j.location ILIKE '%menlo park%'
  OR j.location ILIKE '%redwood city%'
  OR j.location ILIKE '%santa clara%'
  OR j.location ILIKE '%cupertino%'
  OR j.location ILIKE '%costa mesa%'
  OR j.location ILIKE '%hawthorne%'
)`;

export async function GET(request: NextRequest) {
  try {
    const { searchParams } = new URL(request.url);
    const status = searchParams.get("status")?.trim() || "";
    const q = searchParams.get("q")?.trim() || "";
    const company = searchParams.get("company")?.trim() || "";
    const provider = searchParams.get("provider")?.trim() || "";
    const location = searchParams.get("location")?.trim() || "";
    const minScoreRaw = searchParams.get("minScore")?.trim() || "";

    const sort = parseSortParams(searchParams, SORT_MAP, "updated", "desc");
    if (!sort.ok) {
      return NextResponse.json({ error: sort.error }, { status: 400 });
    }

    const pagination = parsePagination(searchParams, 50, 200);
    if (!pagination.ok) {
      return NextResponse.json({ error: pagination.error }, { status: 400 });
    }

    if (
      status &&
      status !== "active" &&
      status !== "all" &&
      !STATUS_SET.has(status)
    ) {
      return NextResponse.json(
        { error: `Invalid status filter: "${status}".` },
        { status: 400 },
      );
    }

    let minScore: number | null = null;
    if (minScoreRaw) {
      const parsedScore = Number(minScoreRaw);
      if (!Number.isFinite(parsedScore) || parsedScore < 0 || parsedScore > 10) {
        return NextResponse.json(
          { error: `Invalid minScore filter: "${minScoreRaw}". Must be between 0 and 10.` },
          { status: 400 },
        );
      }
      minScore = parsedScore;
    }

    const conditions: string[] = [];
    const params: unknown[] = [];

    if (status === "active") {
      conditions.push(`a.status NOT IN ('scoped_out', 'skipped')`);
    } else if (status && status !== "all") {
      params.push(status);
      conditions.push(`a.status = $${params.length}`);
    }
    if (company) {
      params.push(`%${company}%`);
      conditions.push(`c.name ILIKE $${params.length}`);
    }
    if (provider && provider.toLowerCase() !== "all") {
      params.push(provider.toLowerCase());
      conditions.push(`LOWER(j.provider) = $${params.length}`);
    }
    if (location && location.toLowerCase() !== "all") {
      const locLower = location.toLowerCase();
      if (locLower === "california") {
        conditions.push(CALIFORNIA_LOCATION_SQL);
      } else {
        params.push(`%${location}%`);
        conditions.push(`j.location ILIKE $${params.length}`);
      }
    }
    if (minScore !== null) {
      params.push(minScore);
      conditions.push(`a.triage_score >= $${params.length}`);
    }
    if (q) {
      params.push(`%${q}%`);
      const idx = params.length;
      conditions.push(
        `(j.id::text ILIKE $${idx} OR c.name ILIKE $${idx} OR j.title ILIKE $${idx} OR j.location ILIKE $${idx} OR j.url ILIKE $${idx} OR COALESCE(j.external_id, '') ILIKE $${idx} OR a.slug ILIKE $${idx})`,
      );
    }

    const whereClause =
      conditions.length > 0 ? `WHERE ${conditions.join(" AND ")}` : "";

    const countRow = await queryOne<{ cnt: string }>(
      `SELECT COUNT(*)::text AS cnt
       FROM applications a
       JOIN jobs j ON j.id = a.job_id
       JOIN companies c ON c.id = j.company_id
       ${whereClause}`,
      params,
    );

    const orderByClause = buildOrderBy(
      SORT_MAP[sort.sortBy],
      sort.sortDir,
      "j.id DESC",
    );

    const listParams = [...params, pagination.limit, pagination.offset];
    const limitIdx = params.length + 1;
    const offsetIdx = params.length + 2;

    const rows = await query<{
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
      open_questions_count: string;
      artifacts_count: string;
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
              a.updated_at,
              COALESCE(sq.open_cnt, 0)::text AS open_questions_count,
              COALESCE(art.art_cnt, 0)::text AS artifacts_count
       FROM applications a
       JOIN jobs j ON j.id = a.job_id
       JOIN companies c ON c.id = j.company_id
       LEFT JOIN LATERAL (
         SELECT COUNT(*) AS open_cnt
         FROM side_questions q
         WHERE q.application_id = a.id AND q.status = 'open'
       ) sq ON true
       LEFT JOIN LATERAL (
         SELECT COUNT(*) AS art_cnt
         FROM artifacts ar
         WHERE ar.application_id = a.id
       ) art ON true
       ${whereClause}
       ${orderByClause}
       LIMIT $${limitIdx} OFFSET $${offsetIdx}`,
      listParams,
    );

    const items: ApplicationRow[] = rows.rows.map((r) => ({
      job_id: Number(r.job_id),
      application_id: Number(r.application_id),
      slug: r.slug,
      company_id: Number(r.company_id),
      company: r.company,
      company_slug: r.company_slug,
      provider: r.provider,
      external_id: r.external_id,
      title: r.title,
      location: r.location,
      url: r.url,
      apply_url: r.apply_url,
      canonical_url: r.canonical_url,
      status: r.status,
      scope_allowed: r.scope_allowed,
      scope_reasons: r.scope_reasons ?? [],
      priority_boost: r.priority_boost,
      triage_score: r.triage_score === null ? null : Number(r.triage_score),
      triage_rationale: r.triage_rationale,
      matched_keywords: r.matched_keywords ?? [],
      missing_keywords: r.missing_keywords ?? [],
      run_dir: r.run_dir,
      submit_mode: r.submit_mode,
      submitted_at: r.submitted_at,
      discovered_at: r.discovered_at,
      updated_at: r.updated_at,
      open_questions_count: Number(r.open_questions_count),
      artifacts_count: Number(r.artifacts_count),
    }));

    return NextResponse.json({
      items,
      total: Number(countRow?.cnt ?? 0),
      limit: pagination.limit,
      offset: pagination.offset,
      sortBy: sort.sortBy,
      sortDir: sort.sortDir,
    });
  } catch (err) {
    const message =
      err instanceof Error ? err.message : "Couldn't load applications.";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
