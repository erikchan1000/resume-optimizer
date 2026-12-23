import { NextRequest, NextResponse } from "next/server";
import { z } from "zod";
import { withTransaction } from "@/lib/db";
import {
  canonicalizeUrl,
  companyTitleFingerprint,
  detectBoardFromUrl,
  urlHash,
} from "@/lib/dedupe";
import { runDedupeCheck } from "@/lib/dedupe-query";

const CreateJobSchema = z.object({
  url: z.string().trim().min(1, "Job URL is required."),
  company: z.string().trim().min(1, "Company name is required."),
  title: z.string().trim().min(1, "Job title is required."),
  location: z.string().trim().optional().default("United States"),
  jd_text: z.string().trim().optional().default(""),
  apply_url: z.string().trim().optional(),
});

function slugify(value: string): string {
  const cleaned = value
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
  return cleaned || "item";
}

export async function POST(request: NextRequest) {
  try {
    const body = await request.json().catch(() => null);
    const parsed = CreateJobSchema.safeParse(body);
    if (!parsed.success) {
      const msg = parsed.error.issues[0]?.message || "Invalid job payload.";
      return NextResponse.json({ error: msg }, { status: 400 });
    }

    const { url, company, title, location, jd_text, apply_url } = parsed.data;
    const canonicalUrl = canonicalizeUrl(url);
    const canonicalUrlHash = urlHash(canonicalUrl);
    const canonicalApply = apply_url ? canonicalizeUrl(apply_url) : canonicalUrl;
    const canonicalApplyHash = urlHash(canonicalApply);
    const companyTitleKey = companyTitleFingerprint(company, title);
    const detected = detectBoardFromUrl(canonicalUrl, company);

    const existing = await runDedupeCheck({
      url: canonicalUrl,
      company,
      title,
    });
    if (existing.duplicate) {
      return NextResponse.json(
        {
          error: `Duplicate job already exists (matched by ${existing.matched_by}).`,
          existing,
        },
        { status: 409 },
      );
    }

    const created = await withTransaction(async (client) => {
      const companySlug = slugify(company);
      const compRes = await client.query<{ id: string }>(
        `INSERT INTO companies (name, slug, ats_provider, ats_slug)
         VALUES ($1, $2, $3, $4)
         ON CONFLICT (slug) DO UPDATE SET name = EXCLUDED.name
         RETURNING id::text`,
        [company, companySlug, detected.provider, detected.slug],
      );
      const companyId = Number(compRes.rows[0].id);

      const dedupeKey = `manual:${canonicalUrlHash.slice(0, 16)}`;
      const jobRes = await client.query<{ id: string }>(
        `INSERT INTO jobs (
           company_id, dedupe_key, provider, external_id, title, location,
           url, apply_url, canonical_url, canonical_url_hash,
           canonical_apply_url, canonical_apply_url_hash, company_title_key,
           jd_text, raw_metadata
         )
         VALUES ($1, $2, $3, NULL, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14::jsonb)
         RETURNING id::text`,
        [
          companyId,
          dedupeKey,
          detected.provider,
          title,
          location,
          url,
          canonicalApply,
          canonicalUrl,
          canonicalUrlHash,
          canonicalApply,
          canonicalApplyHash,
          companyTitleKey,
          jd_text,
          JSON.stringify({ source: "web_manual_add" }),
        ],
      );
      const jobId = Number(jobRes.rows[0].id);
      const appSlug = `${companySlug}-${slugify(title).slice(0, 32)}-${jobId}`;
      const runDir = `runs/${appSlug}`;

      const appRes = await client.query<{ id: string }>(
        `INSERT INTO applications (
           job_id, slug, status, scope_allowed, scope_reasons, run_dir
         )
         VALUES ($1, $2, 'discovered', true, '["manual_add"]'::jsonb, $3)
         RETURNING id::text`,
        [jobId, appSlug, runDir],
      );
      const appId = Number(appRes.rows[0].id);

      await client.query(
        `INSERT INTO application_events (application_id, event_type, actor, payload)
         VALUES ($1, 'discovered', 'web_ui', $2::jsonb)`,
        [appId, JSON.stringify({ source: "manual_add", url: canonicalUrl })],
      );

      return { job_id: jobId, application_id: appId, slug: appSlug };
    });

    return NextResponse.json(created, { status: 201 });
  } catch (err) {
    const message = err instanceof Error ? err.message : "Couldn't create job.";
    return NextResponse.json({ error: message }, { status: 400 });
  }
}
