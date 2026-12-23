import { NextRequest, NextResponse } from "next/server";
import { z } from "zod";
import { queryOne } from "@/lib/db";

const PatchBoardSchema = z.object({
  enabled: z.boolean(),
});

export async function PATCH(
  request: NextRequest,
  context: { params: Promise<{ id: string }> },
) {
  try {
    const { id: rawId } = await context.params;
    const id = Number(rawId);
    if (!Number.isInteger(id) || id <= 0) {
      return NextResponse.json({ error: "Invalid board ID." }, { status: 400 });
    }

    const body = await request.json().catch(() => null);
    const parsed = PatchBoardSchema.safeParse(body);
    if (!parsed.success) {
      return NextResponse.json(
        { error: "Provide enabled boolean." },
        { status: 400 },
      );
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
      `UPDATE job_boards
       SET enabled = $1, updated_at = now()
       WHERE id = $2
       RETURNING id::text, company, provider, slug, board_url, enabled, auto_detected,
                 last_synced_at, last_job_count, last_error, created_at, updated_at`,
      [parsed.data.enabled, id],
    );

    if (!row) {
      return NextResponse.json(
        { error: `Board #${id} was not found.` },
        { status: 404 },
      );
    }

    return NextResponse.json({
      board: {
        ...row,
        id: Number(row.id),
      },
    });
  } catch (err) {
    const message =
      err instanceof Error ? err.message : "Couldn't update job board.";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}

export async function DELETE(
  _request: NextRequest,
  context: { params: Promise<{ id: string }> },
) {
  try {
    const { id: rawId } = await context.params;
    const id = Number(rawId);
    if (!Number.isInteger(id) || id <= 0) {
      return NextResponse.json({ error: "Invalid board ID." }, { status: 400 });
    }

    const deleted = await queryOne<{ id: string }>(
      `DELETE FROM job_boards WHERE id = $1 RETURNING id::text`,
      [id],
    );

    if (!deleted) {
      return NextResponse.json(
        { error: `Board #${id} was not found.` },
        { status: 404 },
      );
    }

    return NextResponse.json({ deleted: true, id: Number(deleted.id) });
  } catch (err) {
    const message =
      err instanceof Error ? err.message : "Couldn't delete job board.";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
