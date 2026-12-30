import { NextRequest, NextResponse } from "next/server";
import { query, queryOne } from "@/lib/db";
import {
  buildOrderBy,
  parsePagination,
  parseSortParams,
  type SortColumnSpec,
} from "@/lib/sorting";
import type {
  ApplicationStatus,
  QuestionSortKey,
  SideQuestionRow,
} from "@/lib/types";

const ALLOWED_STATUSES = new Set(["open", "answered", "dismissed", "all"]);
const ALLOWED_CATEGORIES = new Set([
  "missing_profile",
  "custom_question",
  "blocker",
  "approval",
  "all",
]);

const SORT_MAP: Readonly<Record<QuestionSortKey, SortColumnSpec>> = {
  job_id: { expr: "a.job_id" },
  company: { expr: "LOWER(c.name)" },
  title: { expr: "LOWER(j.title)" },
  category: { expr: "q.category" },
  status: { expr: "q.status" },
  created: { expr: "q.created_at", nullable: true },
  answered: { expr: "q.answered_at", nullable: true },
};

export async function GET(request: NextRequest) {
  try {
    const { searchParams } = new URL(request.url);
    const status = searchParams.get("status")?.trim() || "open";
    const category = searchParams.get("category")?.trim() || "all";
    const q = searchParams.get("q")?.trim() || "";

    if (!ALLOWED_STATUSES.has(status)) {
      return NextResponse.json(
        { error: `Invalid question status: "${status}".` },
        { status: 400 },
      );
    }
    if (!ALLOWED_CATEGORIES.has(category)) {
      return NextResponse.json(
        { error: `Invalid question category: "${category}".` },
        { status: 400 },
      );
    }

    const sort = parseSortParams(searchParams, SORT_MAP, "created", "desc");
    if (!sort.ok) {
      return NextResponse.json({ error: sort.error }, { status: 400 });
    }

    const pagination = parsePagination(searchParams, 100, 200);
    if (!pagination.ok) {
      return NextResponse.json({ error: pagination.error }, { status: 400 });
    }

    const conditions: string[] = [];
    const params: unknown[] = [];

    if (status !== "all") {
      params.push(status);
      conditions.push(`q.status = $${params.length}`);
    }
    if (category !== "all") {
      params.push(category);
      conditions.push(`q.category = $${params.length}`);
    }
    if (q) {
      params.push(`%${q}%`);
      const idx = params.length;
      conditions.push(
        `(a.job_id::text ILIKE $${idx} OR c.name ILIKE $${idx} OR j.title ILIKE $${idx} OR q.question ILIKE $${idx} OR COALESCE(q.answer, '') ILIKE $${idx})`,
      );
    }

    const whereClause =
      conditions.length > 0 ? `WHERE ${conditions.join(" AND ")}` : "";

    const countRow = await queryOne<{ cnt: string }>(
      `SELECT COUNT(*)::text AS cnt
       FROM side_questions q
       JOIN applications a ON a.id = q.application_id
       JOIN jobs j ON j.id = a.job_id
       JOIN companies c ON c.id = j.company_id
       ${whereClause}`,
      params,
    );

    const orderByClause = buildOrderBy(
      SORT_MAP[sort.sortBy],
      sort.sortDir,
      "q.id DESC",
    );

    const listParams = [...params, pagination.limit, pagination.offset];
    const limitIdx = params.length + 1;
    const offsetIdx = params.length + 2;

    const rows = await query<{
      id: string;
      application_id: string;
      job_id: string;
      company: string;
      title: string;
      application_status: ApplicationStatus;
      category: SideQuestionRow["category"];
      question: string;
      context: Record<string, unknown>;
      status: SideQuestionRow["status"];
      answer: string | null;
      created_at: string;
      answered_at: string | null;
    }>(
      `SELECT q.id::text,
              q.application_id::text,
              a.job_id::text,
              c.name AS company,
              j.title,
              a.status AS application_status,
              q.category,
              q.question,
              q.context,
              q.status,
              q.answer,
              q.created_at,
              q.answered_at
       FROM side_questions q
       JOIN applications a ON a.id = q.application_id
       JOIN jobs j ON j.id = a.job_id
       JOIN companies c ON c.id = j.company_id
       ${whereClause}
       ${orderByClause}
       LIMIT $${limitIdx} OFFSET $${offsetIdx}`,
      listParams,
    );

    const items: SideQuestionRow[] = rows.rows.map((r) => ({
      id: Number(r.id),
      application_id: Number(r.application_id),
      job_id: Number(r.job_id),
      company: r.company,
      title: r.title,
      application_status: r.application_status,
      category: r.category,
      question: r.question,
      context: r.context ?? {},
      status: r.status,
      answer: r.answer,
      created_at: r.created_at,
      answered_at: r.answered_at,
    }));

    return NextResponse.json({
      items,
      total: Number(countRow?.cnt ?? 0),
      limit: pagination.limit,
      offset: pagination.offset,
      sortBy: sort.sortBy,
      sortDir: sort.sortDir,
    });
  } catch (err) {
    const message =
      err instanceof Error ? err.message : "Couldn't load side questions.";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
