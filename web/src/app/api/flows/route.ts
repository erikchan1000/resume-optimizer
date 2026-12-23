import { NextResponse } from "next/server";
import fs from "node:fs/promises";
import path from "node:path";
import { z } from "zod";
import { getRepoRoot } from "@/lib/db";
import type { StaticFlowSummary } from "@/lib/types";

const FlowCustomQuestionSchema = z.object({
  key: z.string().min(1),
  label: z.string().min(1),
  required: z.boolean().default(true),
});

const FlowStepSchema = z.object({
  id: z.string().min(1),
  action: z.string().min(1),
  selector: z.string().nullable().optional().default(null),
  fallback_selectors: z.array(z.string()).optional().default([]),
  frame_url: z.string().nullable().optional().default(null),
  value: z.union([z.string(), z.boolean(), z.null()]).optional().default(null),
  trigger_selector: z.string().nullable().optional().default(null),
  option_selector: z.string().nullable().optional().default(null),
  optional: z.boolean().optional().default(false),
  timeout_ms: z.number().int().optional().default(8000),
});

const AtsFlowSchema = z.object({
  schema_version: z.literal(1).default(1),
  provider: z.string().min(1),
  company: z.string().min(1),
  description: z.string().optional().default(""),
  url_pattern: z.string().nullable().optional().default(null),
  default_frame_url: z.string().nullable().optional().default(null),
  verified_at: z.string().nullable().optional().default(null),
  custom_questions: z.array(FlowCustomQuestionSchema).optional().default([]),
  steps: z.array(FlowStepSchema).min(1),
});

export async function GET() {
  try {
    const repoRoot = getRepoRoot();
    const flowsDir = path.join(repoRoot, "flows");

    let providerEntries: string[] = [];
    try {
      const dirents = await fs.readdir(flowsDir, { withFileTypes: true });
      providerEntries = dirents
        .filter((d) => d.isDirectory())
        .map((d) => d.name)
        .sort();
    } catch {
      return NextResponse.json({ items: [] });
    }

    const items: StaticFlowSummary[] = [];

    for (const providerDir of providerEntries) {
      const fullProviderDir = path.join(flowsDir, providerDir);
      const files = (await fs.readdir(fullProviderDir))
        .filter((f) => f.endsWith(".json"))
        .sort();

      for (const fileName of files) {
        const absPath = path.join(fullProviderDir, fileName);
        const relPath = path.relative(repoRoot, absPath);
        const raw = await fs.readFile(absPath, "utf8");
        const parsed = AtsFlowSchema.parse(JSON.parse(raw));

        items.push({
          id: `${parsed.provider}/${fileName.replace(/\.json$/, "")}`,
          file_path: relPath,
          provider: parsed.provider,
          company: parsed.company,
          description: parsed.description,
          url_pattern: parsed.url_pattern,
          default_frame_url: parsed.default_frame_url,
          verified_at: parsed.verified_at,
          step_count: parsed.steps.length,
          custom_questions: parsed.custom_questions,
          steps: parsed.steps,
        });
      }
    }

    return NextResponse.json({ items });
  } catch (err) {
    const message = err instanceof Error ? err.message : "Couldn't load static flows.";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
