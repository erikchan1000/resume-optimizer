import { NextRequest, NextResponse } from "next/server";
import { z } from "zod";
import { query, queryOne } from "@/lib/db";
import { detectBoardFromUrl } from "@/lib/dedupe";
import {
  buildOrderBy,
  parseOptionalBooleanParam,
  parsePagination,
  parseSortParams,
  type SortColumnSpec,
} from "@/lib/sorting";
import type { BoardSortKey, JobBoardRow } from "@/lib/types";

const SORT_MAP: Readonly<Record<BoardSortKey, SortColumnSpec>> = {
  company: { expr: "LOWER(company)" },
  provider: { expr: "LOWER(provider)" },
  slug: { expr: "LOWER(slug)" },
  enabled: { expr: "enabled" },
  jobs: { expr: "last_job_count" },
  last_synced: { expr: "last_synced_at", nullable: true },
  updated: { expr: "updated_at", nullable: true },
};

const CreateBoardSchema = z.object({
  board_url: z.string().trim().min(1, "Board URL is required."),
  company: z.string().trim().optional(),
  provider: z.string().trim().optional(),
  slug: z.string().trim().optional(),
  probe: z.boolean().optional().default(true),
});

function mapBoardRow(r: {
  id: string;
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
}): JobBoardRow {
  return {
    id: Number(r.id),
    company: r.company,
    provider: r.provider,
    slug: r.slug,
    board_url: r.board_url,
    enabled: r.enabled,
    auto_detected: r.auto_detected,
    last_synced_at: r.last_synced_at,
    last_job_count: r.last_job_count,
    last_error: r.last_error,
    created_at: r.created_at,
    updated_at: r.updated_at,
  };
}

async function probeBoardEndpoint(
  provider: string,
  slug: string,
  boardUrl: string,
): Promise<{ ok: boolean; jobCount: number; error: string | null }> {
  let probeUrl = boardUrl;
  if (provider === "greenhouse") {
    probeUrl = `https://boards-api.greenhouse.io/v1/boards/${slug}/jobs`;
  } else if (provider === "lever") {
    probeUrl = `https://api.lever.co/v0/postings/${slug}?mode=json`;
  } else if (provider === "ashby") {
    probeUrl = `https://api.ashbyhq.com/posting-api/job-board/${slug}`;
  } else if (provider === "workable") {
    probeUrl = `https://apply.workable.com/api/v3/accounts/${slug}/jobs`;
  } else if (provider === "rippling") {
    probeUrl = `https://api.rippling.com/platform/api/ats/v1/board/${slug}/jobs`;
  } else if (provider === "smartrecruiters") {
    probeUrl = `https://api.smartrecruiters.com/v1/companies/${slug}/postings`;
  }

  try {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), 6000);
    const res = await fetch(probeUrl, {
      method: provider === "workable" ? "POST" : "GET",
      headers:
        provider === "workable"
          ? { "Content-Type": "application/json" }
          : undefined,
      body: provider === "workable" ? JSON.stringify({ query: "", location: [] }) : undefined,
      signal: controller.signal,
    });
    clearTimeout(timer);

    if (!res.ok) {
      return { ok: false, jobCount: 0, error: `HTTP ${res.status}` };
    }

    if (provider === "custom") {
      return { ok: true, jobCount: 0, error: null };
    }

    const data = await res.json().catch(() => null);
    let count = 0;
    if (Array.isArray(data)) {
      count = data.length;
    } else if (data && typeof data === "object") {
      if (Array.isArray(data.jobs)) count = data.jobs.length;
      else if (Array.isArray(data.results)) count = data.results.length;
      else if (Array.isArray(data.content)) count = data.content.length;
      else if (typeof data.total === "number") count = data.total;
    }
    return { ok: true, jobCount: count, error: null };
  } catch (err) {
    return {
      ok: false,
      jobCount: 0,
      error: err instanceof Error ? err.message : "Probe request failed.",
    };
  }
}

