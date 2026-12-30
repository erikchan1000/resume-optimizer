import { NextRequest, NextResponse } from "next/server";
import { query, queryOne } from "@/lib/db";
import {
  buildOrderBy,
  parsePagination,
  parseSortParams,
  type SortColumnSpec,
} from "@/lib/sorting";
import type {
  ApplicationStatus,
  DedupeAliasRow,
  DedupeAliasSortKey,
  DedupeMatchBy,
} from "@/lib/types";

const ALLOWED_MATCH_BY = new Set([
  "provider_external_id",
  "canonical_url",
  "canonical_apply_url",
  "company_title",
  "all",
]);

const SORT_MAP: Readonly<Record<DedupeAliasSortKey, SortColumnSpec>> = {
  job_id: { expr: "d.job_id" },
  company: { expr: "LOWER(c.name)" },
  title: { expr: "LOWER(j.title)" },
  matched_by: { expr: "d.matched_by" },
  seen_url: { expr: "LOWER(d.seen_url)" },
  seen_count: { expr: "d.seen_count" },
  last_seen: { expr: "d.last_seen_at", nullable: true },
};

export async function GET(request: NextRequest) {
  try {
    const { searchParams } = new URL(request.url);
    const q = searchParams.get("q")?.trim() || "";
    const matchedBy = searchParams.get("matchedBy")?.trim() || "all";
    const provider = searchParams.get("provider")?.trim() || "";

    if (!ALLOWED_MATCH_BY.has(matchedBy)) {
      return NextResponse.json(
        { error: `Invalid matchedBy filter: "${matchedBy}".` },
        { status: 400 },
      );
    }

    const sort = parseSortParams(searchParams, SORT_MAP, "last_seen", "desc");
    if (!sort.ok) {
      return NextResponse.json({ error: sort.error }, { status: 400 });
    }

    const pagination = parsePagination(searchParams, 50, 200);
    if (!pagination.ok) {
      return NextResponse.json({ error: pagination.error }, { status: 400 });
    }

    const conditions: string[] = [];
    const params: unknown[] = [];

    if (matchedBy !== "all") {
      params.push(matchedBy);
      conditions.push(`d.matched_by = $${params.length}`);
    }
    if (provider && provider.toLowerCase() !== "all") {
      params.push(provider.toLowerCase());
      conditions.push(`LOWER(d.seen_provider) = $${params.length}`);
    }
    if (q) {
      params.push(`%${q}%`);
      const idx = params.length;
      conditions.push(
        `(d.job_id::text ILIKE $${idx} OR c.name ILIKE $${idx} OR j.title ILIKE $${idx} OR d.seen_url ILIKE $${idx})`,
      );
    }

    const whereClause =
      conditions.length > 0 ? `WHERE ${conditions.join(" AND ")}` : "";

    const countRow = await queryOne<{ cnt: string }>(
      `SELECT COUNT(*)::text AS cnt
       FROM dedupe_aliases d
       JOIN jobs j ON j.id = d.job_id
       JOIN companies c ON c.id = j.company_id
       JOIN applications a ON a.job_id = j.id
       ${whereClause}`,
      params,
    );

    const orderByClause = buildOrderBy(
      SORT_MAP[sort.sortBy],
      sort.sortDir,
      "d.id DESC",
    );

    const listParams = [...params, pagination.limit, pagination.offset];
    const limitIdx = params.length + 1;
    const offsetIdx = params.length + 2;

    const rows = await query<{
      id: string;
      job_id: string;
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
    }>(
      `SELECT d.id::text,
              d.job_id::text,
              d.matched_by,
              d.seen_provider,
              d.seen_external_id,
              d.seen_url,
              d.seen_canonical_url_hash,
              d.seen_count,
              d.first_seen_at,
              d.last_seen_at,
              c.name AS canonical_company,
              j.title AS canonical_title,
              j.canonical_url,
              a.status AS application_status
       FROM dedupe_aliases d
       JOIN jobs j ON j.id = d.job_id
       JOIN companies c ON c.id = j.company_id
       JOIN applications a ON a.job_id = j.id
       ${whereClause}
       ${orderByClause}
       LIMIT $${limitIdx} OFFSET $${offsetIdx}`,
      listParams,
    );

    const items: DedupeAliasRow[] = rows.rows.map((r) => ({
      id: Number(r.id),
      job_id: Number(r.job_id),
      matched_by: r.matched_by,
      seen_provider: r.seen_provider,
      seen_external_id: r.seen_external_id,
      seen_url: r.seen_url,
      seen_canonical_url_hash: r.seen_canonical_url_hash,
      seen_count: r.seen_count,
      first_seen_at: r.first_seen_at,
      last_seen_at: r.last_seen_at,
      canonical_company: r.canonical_company,
      canonical_title: r.canonical_title,
      canonical_url: r.canonical_url,
      application_status: r.application_status,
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
      err instanceof Error ? err.message : "Couldn't load duplicate aliases.";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
