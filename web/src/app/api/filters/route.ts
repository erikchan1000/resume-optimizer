import { NextRequest, NextResponse } from "next/server";
import { z } from "zod";
import { queryOne, withTransaction } from "@/lib/db";
import type { TargetingFilterConfig } from "@/lib/types";

const TargetingFilterSchema = z.object({
  name: z.string().trim().min(1).default("default"),
  is_active: z.boolean().default(true),
  include_titles: z.array(z.string().trim().min(1)).default([]),
  exclude_titles: z.array(z.string().trim().min(1)).default([]),
  preferred_locations: z.array(z.string().trim().min(1)).default([]),
  exclude_locations: z.array(z.string().trim().min(1)).default([]),
  allow_remote: z.boolean().default(true),
  company_blocklist: z.array(z.string().trim().min(1)).default([]),
  priority_companies: z.array(z.string().trim().min(1)).default([]),
  must_have_keywords: z.array(z.string().trim().min(1)).default([]),
  nice_to_have_keywords: z.array(z.string().trim().min(1)).default([]),
  min_triage_score: z.number().min(0).max(10).default(7.0),
  reapply_cooldown_days: z.number().int().min(0).max(3650).default(90),
  max_applications_per_day: z.number().int().min(1).max(500).default(15),
  max_per_host_per_hour: z.number().int().min(1).max(500).default(20),
  min_host_delay_seconds: z.number().min(0).max(60).default(1.5),
  submit_default_mode: z.enum(["dry-run", "stage", "auto"]).default("stage"),
  source: z.enum(["manual", "yaml_seed", "resume_auto"]).default("manual"),
  seed_role_text: z.string().nullable().optional().default(null),
});

interface FilterDbRow {
  id: string;
  name: string;
  is_active: boolean;
  include_titles: string[];
  exclude_titles: string[];
  preferred_locations: string[];
  exclude_locations: string[];
  allow_remote: boolean;
  company_blocklist: string[];
  priority_companies: string[];
  must_have_keywords: string[];
  nice_to_have_keywords: string[];
  min_triage_score: string;
  reapply_cooldown_days: number;
  max_applications_per_day: number;
  max_per_host_per_hour: number;
  min_host_delay_seconds: number;
  submit_default_mode: "dry-run" | "stage" | "auto";
  source: "manual" | "yaml_seed" | "resume_auto";
  seed_role_text: string | null;
  updated_at: string;
}

function mapFilterRow(r: FilterDbRow): TargetingFilterConfig {
  return {
    id: Number(r.id),
    name: r.name,
    is_active: r.is_active,
    include_titles: r.include_titles ?? [],
    exclude_titles: r.exclude_titles ?? [],
    preferred_locations: r.preferred_locations ?? [],
    exclude_locations: r.exclude_locations ?? [],
    allow_remote: r.allow_remote,
    company_blocklist: r.company_blocklist ?? [],
    priority_companies: r.priority_companies ?? [],
    must_have_keywords: r.must_have_keywords ?? [],
    nice_to_have_keywords: r.nice_to_have_keywords ?? [],
    min_triage_score: Number(r.min_triage_score),
    reapply_cooldown_days: r.reapply_cooldown_days,
    max_applications_per_day: r.max_applications_per_day,
    max_per_host_per_hour: r.max_per_host_per_hour,
    min_host_delay_seconds: r.min_host_delay_seconds,
    submit_default_mode: r.submit_default_mode,
    source: r.source,
    seed_role_text: r.seed_role_text,
    updated_at: r.updated_at,
  };
}

