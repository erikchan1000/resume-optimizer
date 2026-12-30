"use client";

import { Fragment, useCallback, useEffect, useState } from "react";
import { RotateCcw, Search } from "lucide-react";
import { nextSortState } from "@/lib/sorting";
import type {
  QuestionSortKey,
  SideQuestionRow,
  SideQuestionStatus,
  SortDir,
} from "@/lib/types";
import { PaginationBar } from "./PaginationBar";
import { SortableHeader } from "./SortableHeader";
import { formatDateTime, formatJobId, formatQuestionCategory } from "./format";

type StatusTabKey = SideQuestionStatus | "all";

const PAGE_SIZE = 100;

interface QuestionsViewProps {
  onOpenApplication: (jobId: number) => void;
  onMutated: () => void;
}

const QUESTION_TABS: ReadonlyArray<{ id: StatusTabKey; label: string }> = [
  { id: "open", label: "Open" },
  { id: "answered", label: "Answered" },
  { id: "dismissed", label: "Dismissed" },
  { id: "all", label: "All" },
];

const CATEGORY_OPTIONS = [
  { value: "all", label: "All categories" },
  { value: "missing_profile", label: "Missing profile" },
  { value: "custom_question", label: "Custom question" },
  { value: "blocker", label: "Blocker" },
  { value: "approval", label: "Approval" },
] as const;

