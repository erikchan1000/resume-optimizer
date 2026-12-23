import { NextRequest, NextResponse } from "next/server";
import { query } from "@/lib/db";
import type { LessonKind, LessonRow, LessonStatus } from "@/lib/types";

const ALLOWED_STATUSES = new Set(["candidate", "adopted", "retired", "all"]);

export async function GET(request: NextRequest) {
  try {
    const { searchParams } = new URL(request.url);
    const status = searchParams.get("status")?.trim() || "all";
    if (!ALLOWED_STATUSES.has(status)) {
      return NextResponse.json(
        { error: `Invalid lesson status: ${status}.` },
        { status: 400 },
      );
    }

    const params: unknown[] = [];
    const whereClause =
      status === "all"
        ? ""
        : (() => {
            params.push(status);
            return `WHERE status = $1`;
          })();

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
       ORDER BY support_count DESC, updated_at DESC, id DESC`,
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

    return NextResponse.json({ items });
  } catch (err) {
    const message =
      err instanceof Error ? err.message : "Couldn't load lessons.";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
