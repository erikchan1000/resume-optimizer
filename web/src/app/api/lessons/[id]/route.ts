import { NextRequest, NextResponse } from "next/server";
import { z } from "zod";
import { queryOne } from "@/lib/db";
import type { LessonKind, LessonStatus } from "@/lib/types";

const PatchLessonSchema = z.object({
  status: z.enum(["candidate", "adopted", "retired"]),
});

export async function PATCH(
  request: NextRequest,
  context: { params: Promise<{ id: string }> },
) {
  try {
    const { id: rawId } = await context.params;
    const id = Number(rawId);
    if (!Number.isInteger(id) || id <= 0) {
      return NextResponse.json({ error: "Invalid lesson ID." }, { status: 400 });
    }

    const body = await request.json().catch(() => null);
    const parsed = PatchLessonSchema.safeParse(body);
    if (!parsed.success) {
      return NextResponse.json(
        { error: "Status must be candidate, adopted, or retired." },
        { status: 400 },
      );
    }

    const row = await queryOne<{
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
      `UPDATE lessons
       SET status = $1, updated_at = now()
       WHERE id = $2
       RETURNING id::text, dedupe_key, kind, scope_company, cue, action,
                 evidence_refs, support_count, status, created_at, updated_at`,
      [parsed.data.status, id],
    );

    if (!row) {
      return NextResponse.json(
        { error: `Lesson #${id} was not found.` },
        { status: 404 },
      );
    }

    return NextResponse.json({
      lesson: {
        ...row,
        id: Number(row.id),
      },
    });
  } catch (err) {
    const message =
      err instanceof Error ? err.message : "Couldn't update lesson.";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
