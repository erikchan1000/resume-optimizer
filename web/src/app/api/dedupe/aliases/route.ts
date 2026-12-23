import { NextRequest, NextResponse } from "next/server";
import { query } from "@/lib/db";
import type { ApplicationStatus, DedupeAliasRow, DedupeMatchBy } from "@/lib/types";

export async function GET(request: NextRequest) {
  try {
    const { searchParams } = new URL(request.url);
    const limitParam = Number(searchParams.get("limit") ?? "50");
    const limit = Number.isFinite(limitParam)
      ? Math.min(Math.max(Math.trunc(limitParam), 1), 200)
      : 50;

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
       ORDER BY d.last_seen_at DESC, d.id DESC
       LIMIT $1`,
      [limit],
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

    return NextResponse.json({ items });
  } catch (err) {
    const message =
      err instanceof Error ? err.message : "Couldn't load duplicate aliases.";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