export async function GET(request: NextRequest) {
  try {
    const { searchParams } = new URL(request.url);
    const q = searchParams.get("q")?.trim() || "";
    const provider = searchParams.get("provider")?.trim() || "";

    const sort = parseSortParams(searchParams, SORT_MAP, "updated", "desc");
    if (!sort.ok) {
      return NextResponse.json({ error: sort.error }, { status: 400 });
    }

    const pagination = parsePagination(searchParams, 100, 200);
    if (!pagination.ok) {
      return NextResponse.json({ error: pagination.error }, { status: 400 });
    }

    const enabledFilter = parseOptionalBooleanParam(searchParams, "enabled");
    if (!enabledFilter.ok) {
      return NextResponse.json({ error: enabledFilter.error }, { status: 400 });
    }

    const hasErrorFilter = parseOptionalBooleanParam(searchParams, "hasError");
    if (!hasErrorFilter.ok) {
      return NextResponse.json({ error: hasErrorFilter.error }, { status: 400 });
    }

    const conditions: string[] = [];
    const params: unknown[] = [];

    if (provider && provider.toLowerCase() !== "all") {
      params.push(provider.toLowerCase());
      conditions.push(`LOWER(provider) = $${params.length}`);
    }
    if (enabledFilter.value !== null) {
      params.push(enabledFilter.value);
      conditions.push(`enabled = $${params.length}`);
    }
    if (hasErrorFilter.value === true) {
      conditions.push(`(last_error IS NOT NULL AND last_error <> '')`);
    } else if (hasErrorFilter.value === false) {
      conditions.push(`(last_error IS NULL OR last_error = '')`);
    }
    if (q) {
      params.push(`%${q}%`);
      const idx = params.length;
      conditions.push(
        `(company ILIKE $${idx} OR slug ILIKE $${idx} OR COALESCE(board_url, '') ILIKE $${idx} OR COALESCE(last_error, '') ILIKE $${idx})`,
      );
    }

    const whereClause =
      conditions.length > 0 ? `WHERE ${conditions.join(" AND ")}` : "";

    const countRow = await queryOne<{ cnt: string }>(
      `SELECT COUNT(*)::text AS cnt FROM job_boards ${whereClause}`,
      params,
    );

    const orderByClause = buildOrderBy(
      SORT_MAP[sort.sortBy],
      sort.sortDir,
      "id DESC",
    );

    const listParams = [...params, pagination.limit, pagination.offset];
    const limitIdx = params.length + 1;
    const offsetIdx = params.length + 2;

    const rows = await query<{
      id: string;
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
    }>(
      `SELECT id::text, company, provider, slug, board_url, enabled, auto_detected,
              last_synced_at, last_job_count, last_error, created_at, updated_at
       FROM job_boards
       ${whereClause}
       ${orderByClause}
       LIMIT $${limitIdx} OFFSET $${offsetIdx}`,
      listParams,
    );

    return NextResponse.json({
      items: rows.rows.map(mapBoardRow),
      total: Number(countRow?.cnt ?? 0),
      limit: pagination.limit,
      offset: pagination.offset,
      sortBy: sort.sortBy,
      sortDir: sort.sortDir,
    });
  } catch (err) {
    const message =
      err instanceof Error ? err.message : "Couldn't load job boards.";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}

export async function POST(request: NextRequest) {
  try {
    const body = await request.json().catch(() => null);
    const parsed = CreateBoardSchema.safeParse(body);
    if (!parsed.success) {
      const msg = parsed.error.issues[0]?.message || "Invalid board payload.";
      return NextResponse.json({ error: msg }, { status: 400 });
    }

    const { board_url, company, provider, slug, probe } = parsed.data;
    const detected = detectBoardFromUrl(board_url, company);
    const finalProvider = provider?.trim().toLowerCase() || detected.provider;
    const finalSlug = slug?.trim().toLowerCase() || detected.slug;
    const finalCompany = company?.trim() || detected.company;
    const finalUrl = detected.board_url;

    let probeOk = false;
    let lastJobCount = 0;
    let lastError: string | null = null;
    let lastSyncedAt: string | null = null;

    if (probe) {
      const probeRes = await probeBoardEndpoint(finalProvider, finalSlug, finalUrl);
      probeOk = probeRes.ok;
      lastJobCount = probeRes.jobCount;
      lastError = probeRes.error;
      if (probeRes.ok) {
        lastSyncedAt = new Date().toISOString();
      }
    }

    const row = await queryOne<{
      id: string;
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
    }>(
      `INSERT INTO job_boards (
         company, provider, slug, board_url, enabled, auto_detected,
         last_synced_at, last_job_count, last_error, updated_at
       )
       VALUES ($1, $2, $3, $4, true, $5, $6, $7, $8, now())
       ON CONFLICT (provider, slug) DO UPDATE SET
         company = EXCLUDED.company,
         board_url = EXCLUDED.board_url,
         auto_detected = EXCLUDED.auto_detected,
         last_synced_at = COALESCE(EXCLUDED.last_synced_at, job_boards.last_synced_at),
         last_job_count = CASE WHEN EXCLUDED.last_synced_at IS NOT NULL THEN EXCLUDED.last_job_count ELSE job_boards.last_job_count END,
         last_error = EXCLUDED.last_error,
         updated_at = now()
       RETURNING id::text, company, provider, slug, board_url, enabled, auto_detected,
                 last_synced_at, last_job_count, last_error, created_at, updated_at`,
      [
        finalCompany,
        finalProvider,
        finalSlug,
        finalUrl,
        detected.auto_detected,
        lastSyncedAt,
        lastJobCount,
        lastError,
      ],
    );

    if (!row) {
      return NextResponse.json(
        { error: "Couldn't save job board." },
        { status: 500 },
      );
    }

    return NextResponse.json(
      { board: mapBoardRow(row), probe_ok: probeOk },
      { status: 201 },
    );
  } catch (err) {
    const message =
      err instanceof Error ? err.message : "Couldn't add job board.";
    return NextResponse.json({ error: message }, { status: 400 });
  }
}