export function QuestionsView({ onOpenApplication, onMutated }: QuestionsViewProps) {
  const [statusTab, setStatusTab] = useState<StatusTabKey>("open");
  const [categoryFilter, setCategoryFilter] = useState("all");
  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [sortBy, setSortBy] = useState<QuestionSortKey>("created");
  const [sortDir, setSortDir] = useState<SortDir>("desc");
  const [offset, setOffset] = useState(0);

  const [questions, setQuestions] = useState<SideQuestionRow[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [focusedId, setFocusedId] = useState<number | null>(null);
  const [drafts, setDrafts] = useState<Record<number, string>>({});
  const [submittingId, setSubmittingId] = useState<number | null>(null);
  const [rowErrors, setRowErrors] = useState<Record<number, string>>({});

  useEffect(() => {
    const timer = setTimeout(() => {
      const next = query.trim();
      if (next !== debouncedQuery) {
        setDebouncedQuery(next);
        setOffset(0);
      }
    }, 180);
    return () => clearTimeout(timer);
  }, [query, debouncedQuery]);

  const loadQuestions = useCallback(async () => {
    setLoading(true);
    setError(null);

    const params = new URLSearchParams();
    params.set("status", statusTab);
    if (categoryFilter !== "all") params.set("category", categoryFilter);
    if (debouncedQuery) params.set("q", debouncedQuery);
    params.set("sortBy", sortBy);
    params.set("sortDir", sortDir);
    params.set("limit", String(PAGE_SIZE));
    params.set("offset", String(offset));

    try {
      const res = await fetch(`/api/questions?${params.toString()}`);
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.error || "Couldn't load questions.");
      }
      const data = (await res.json()) as { items: SideQuestionRow[]; total: number };
      setQuestions(data.items);
      setTotal(data.total);
      setFocusedId(data.items[0]?.id ?? null);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Couldn't load questions.");
    } finally {
      setLoading(false);
    }
  }, [statusTab, categoryFilter, debouncedQuery, sortBy, sortDir, offset]);

  useEffect(() => {
    void loadQuestions();
  }, [loadQuestions]);

  const handleSort = useCallback(
    (key: QuestionSortKey, defaultDir: SortDir) => {
      const next = nextSortState(sortBy, sortDir, key, defaultDir);
      setSortBy(next.sortBy);
      setSortDir(next.sortDir);
      setOffset(0);
    },
    [sortBy, sortDir],
  );

  const handleResetFilters = useCallback(() => {
    setStatusTab("open");
    setCategoryFilter("all");
    setQuery("");
    setDebouncedQuery("");
    setOffset(0);
  }, []);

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

  const hasFilters =
    statusTab !== "open" || categoryFilter !== "all" || debouncedQuery.length > 0;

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
              onClick={() => {
                setStatusTab(tab.id);
                setOffset(0);
              }}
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

      <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-[var(--border-line)] bg-[var(--surface-subtle)] px-6 py-2">
        <div className="flex flex-wrap items-center gap-2">
          <div className="relative">
            <Search
              className="pointer-events-none absolute left-2.5 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[var(--ink-muted)]"
              strokeWidth={1.75}
              aria-hidden="true"
            />
            <input
              type="search"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search job, company, question"
              aria-label="Search questions"
              className="js-input h-8 w-[240px] pl-8 text-[12px]"
            />
          </div>

          <select
            value={categoryFilter}
            onChange={(e) => {
              setCategoryFilter(e.target.value);
              setOffset(0);
            }}
            aria-label="Filter by category"
            className="js-input h-8 text-[12px]"
          >
            {CATEGORY_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>

          {hasFilters ? (
            <button
              type="button"
              onClick={handleResetFilters}
              className="js-btn-ghost h-8 text-[12px]"
            >
              <RotateCcw className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
              <span>Reset</span>
            </button>
          ) : null}
        </div>

        {!loading && !error ? (
          <span className="tabular-nums text-[12px] leading-4 text-[var(--ink-secondary)]">
            {total.toLocaleString()} {total === 1 ? "question" : "questions"}
          </span>
        ) : null}
      </div>

      <div className="min-h-0 flex-1 overflow-auto">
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
          <div className="flex flex-col items-start gap-3 px-6 py-12">
            <p className="text-[14px] font-medium leading-5 text-[var(--ink-primary)]">
              {hasFilters
                ? "No matching questions"
                : statusTab === "open"
                  ? "No open questions"
                  : statusTab === "answered"
                    ? "No answered questions"
                    : statusTab === "dismissed"
                      ? "No dismissed questions"
                      : "No questions yet"}
            </p>
            {hasFilters ? (
              <button
                type="button"
                onClick={handleResetFilters}
                className="js-btn-secondary"
              >
                Reset filters
              </button>
            ) : null}
          </div>
        ) : (
          <table className="w-full border-collapse text-left">
            <thead className="sticky top-0 z-10 bg-[var(--surface-subtle)]">
              <tr className="h-9 border-b border-[var(--border-line)] text-[12px] font-medium leading-4 text-[var(--ink-secondary)]">
                <SortableHeader
                  label="Job"
                  sortKey="job_id"
                  activeSortBy={sortBy}
                  activeSortDir={sortDir}
                  onSort={handleSort}
                  defaultDir="desc"
                  className="w-[84px] pl-6 pr-3"
                />
                <SortableHeader
                  label="Company"
                  sortKey="company"
                  activeSortBy={sortBy}
                  activeSortDir={sortDir}
                  onSort={handleSort}
                  defaultDir="asc"
                  className="w-[160px] px-3"
                />
                <SortableHeader
                  label="Role"
                  sortKey="title"
                  activeSortBy={sortBy}
                  activeSortDir={sortDir}
                  onSort={handleSort}
                  defaultDir="asc"
                  className="px-3"
                />
                <SortableHeader
                  label="Category"
                  sortKey="category"
                  activeSortBy={sortBy}
                  activeSortDir={sortDir}
                  onSort={handleSort}
                  defaultDir="asc"
                  className="w-[144px] px-3"
                />
                <SortableHeader
                  label="Status"
                  sortKey="status"
                  activeSortBy={sortBy}
                  activeSortDir={sortDir}
                  onSort={handleSort}
                  defaultDir="asc"
                  className="w-[100px] px-3"
                />
                <SortableHeader
                  label="Created"
                  sortKey="created"
                  activeSortBy={sortBy}
                  activeSortDir={sortDir}
                  onSort={handleSort}
                  defaultDir="desc"
                  align="right"
                  className="w-[140px] pl-3 pr-6"
                />
              </tr>
            </thead>
            <tbody>
              {questions.map((q) => {
                const isPrimaryRow = q.status === "open" && focusedId === q.id;
                const isUrgent =
                  q.status === "open" &&
                  (q.category === "blocker" || q.category === "missing_profile");
                const rowBg = isPrimaryRow
                  ? "bg-[var(--surface-subtle)]"
                  : "bg-[var(--surface-canvas)]";

                return (
                  <Fragment key={q.id}>
                    <tr
                      onClick={() => setFocusedId(q.id)}
                      className={`text-[12px] leading-4 transition-colors ${rowBg}`}
                    >
                      <td className="pl-6 pr-3 pt-3.5 font-mono">
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            onOpenApplication(q.job_id);
                          }}
                          className="font-medium text-[var(--accent-primary)] hover:underline"
                        >
                          {formatJobId(q.job_id)}
                        </button>
                      </td>
                      <td className="max-w-[160px] truncate px-3 pt-3.5 font-medium text-[var(--ink-primary)]">
                        {q.company}
                      </td>
                      <td className="max-w-[320px] truncate px-3 pt-3.5 text-[var(--ink-secondary)]">
                        {q.title}
                      </td>
                      <td
                        className={`whitespace-nowrap px-3 pt-3.5 ${
                          isUrgent
                            ? "font-medium text-[var(--status-amber)]"
                            : "text-[var(--ink-secondary)]"
                        }`}
                      >
                        {formatQuestionCategory(q.category)}
                      </td>
                      <td className="whitespace-nowrap px-3 pt-3.5 capitalize text-[var(--ink-secondary)]">
                        {q.status}
                      </td>
                      <td className="tabular-nums whitespace-nowrap pl-3 pr-6 pt-3.5 text-right text-[var(--ink-secondary)]">
                        {formatDateTime(q.created_at)}
                      </td>
                    </tr>
                    <tr
                      onClick={() => setFocusedId(q.id)}
                      className={`border-b border-[var(--border-line)] transition-colors ${rowBg}`}
                    >
                      <td colSpan={6} className="px-6 pb-4 pt-2">
                        <div className="flex flex-col gap-2.5">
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
                                    setDrafts((prev) => ({
                                      ...prev,
                                      [q.id]: e.target.value,
                                    }))
                                  }
                                  placeholder="Type answer"
                                  aria-label={`Answer for ${q.company}`}
                                  className="js-input flex-1"
                                />
                                <button
                                  type="button"
                                  onClick={() => void handleSubmitAnswer(q, false)}
                                  className={
                                    isPrimaryRow ? "js-btn-primary" : "js-btn-secondary"
                                  }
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
                        </div>
                      </td>
                    </tr>
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        )}
      </div>

      {!loading && !error ? (
        <PaginationBar
          total={total}
          limit={PAGE_SIZE}
          offset={offset}
          onPageChange={setOffset}
          label="questions"
        />
      ) : null}
    </div>
  );
}