export async function GET() {
  try {
    const row = await queryOne<FilterDbRow>(
      `SELECT id::text, name, is_active, include_titles, exclude_titles,
              preferred_locations, exclude_locations, allow_remote,
              company_blocklist, priority_companies, must_have_keywords,
              nice_to_have_keywords, min_triage_score::text,
              reapply_cooldown_days, max_applications_per_day,
              max_per_host_per_hour, min_host_delay_seconds,
              submit_default_mode, source, seed_role_text, updated_at
       FROM targeting_filters
       WHERE is_active = true
       ORDER BY updated_at DESC, id DESC
       LIMIT 1`,
    );

    if (!row) {
      return NextResponse.json(
        { error: "No active targeting filter found in PostgreSQL." },
        { status: 404 },
      );
    }

    return NextResponse.json({ filter: mapFilterRow(row) });
  } catch (err) {
    const message =
      err instanceof Error ? err.message : "Couldn't load targeting filters.";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}

export async function PUT(request: NextRequest) {
  try {
    const body = await request.json().catch(() => null);
    const parsed = TargetingFilterSchema.safeParse(body);
    if (!parsed.success) {
      return NextResponse.json(
        { error: "Couldn't save filter. Check all fields and try again." },
        { status: 400 },
      );
    }

    const f = parsed.data;
    const saved = await withTransaction(async (client) => {
      if (f.is_active) {
        await client.query(
          `UPDATE targeting_filters SET is_active = false WHERE name <> $1 AND is_active = true`,
          [f.name],
        );
      }

      const res = await client.query<FilterDbRow>(
        `INSERT INTO targeting_filters (
           name, is_active, include_titles, exclude_titles,
           preferred_locations, exclude_locations, allow_remote,
           company_blocklist, priority_companies, must_have_keywords,
           nice_to_have_keywords, min_triage_score, reapply_cooldown_days,
           max_applications_per_day, max_per_host_per_hour,
           min_host_delay_seconds, submit_default_mode, source, seed_role_text,
           updated_at
         )
         VALUES (
           $1, $2, $3::jsonb, $4::jsonb,
           $5::jsonb, $6::jsonb, $7,
           $8::jsonb, $9::jsonb, $10::jsonb,
           $11::jsonb, $12, $13,
           $14, $15,
           $16, $17, $18, $19,
           now()
         )
         ON CONFLICT (name) DO UPDATE SET
           is_active = EXCLUDED.is_active,
           include_titles = EXCLUDED.include_titles,
           exclude_titles = EXCLUDED.exclude_titles,
           preferred_locations = EXCLUDED.preferred_locations,
           exclude_locations = EXCLUDED.exclude_locations,
           allow_remote = EXCLUDED.allow_remote,
           company_blocklist = EXCLUDED.company_blocklist,
           priority_companies = EXCLUDED.priority_companies,
           must_have_keywords = EXCLUDED.must_have_keywords,
           nice_to_have_keywords = EXCLUDED.nice_to_have_keywords,
           min_triage_score = EXCLUDED.min_triage_score,
           reapply_cooldown_days = EXCLUDED.reapply_cooldown_days,
           max_applications_per_day = EXCLUDED.max_applications_per_day,
           max_per_host_per_hour = EXCLUDED.max_per_host_per_hour,
           min_host_delay_seconds = EXCLUDED.min_host_delay_seconds,
           submit_default_mode = EXCLUDED.submit_default_mode,
           source = EXCLUDED.source,
           seed_role_text = EXCLUDED.seed_role_text,
           updated_at = now()
         RETURNING id::text, name, is_active, include_titles, exclude_titles,
                   preferred_locations, exclude_locations, allow_remote,
                   company_blocklist, priority_companies, must_have_keywords,
                   nice_to_have_keywords, min_triage_score::text,
                   reapply_cooldown_days, max_applications_per_day,
                   max_per_host_per_hour, min_host_delay_seconds,
                   submit_default_mode, source, seed_role_text, updated_at`,
        [
          f.name,
          f.is_active,
          JSON.stringify(f.include_titles),
          JSON.stringify(f.exclude_titles),
          JSON.stringify(f.preferred_locations),
          JSON.stringify(f.exclude_locations),
          f.allow_remote,
          JSON.stringify(f.company_blocklist),
          JSON.stringify(f.priority_companies),
          JSON.stringify(f.must_have_keywords),
          JSON.stringify(f.nice_to_have_keywords),
          f.min_triage_score,
          f.reapply_cooldown_days,
          f.max_applications_per_day,
          f.max_per_host_per_hour,
          f.min_host_delay_seconds,
          f.submit_default_mode,
          f.source,
          f.seed_role_text,
        ],
      );
      return mapFilterRow(res.rows[0]);
    });

    return NextResponse.json({ filter: saved });
  } catch (err) {
    const message =
      err instanceof Error ? err.message : "Couldn't save filter.";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
