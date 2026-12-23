import { NextRequest, NextResponse } from "next/server";
import { z } from "zod";
import { withTransaction } from "@/lib/db";

const AnswerQuestionSchema = z.object({
  answer: z.string().trim().min(1).optional(),
  dismiss: z.boolean().optional().default(false),
  unblock_if_ready: z.boolean().optional().default(true),
});

export async function POST(
  request: NextRequest,
  context: { params: Promise<{ id: string }> },
) {
  try {
    const { id: rawId } = await context.params;
    const id = Number(rawId);
    if (!Number.isInteger(id) || id <= 0) {
      return NextResponse.json({ error: "Invalid question ID." }, { status: 400 });
    }

    const body = await request.json().catch(() => null);
    const parsed = AnswerQuestionSchema.safeParse(body);
    if (!parsed.success) {
      return NextResponse.json(
        { error: "Provide an answer or set dismiss=true." },
        { status: 400 },
      );
    }

    const { answer, dismiss, unblock_if_ready } = parsed.data;
    if (!dismiss && !answer) {
      return NextResponse.json(
        { error: "Answer text cannot be empty." },
        { status: 400 },
      );
    }

    const result = await withTransaction(async (client) => {
      const qRes = await client.query<{
        id: string;
        application_id: string;
        question: string;
      }>(
        `SELECT id::text, application_id::text, question
         FROM side_questions
         WHERE id = $1
         FOR UPDATE`,
        [id],
      );
      if (qRes.rows.length === 0) {
        return null;
      }

      const appId = Number(qRes.rows[0].application_id);
      const nextStatus = dismiss ? "dismissed" : "answered";

      await client.query(
        `UPDATE side_questions
         SET status = $1,
             answer = $2,
             answered_at = now()
         WHERE id = $3`,
        [nextStatus, answer ?? null, id],
      );

      await client.query(
        `INSERT INTO application_events (application_id, event_type, actor, payload)
         VALUES ($1, 'side_question_resolved', 'web_ui', $2::jsonb)`,
        [
          appId,
          JSON.stringify({
            question_id: id,
            status: nextStatus,
            answer: answer ?? null,
          }),
        ],
      );

      let transitionedToVerified = false;
      if (unblock_if_ready) {
        const remaining = await client.query<{ cnt: string }>(
          `SELECT COUNT(*)::text AS cnt
           FROM side_questions
           WHERE application_id = $1 AND status = 'open'`,
          [appId],
        );
        if (Number(remaining.rows[0]?.cnt ?? 0) === 0) {
          const appRow = await client.query<{ status: string }>(
            `SELECT status FROM applications WHERE id = $1 FOR UPDATE`,
            [appId],
          );
          if (appRow.rows[0]?.status === "blocked") {
            await client.query(
              `UPDATE applications
               SET status = 'verified', updated_at = now()
               WHERE id = $1`,
              [appId],
            );
            await client.query(
              `INSERT INTO application_events (application_id, event_type, actor, payload)
               VALUES ($1, 'status_changed', 'web_ui', $2::jsonb)`,
              [
                appId,
                JSON.stringify({
                  from_status: "blocked",
                  to_status: "verified",
                  reason: "all_side_questions_resolved",
                }),
              ],
            );
            transitionedToVerified = true;
          }
        }
      }

      return {
        id,
        application_id: appId,
        status: nextStatus,
        transitioned_to_verified: transitionedToVerified,
      };
    });

    if (!result) {
      return NextResponse.json(
        { error: `Question #${id} was not found.` },
        { status: 404 },
      );
    }

    return NextResponse.json(result);
  } catch (err) {
    const message =
      err instanceof Error ? err.message : "Couldn't save question answer.";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
