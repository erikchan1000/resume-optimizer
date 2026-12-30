import { NextRequest, NextResponse } from "next/server";
import fs from "node:fs/promises";
import path from "node:path";
import { z } from "zod";
import { getRepoRoot } from "@/lib/db";
import { parseSortParams } from "@/lib/sorting";
import type { FlowSortKey, SortDir, StaticFlowSummary } from "@/lib/types";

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

const FLOW_SORT_MAP: Readonly<Record<FlowSortKey, true>> = {
  provider: true,
  company: true,
  url_pattern: true,
  steps: true,
  custom_fields: true,
  verified: true,
};

function compareFlows(
  a: StaticFlowSummary,
  b: StaticFlowSummary,
  sortBy: FlowSortKey,
  sortDir: SortDir,
): number {
  const dir = sortDir === "asc" ? 1 : -1;
  let cmp = 0;

  switch (sortBy) {
    case "provider":
      cmp = a.provider.toLowerCase().localeCompare(b.provider.toLowerCase()) * dir;
      break;
    case "company":
      cmp = a.company.toLowerCase().localeCompare(b.company.toLowerCase()) * dir;
      break;
    case "url_pattern": {
      const aVal = (a.url_pattern || a.file_path).toLowerCase();
      const bVal = (b.url_pattern || b.file_path).toLowerCase();
      cmp = aVal.localeCompare(bVal) * dir;
      break;
    }
    case "steps":
      cmp = (a.step_count - b.step_count) * dir;
      break;
    case "custom_fields":
      cmp = (a.custom_questions.length - b.custom_questions.length) * dir;
      break;
    case "verified": {
      const aTime = a.verified_at ? Date.parse(a.verified_at) : Number.NaN;
      const bTime = b.verified_at ? Date.parse(b.verified_at) : Number.NaN;
      const aValid = Number.isFinite(aTime);
      const bValid = Number.isFinite(bTime);
      if (aValid && bValid) {
        cmp = (aTime - bTime) * dir;
      } else if (aValid !== bValid) {
        return aValid ? -1 : 1; // NULLS LAST
      }
      break;
    }
  }

  return cmp !== 0 ? cmp : a.id.localeCompare(b.id);
}

export async function GET(request: NextRequest) {
  try {
    const { searchParams } = new URL(request.url);
    const q = searchParams.get("q")?.trim().toLowerCase() || "";
    const provider = searchParams.get("provider")?.trim().toLowerCase() || "";

    const sort = parseSortParams(searchParams, FLOW_SORT_MAP, "verified", "desc");
    if (!sort.ok) {
      return NextResponse.json({ error: sort.error }, { status: 400 });
    }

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
      return NextResponse.json({
        items: [],
        total: 0,
        sortBy: sort.sortBy,
        sortDir: sort.sortDir,
      });
    }

    let items: StaticFlowSummary[] = [];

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

    if (provider && provider !== "all") {
      items = items.filter((item) => item.provider.toLowerCase() === provider);
    }
    if (q) {
      items = items.filter(
        (item) =>
          item.provider.toLowerCase().includes(q) ||
          item.company.toLowerCase().includes(q) ||
          item.file_path.toLowerCase().includes(q) ||
          (item.url_pattern?.toLowerCase().includes(q) ?? false) ||
          item.description.toLowerCase().includes(q),
      );
    }

    items.sort((a, b) => compareFlows(a, b, sort.sortBy, sort.sortDir));

    return NextResponse.json({
      items,
      total: items.length,
      sortBy: sort.sortBy,
      sortDir: sort.sortDir,
    });
  } catch (err) {
    const message = err instanceof Error ? err.message : "Couldn't load static flows.";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
