import { NextRequest, NextResponse } from "next/server";
import { z } from "zod";
import { queryOne } from "@/lib/db";
import type { CandidateAchievement } from "@/lib/types";

const PatchAchievementSchema = z.object({
  title: z.string().trim().min(1, "Title cannot be empty.").optional(),
  project_or_company: z
    .string()
    .trim()
    .min(1, "Project or company cannot be empty.")
    .optional(),
  timeframe: z.string().trim().optional(),
  category: z.string().trim().min(1, "Category cannot be empty.").optional(),
  summary: z.string().trim().min(1, "Summary cannot be empty.").optional(),
  technical_details: z.string().trim().optional(),
  impact: z.string().trim().optional(),
  truth_caveats: z.string().trim().optional(),
  tags: z.array(z.string().trim().min(1)).optional(),
  source_ref: z.string().trim().optional(),
});

interface AchievementDbRow {
  id: string;
  slug: string;
  title: string;
  project_or_company: string;
  timeframe: string;
  category: string;
  summary: string;
  technical_details: string;
  impact: string;
  truth_caveats: string;
  tags: string[];
  source_ref: string;
  created_at: string;
  updated_at: string;
}

function mapAchievementRow(r: AchievementDbRow): CandidateAchievement {
  return {
    id: Number(r.id),
    slug: r.slug,
    title: r.title,
    project_or_company: r.project_or_company,
    timeframe: r.timeframe,
    category: r.category,
    summary: r.summary,
    technical_details: r.technical_details,
    impact: r.impact,
    truth_caveats: r.truth_caveats,
    tags: r.tags,
    source_ref: r.source_ref,
    created_at: r.created_at,
    updated_at: r.updated_at,
  };
}

export async function PATCH(
  request: NextRequest,
  context: { params: Promise<{ id: string }> },
) {
  try {
    const { id: rawId } = await context.params;
    const id = Number(rawId);
    if (!Number.isInteger(id) || id <= 0) {
      return NextResponse.json(
        { error: "Invalid achievement ID." },
        { status: 400 },
      );
    }

    const body = await request.json().catch(() => null);
    const parsed = PatchAchievementSchema.safeParse(body);
    if (!parsed.success) {
      const msg =
        parsed.error.issues[0]?.message || "Couldn't update achievement.";
      return NextResponse.json({ error: msg }, { status: 400 });
    }

    const data = parsed.data;
    const setClauses: string[] = [];
    const values: unknown[] = [];

    function pushTextField(column: string, value: string | undefined) {
      if (value !== undefined) {
        values.push(value);
        setClauses.push(`${column} = $${values.length}`);
      }
    }

    pushTextField("title", data.title);
    pushTextField("project_or_company", data.project_or_company);
    pushTextField("timeframe", data.timeframe);
    pushTextField("category", data.category);
    pushTextField("summary", data.summary);
    pushTextField("technical_details", data.technical_details);
    pushTextField("impact", data.impact);
    pushTextField("truth_caveats", data.truth_caveats);
    if (data.tags !== undefined) {
      values.push(JSON.stringify(data.tags));
      setClauses.push(`tags = $${values.length}::jsonb`);
    }
    pushTextField("source_ref", data.source_ref);

    if (setClauses.length === 0) {
      return NextResponse.json(
        { error: "Provide at least one field to update." },
        { status: 400 },
      );
    }

    setClauses.push("updated_at = now()");
    values.push(id);

    const row = await queryOne<AchievementDbRow>(
      `UPDATE candidate_achievements
       SET ${setClauses.join(", ")}
       WHERE id = $${values.length}
       RETURNING id::text, slug, title, project_or_company, timeframe, category,
                 summary, technical_details, impact, truth_caveats, tags,
                 source_ref, created_at, updated_at`,
      values,
    );

    if (!row) {
      return NextResponse.json(
        { error: `Achievement #${id} was not found.` },
        { status: 404 },
      );
    }

    return NextResponse.json(mapAchievementRow(row));
  } catch (err) {
    const message =
      err instanceof Error ? err.message : "Couldn't update achievement.";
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
      return NextResponse.json(
        { error: "Invalid achievement ID." },
        { status: 400 },
      );
    }

    const deleted = await queryOne<{ id: string }>(
      `DELETE FROM candidate_achievements WHERE id = $1 RETURNING id::text`,
      [id],
    );

    if (!deleted) {
      return NextResponse.json(
        { error: `Achievement #${id} was not found.` },
        { status: 404 },
      );
    }

    return NextResponse.json({ ok: true, id: Number(deleted.id) });
  } catch (err) {
    const message =
      err instanceof Error ? err.message : "Couldn't delete achievement.";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
