import { NextRequest, NextResponse } from "next/server";
import { z } from "zod";
import { query, withTransaction } from "@/lib/db";
import type { CandidateAchievement } from "@/lib/types";

const CreateAchievementSchema = z.object({
  title: z.string().trim().min(1, "Title is required."),
  project_or_company: z
    .string()
    .trim()
    .min(1, "Project or company is required."),
  timeframe: z.string().trim().optional().default(""),
  category: z.string().trim().min(1, "Category is required."),
  summary: z.string().trim().min(1, "Summary is required."),
  technical_details: z.string().trim().optional().default(""),
  impact: z.string().trim().optional().default(""),
  truth_caveats: z.string().trim().optional().default(""),
  tags: z.array(z.string().trim().min(1)).optional().default([]),
  source_ref: z.string().trim().optional().default(""),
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

function slugify(value: string): string {
  const cleaned = value
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return cleaned || "achievement";
}

export async function GET() {
  try {
    const rows = await query<AchievementDbRow>(
      `SELECT id::text, slug, title, project_or_company, timeframe, category,
              summary, technical_details, impact, truth_caveats, tags,
              source_ref, created_at, updated_at
       FROM candidate_achievements
       ORDER BY id ASC`,
    );

    return NextResponse.json({
      items: rows.rows.map(mapAchievementRow),
    });
  } catch (err) {
    const message =
      err instanceof Error ? err.message : "Couldn't load achievements.";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}

export async function POST(request: NextRequest) {
  try {
    const body = await request.json().catch(() => null);
    const parsed = CreateAchievementSchema.safeParse(body);
    if (!parsed.success) {
      const msg =
        parsed.error.issues[0]?.message || "Couldn't save achievement.";
      return NextResponse.json({ error: msg }, { status: 400 });
    }

    const data = parsed.data;
    const baseSlug =
      slugify(`${data.project_or_company}-${data.title}`)
        .slice(0, 80)
        .replace(/-+$/g, "") || "achievement";

    const created = await withTransaction(async (client) => {
      await client.query(`SELECT pg_advisory_xact_lock(8842101)`);

      const existing = await client.query<{ slug: string }>(
        `SELECT slug
         FROM candidate_achievements
         WHERE slug = $1 OR slug LIKE $2`,
        [baseSlug, `${baseSlug}-%`],
      );
      const taken = new Set(existing.rows.map((r) => r.slug));

      let slug = baseSlug;
      if (taken.has(slug)) {
        let suffix = 2;
        while (taken.has(`${baseSlug}-${suffix}`)) {
          suffix += 1;
        }
        slug = `${baseSlug}-${suffix}`;
      }

      const res = await client.query<AchievementDbRow>(
        `INSERT INTO candidate_achievements (
           slug, title, project_or_company, timeframe, category,
           summary, technical_details, impact, truth_caveats, tags,
           source_ref
         )
         VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10::jsonb, $11)
         RETURNING id::text, slug, title, project_or_company, timeframe, category,
                   summary, technical_details, impact, truth_caveats, tags,
                   source_ref, created_at, updated_at`,
        [
          slug,
          data.title,
          data.project_or_company,
          data.timeframe,
          data.category,
          data.summary,
          data.technical_details,
          data.impact,
          data.truth_caveats,
          JSON.stringify(data.tags),
          data.source_ref,
        ],
      );

      return mapAchievementRow(res.rows[0]);
    });

    return NextResponse.json(created, { status: 201 });
  } catch (err) {
    const message =
      err instanceof Error ? err.message : "Couldn't save achievement.";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
