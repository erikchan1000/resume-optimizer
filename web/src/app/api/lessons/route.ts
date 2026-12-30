import { NextRequest, NextResponse } from "next/server";
import { query } from "@/lib/db";
import { buildOrderBy, parseSortParams, type SortColumnSpec } from "@/lib/sorting";
import type {
  LessonKind,
  LessonRow,
  LessonSortKey,
  LessonStatus,
} from "@/lib/types";

const ALLOWED_STATUSES = new Set(["candidate", "adopted", "retired", "all"]);
const ALLOWED_KINDS = new Set(["positive", "negative", "caution", "all"]);

const SORT_MAP: Readonly<Record<LessonSortKey, SortColumnSpec>> = {
  cue: { expr: "LOWER(cue)" },
  action: { expr: "LOWER(action)" },
  scope: { expr: "LOWER(COALESCE(scope_company, ''))" },
  kind: { expr: "kind" },
  support: { expr: "support_count" },
  status: { expr: "status" },
  updated: { expr: "updated_at", nullable: true },
};

export async function GET(request: NextRequest) {
  try {
    const { searchParams } = new URL(request.url);
    const status = searchParams.get("status")?.trim() || "all";
    const kind = searchParams.get("kind")?.trim() || "all";
    const q = searchParams.get("q")?.trim() || "";

    if (!ALLOWED_STATUSES.has(status)) {
      return NextResponse.json(
        { error: `Invalid lesson status: "${status}".` },
        { status: 400 },
      );
    }
    if (!ALLOWED_KINDS.has(kind)) {
      return NextResponse.json(
        { error: `Invalid lesson kind: "${kind}".` },
        { status: 400 },
      );
    }

    const sort = parseSortParams(searchParams, SORT_MAP, "updated", "desc");
    if (!sort.ok) {
      return NextResponse.json({ error: sort.error }, { status: 400 });
    }

    const conditions: string[] = [];
    const params: unknown[] = [];

    if (status !== "all") {
      params.push(status);
      conditions.push(`status = $${params.length}`);
    }
    if (kind !== "all") {
      params.push(kind);
      conditions.push(`kind = $${params.length}`);
    }
    if (q) {
      params.push(`%${q}%`);
      const idx = params.length;
      conditions.push(
        `(cue ILIKE $${idx} OR action ILIKE $${idx} OR COALESCE(scope_company, '') ILIKE $${idx})`,
      );
    }

    const whereClause =
      conditions.length > 0 ? `WHERE ${conditions.join(" AND ")}` : "";
    const orderByClause = buildOrderBy(
      SORT_MAP[sort.sortBy],
      sort.sortDir,
      "id DESC",
    );

    const rows = await query<{
      id: string;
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
    }>(
      `SELECT id::text, dedupe_key, kind, scope_company, cue, action,
              evidence_refs, support_count, status, created_at, updated_at
       FROM lessons
       ${whereClause}
       ${orderByClause}`,
      params,
    );

    const items: LessonRow[] = rows.rows.map((r) => ({
      id: Number(r.id),
      dedupe_key: r.dedupe_key,
      kind: r.kind,
      scope_company: r.scope_company,
      cue: r.cue,
      action: r.action,
      evidence_refs: r.evidence_refs ?? [],
      support_count: r.support_count,
      status: r.status,
      created_at: r.created_at,
      updated_at: r.updated_at,
    }));

    return NextResponse.json({
      items,
      total: items.length,
      sortBy: sort.sortBy,
      sortDir: sort.sortDir,
    });
  } catch (err) {
    const message =
      err instanceof Error ? err.message : "Couldn't load lessons.";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
