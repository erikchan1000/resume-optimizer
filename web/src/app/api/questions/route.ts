import { NextRequest, NextResponse } from "next/server";
import { query } from "@/lib/db";
import type { ApplicationStatus, SideQuestionRow } from "@/lib/types";

const ALLOWED_STATUSES = new Set(["open", "answered", "dismissed", "all"]);

export async function GET(request: NextRequest) {
  try {
    const { searchParams } = new URL(request.url);
    const status = searchParams.get("status")?.trim() || "open";
    if (!ALLOWED_STATUSES.has(status)) {
      return NextResponse.json(
        { error: `Invalid question status: ${status}.` },
        { status: 400 },
      );
    }

    const params: unknown[] = [];
    const whereClause =
      status === "all"
        ? ""
        : (() => {
            params.push(status);
            return `WHERE q.status = $1`;
          })();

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
       ORDER BY q.created_at ASC, q.id ASC`,
      params,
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

    return NextResponse.json({ items });
  } catch (err) {
    const message =
      err instanceof Error ? err.message : "Couldn't load side questions.";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
