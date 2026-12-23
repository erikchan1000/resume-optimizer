import { NextRequest, NextResponse } from "next/server";
import type { QueryResult, QueryResultRow } from "pg";
import { z } from "zod";
import { query, withTransaction } from "@/lib/db";
import type {
  CandidateAchievement,
  CandidateContextPrompt,
  CandidateContextResponse,
} from "@/lib/types";

const SinglePromptAnswerSchema = z.object({
  prompt_key: z.string().trim().min(1, "Prompt key is required."),
  answer: z.string(),
});

const PutContextSchema = z.union([
  SinglePromptAnswerSchema,
  z.object({
    answers: z
      .array(SinglePromptAnswerSchema)
      .min(1, "Provide at least one prompt answer."),
  }),
]);

type QueryFn = <T extends QueryResultRow = QueryResultRow>(
  text: string,
  params?: unknown[],
) => Promise<QueryResult<T>>;

interface PromptDbRow {
  id: string;
  prompt_key: string;
  category: string;
  question: string;
  rubric_guidance: string;
  evidence_hints: string[];
  answer: string;
  sort_order: number;
  updated_at: string;
}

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

class PromptNotFoundError extends Error {
  constructor(promptKey: string) {
    super(`Prompt '${promptKey}' was not found.`);
    this.name = "PromptNotFoundError";
  }
}

function mapPromptRow(r: PromptDbRow): CandidateContextPrompt {
  return {
    id: Number(r.id),
    prompt_key: r.prompt_key,
    category: r.category,
    question: r.question,
    rubric_guidance: r.rubric_guidance,
    evidence_hints: r.evidence_hints,
    answer: r.answer,
    sort_order: r.sort_order,
    updated_at: r.updated_at,
  };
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

async function loadCandidateContext(
  runQuery: QueryFn,
): Promise<CandidateContextResponse> {
  const [promptRows, achievementRows] = await Promise.all([
    runQuery<PromptDbRow>(
      `SELECT id::text, prompt_key, category, question, rubric_guidance,
              evidence_hints, answer, sort_order, updated_at
       FROM candidate_context_prompts
       ORDER BY sort_order ASC, id ASC`,
    ),
    runQuery<AchievementDbRow>(
      `SELECT id::text, slug, title, project_or_company, timeframe, category,
              summary, technical_details, impact, truth_caveats, tags,
              source_ref, created_at, updated_at
       FROM candidate_achievements
       ORDER BY id ASC`,
    ),
  ]);

  const prompts = promptRows.rows.map(mapPromptRow);
  const achievements = achievementRows.rows.map(mapAchievementRow);
  const answeredCount = prompts.filter((p) => p.answer.trim() !== "").length;

  return {
    answered_count: answeredCount,
    total_prompts: prompts.length,
    prompts,
    achievements,
  };
}

export async function GET() {
  try {
    const context = await loadCandidateContext(query);
    return NextResponse.json(context);
  } catch (err) {
    const message =
      err instanceof Error ? err.message : "Couldn't load profile context.";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}

export async function PUT(request: NextRequest) {
  try {
    const body = await request.json().catch(() => null);
    const parsed = PutContextSchema.safeParse(body);
    if (!parsed.success) {
      return NextResponse.json(
        { error: "Couldn't save prompt answer." },
        { status: 400 },
      );
    }

    const updates =
      "answers" in parsed.data ? parsed.data.answers : [parsed.data];

    const updated = await withTransaction(async (client) => {
      for (const item of updates) {
        const res = await client.query<{ id: string }>(
          `UPDATE candidate_context_prompts
           SET answer = $1, updated_at = now()
           WHERE prompt_key = $2
           RETURNING id::text`,
          [item.answer, item.prompt_key],
        );
        if (res.rowCount === 0) {
          throw new PromptNotFoundError(item.prompt_key);
        }
      }

      return loadCandidateContext((text, params) => client.query(text, params));
    });

    return NextResponse.json(updated);
  } catch (err) {
    if (err instanceof PromptNotFoundError) {
      return NextResponse.json({ error: err.message }, { status: 404 });
    }
    const message =
      err instanceof Error ? err.message : "Couldn't save prompt answer.";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
