"use client";

import { useCallback, useEffect, useState } from "react";
import type { SideQuestionRow, SideQuestionStatus } from "@/lib/types";
import { formatDateTime, formatJobId, formatQuestionCategory } from "./format";

interface QuestionsViewProps {
  onOpenApplication: (jobId: number) => void;
  onMutated: () => void;
}

const QUESTION_TABS: ReadonlyArray<{ id: SideQuestionStatus; label: string }> = [
  { id: "open", label: "Open" },
  { id: "answered", label: "Answered" },
  { id: "dismissed", label: "Dismissed" },
];

export function QuestionsView({ onOpenApplication, onMutated }: QuestionsViewProps) {
  const [statusTab, setStatusTab] = useState<SideQuestionStatus>("open");
  const [questions, setQuestions] = useState<SideQuestionRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [focusedId, setFocusedId] = useState<number | null>(null);
  const [drafts, setDrafts] = useState<Record<number, string>>({});
  const [submittingId, setSubmittingId] = useState<number | null>(null);
  const [rowErrors, setRowErrors] = useState<Record<number, string>>({});

  const loadQuestions = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetch(`/api/questions?status=${statusTab}`);
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.error || "Couldn't load questions.");
      }
      const data = (await res.json()) as { items: SideQuestionRow[] };
      setQuestions(data.items);
      setFocusedId(data.items[0]?.id ?? null);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Couldn't load questions.");
    } finally {
      setLoading(false);
    }
  }, [statusTab]);

  useEffect(() => {
    void loadQuestions();
  }, [loadQuestions]);

  async function handleSubmitAnswer(question: SideQuestionRow, dismiss = false) {
    if (submittingId !== null) return;
    const answerText = (drafts[question.id] ?? "").trim();

    if (!dismiss && !answerText) {
      setRowErrors((prev) => ({
        ...prev,
        [question.id]: "Enter an answer before submitting.",
      }));
      return;
    }

    setSubmittingId(question.id);
    setRowErrors((prev) => {
      const next = { ...prev };
      delete next[question.id];
      return next;
    });

    try {
      const res = await fetch(`/api/questions/${question.id}/answer`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...(dismiss ? {} : { answer: answerText }),
          dismiss,
          unblock_if_ready: true,
        }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.error || "Couldn't submit answer.");
      }
      await loadQuestions();
      onMutated();
    } catch (err: unknown) {
      setRowErrors((prev) => ({
        ...prev,
        [question.id]: err instanceof Error ? err.message : "Couldn't submit answer.",
      }));
    } finally {
      setSubmittingId(null);
    }
  }

  return (
    <div className="flex h-full min-w-0 flex-1 flex-col overflow-hidden">
      <header className="flex h-12 shrink-0 items-center justify-between border-b border-[var(--border-line)] px-6">
        <h1 className="text-[16px] font-semibold leading-6 text-[var(--ink-primary)]">
          Questions
        </h1>
      </header>

      <div
        className="flex h-10 shrink-0 items-center gap-5 border-b border-[var(--border-line)] px-6"
        role="tablist"
        aria-label="Question status"
      >
        {QUESTION_TABS.map((tab) => {
          const active = statusTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => setStatusTab(tab.id)}
              className={`relative flex h-10 items-center text-[13px] leading-5 transition-colors ${
                active
                  ? "font-medium text-[var(--ink-primary)]"
                  : "text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
              }`}
            >
              {tab.label}
              {active ? (
                <span className="absolute inset-x-0 bottom-0 h-[2px] bg-[var(--accent-primary)]" />
              ) : null}
            </button>
          );
        })}
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto">
        {error ? (
          <div className="flex flex-col items-start gap-3 px-6 py-8">
            <p className="text-[13px] leading-5 text-[var(--status-crimson)]">{error}</p>
            <button
              type="button"
              onClick={() => void loadQuestions()}
              className="js-btn-secondary"
            >
              Retry
            </button>
          </div>
        ) : loading ? (
          <div className="divide-y divide-[var(--border-line)] px-6 py-2">
            {Array.from({ length: 4 }).map((_, idx) => (
              <div key={idx} className="space-y-2 py-4">
                <div className="h-4 w-48 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
                <div className="h-4 w-3/4 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
              </div>
            ))}
          </div>
        ) : questions.length === 0 ? (
          <div className="px-6 py-12">
            <p className="text-[14px] font-medium leading-5 text-[var(--ink-primary)]">
              {statusTab === "open"
                ? "No open questions"
                : statusTab === "answered"
                  ? "No answered questions"
                  : "No dismissed questions"}
            </p>
          </div>
        ) : (
          <div className="divide-y divide-[var(--border-line)]">
            {questions.map((q) => {
              const isPrimaryRow = statusTab === "open" && focusedId === q.id;
              const isUrgent =
                q.status === "open" &&
                (q.category === "blocker" || q.category === "missing_profile");
              return (
                <article
                  key={q.id}
                  onClick={() => setFocusedId(q.id)}
                  className={`flex flex-col gap-3 px-6 py-4 transition-colors ${
                    isPrimaryRow ? "bg-[var(--surface-subtle)]" : "bg-[var(--surface-canvas)]"
                  }`}
                >
                  <div className="flex flex-wrap items-center justify-between gap-3 text-[12px] leading-4">
                    <div className="flex items-center gap-3">
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onOpenApplication(q.job_id);
                        }}
                        className="font-mono font-medium text-[var(--accent-primary)] hover:underline"
                      >
                        {formatJobId(q.job_id)}
                      </button>
                      <span className="font-medium text-[var(--ink-primary)]">{q.company}</span>
                      <span className="text-[var(--ink-secondary)]">{q.title}</span>
                    </div>

                    <div className="flex items-center gap-4">
                      <span
                        className={
                          isUrgent
                            ? "font-medium text-[var(--status-amber)]"
                            : "text-[var(--ink-secondary)]"
                        }
                      >
                        {formatQuestionCategory(q.category)}
                      </span>
                      <span className="tabular-nums text-[var(--ink-secondary)]">
                        {formatDateTime(q.created_at)}
                      </span>
                    </div>
                  </div>

                  <p className="max-w-[780px] text-[14px] font-medium leading-5 text-[var(--ink-primary)]">
                    {q.question}
                  </p>

                  {q.status === "open" ? (
                    <div className="flex max-w-[780px] flex-col gap-2">
                      <div className="flex items-center gap-2">
                        <input
                          type="text"
                          value={drafts[q.id] ?? ""}
                          onFocus={() => setFocusedId(q.id)}
                          onChange={(e) =>
                            setDrafts((prev) => ({ ...prev, [q.id]: e.target.value }))
                          }
                          placeholder="Type answer"
                          aria-label={`Answer for ${q.company}`}
                          className="js-input flex-1"
                        />
                        <button
                          type="button"
                          onClick={() => void handleSubmitAnswer(q, false)}
                          className={isPrimaryRow ? "js-btn-primary" : "js-btn-secondary"}
                        >
                          {submittingId === q.id ? "Saving" : "Submit answer"}
                        </button>
                        <button
                          type="button"
                          onClick={() => void handleSubmitAnswer(q, true)}
                          className="js-btn-ghost"
                        >
                          Dismiss
                        </button>
                      </div>
                      {rowErrors[q.id] ? (
                        <p className="text-[12px] leading-4 text-[var(--status-crimson)]">
                          {rowErrors[q.id]}
                        </p>
                      ) : null}
                    </div>
                  ) : q.answer ? (
                    <div className="max-w-[780px] text-[13px] leading-5 text-[var(--ink-secondary)]">
                      {q.answer}
                    </div>
                  ) : null}
                </article>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
