"use client";

import { Fragment, useCallback, useEffect, useState } from "react";
import { ChevronDown, ChevronRight, RotateCcw, Search } from "lucide-react";
import { nextSortState } from "@/lib/sorting";
import type {
  FlowSortKey,
  LessonRow,
  LessonSortKey,
  LessonStatus,
  SortDir,
  StaticFlowSummary,
} from "@/lib/types";
import { SortableHeader } from "./SortableHeader";
import {
  formatDate,
  formatLessonKind,
  formatLessonStatus,
  formatProvider,
} from "./format";

type SubTab = "flows" | "lessons";

const FLOW_PROVIDERS = [
  { value: "all", label: "All providers" },
  { value: "ashby", label: "Ashby" },
  { value: "greenhouse", label: "Greenhouse" },
  { value: "lever", label: "Lever" },
  { value: "workable", label: "Workable" },
  { value: "rippling", label: "Rippling" },
  { value: "smartrecruiters", label: "SmartRecruiters" },
  { value: "custom", label: "Custom" },
] as const;

export function FlowsLessonsView() {
  const [subTab, setSubTab] = useState<SubTab>("flows");

  const [flows, setFlows] = useState<StaticFlowSummary[]>([]);
  const [loadingFlows, setLoadingFlows] = useState(true);
  const [flowsError, setFlowsError] = useState<string | null>(null);
  const [expandedFlowId, setExpandedFlowId] = useState<string | null>(null);
  const [flowQuery, setFlowQuery] = useState("");
  const [debouncedFlowQuery, setDebouncedFlowQuery] = useState("");
  const [flowProvider, setFlowProvider] = useState("all");
  const [flowSortBy, setFlowSortBy] = useState<FlowSortKey>("verified");
  const [flowSortDir, setFlowSortDir] = useState<SortDir>("desc");

  const [lessons, setLessons] = useState<LessonRow[]>([]);
  const [loadingLessons, setLoadingLessons] = useState(true);
  const [lessonsError, setLessonsError] = useState<string | null>(null);
  const [lessonActionError, setLessonActionError] = useState<string | null>(null);
  const [lessonQuery, setLessonQuery] = useState("");
  const [debouncedLessonQuery, setDebouncedLessonQuery] = useState("");
  const [lessonStatusFilter, setLessonStatusFilter] = useState("all");
  const [lessonKindFilter, setLessonKindFilter] = useState("all");
  const [lessonSortBy, setLessonSortBy] = useState<LessonSortKey>("updated");
  const [lessonSortDir, setLessonSortDir] = useState<SortDir>("desc");

  useEffect(() => {
    const timer = setTimeout(() => setDebouncedFlowQuery(flowQuery.trim()), 180);
    return () => clearTimeout(timer);
  }, [flowQuery]);

  useEffect(() => {
    const timer = setTimeout(() => setDebouncedLessonQuery(lessonQuery.trim()), 180);
    return () => clearTimeout(timer);
  }, [lessonQuery]);

  const loadFlows = useCallback(async () => {
    setLoadingFlows(true);
    setFlowsError(null);

    const params = new URLSearchParams();
    if (debouncedFlowQuery) params.set("q", debouncedFlowQuery);
    if (flowProvider !== "all") params.set("provider", flowProvider);
    params.set("sortBy", flowSortBy);
    params.set("sortDir", flowSortDir);

    try {
      const res = await fetch(`/api/flows?${params.toString()}`);
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.error || "Couldn't load static flows.");
      }
      const data = (await res.json()) as { items: StaticFlowSummary[] };
      setFlows(data.items);
    } catch (err: unknown) {
      setFlowsError(err instanceof Error ? err.message : "Couldn't load static flows.");
    } finally {
      setLoadingFlows(false);
    }
  }, [debouncedFlowQuery, flowProvider, flowSortBy, flowSortDir]);

  const loadLessons = useCallback(async () => {
    setLoadingLessons(true);
    setLessonsError(null);

    const params = new URLSearchParams();
    if (debouncedLessonQuery) params.set("q", debouncedLessonQuery);
    if (lessonStatusFilter !== "all") params.set("status", lessonStatusFilter);
    if (lessonKindFilter !== "all") params.set("kind", lessonKindFilter);
    params.set("sortBy", lessonSortBy);
    params.set("sortDir", lessonSortDir);

    try {
      const res = await fetch(`/api/lessons?${params.toString()}`);
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.error || "Couldn't load lessons.");
      }
      const data = (await res.json()) as { items: LessonRow[] };
      setLessons(data.items);
    } catch (err: unknown) {
      setLessonsError(err instanceof Error ? err.message : "Couldn't load lessons.");
    } finally {
      setLoadingLessons(false);
    }
  }, [
    debouncedLessonQuery,
    lessonStatusFilter,
    lessonKindFilter,
    lessonSortBy,
    lessonSortDir,
  ]);

  useEffect(() => {
    void loadFlows();
  }, [loadFlows]);

  useEffect(() => {
    void loadLessons();
  }, [loadLessons]);

  const handleFlowSort = useCallback(
    (key: FlowSortKey, defaultDir: SortDir) => {
      const next = nextSortState(flowSortBy, flowSortDir, key, defaultDir);
      setFlowSortBy(next.sortBy);
      setFlowSortDir(next.sortDir);
    },
    [flowSortBy, flowSortDir],
  );

  const handleLessonSort = useCallback(
    (key: LessonSortKey, defaultDir: SortDir) => {
      const next = nextSortState(lessonSortBy, lessonSortDir, key, defaultDir);
      setLessonSortBy(next.sortBy);
      setLessonSortDir(next.sortDir);
    },
    [lessonSortBy, lessonSortDir],
  );

  async function handleUpdateLessonStatus(lesson: LessonRow, nextStatus: LessonStatus) {
    setLessonActionError(null);
    const prevStatus = lesson.status;
    setLessons((prev) =>
      prev.map((l) => (l.id === lesson.id ? { ...l, status: nextStatus } : l)),
    );

    try {
      const res = await fetch(`/api/lessons/${lesson.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: nextStatus }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.error || "Couldn't update lesson.");
      }
    } catch (err: unknown) {
      setLessons((prev) =>
        prev.map((l) => (l.id === lesson.id ? { ...l, status: prevStatus } : l)),
      );
      setLessonActionError(err instanceof Error ? err.message : "Couldn't update lesson.");
    }
  }

  const hasFlowFilters = debouncedFlowQuery.length > 0 || flowProvider !== "all";
  const hasLessonFilters =
    debouncedLessonQuery.length > 0 ||
    lessonStatusFilter !== "all" ||
    lessonKindFilter !== "all";

  return (
    <div className="flex h-full min-w-0 flex-1 flex-col overflow-hidden">
      <header className="flex h-12 shrink-0 items-center justify-between border-b border-[var(--border-line)] px-6">
        <h1 className="text-[16px] font-semibold leading-6 text-[var(--ink-primary)]">
          Flows &amp; lessons
        </h1>
      </header>

      <div
        className="flex h-10 shrink-0 items-center gap-5 border-b border-[var(--border-line)] px-6"
        role="tablist"
        aria-label="Automation library"
      >
        {(
          [
            { id: "flows", label: "Static flows" },
            { id: "lessons", label: "Lessons" },
          ] as const
        ).map((tab) => {
          const active = subTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => setSubTab(tab.id)}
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

      {subTab === "flows" ? (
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
                value={flowQuery}
                onChange={(e) => setFlowQuery(e.target.value)}
                placeholder="Search provider, company, URL"
                aria-label="Search static flows"
                className="js-input h-8 w-[240px] pl-8 text-[12px]"
              />
            </div>

            <select
              value={flowProvider}
              onChange={(e) => setFlowProvider(e.target.value)}
              aria-label="Filter flows by provider"
              className="js-input h-8 text-[12px]"
            >
              {FLOW_PROVIDERS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>

            {hasFlowFilters ? (
              <button
                type="button"
                onClick={() => {
                  setFlowQuery("");
                  setDebouncedFlowQuery("");
                  setFlowProvider("all");
                }}
                className="js-btn-ghost h-8 text-[12px]"
              >
                <RotateCcw className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                <span>Reset</span>
              </button>
            ) : null}
          </div>

          {!loadingFlows && !flowsError ? (
            <span className="tabular-nums text-[12px] leading-4 text-[var(--ink-secondary)]">
              {flows.length.toLocaleString()} {flows.length === 1 ? "flow" : "flows"}
            </span>
          ) : null}
        </div>
      ) : (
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
                value={lessonQuery}
                onChange={(e) => setLessonQuery(e.target.value)}
                placeholder="Search cue, action, scope"
                aria-label="Search lessons"
                className="js-input h-8 w-[240px] pl-8 text-[12px]"
              />
            </div>

            <select
              value={lessonStatusFilter}
              onChange={(e) => setLessonStatusFilter(e.target.value)}
              aria-label="Filter lessons by status"
              className="js-input h-8 text-[12px]"
            >
              <option value="all">All statuses</option>
              <option value="candidate">Candidate</option>
              <option value="adopted">Adopted</option>
              <option value="retired">Retired</option>
            </select>

            <select
              value={lessonKindFilter}
              onChange={(e) => setLessonKindFilter(e.target.value)}
              aria-label="Filter lessons by kind"
              className="js-input h-8 text-[12px]"
            >
              <option value="all">All kinds</option>
              <option value="positive">Positive</option>
              <option value="negative">Negative</option>
              <option value="caution">Caution</option>
            </select>

            {hasLessonFilters ? (
              <button
                type="button"
                onClick={() => {
                  setLessonQuery("");
                  setDebouncedLessonQuery("");
                  setLessonStatusFilter("all");
                  setLessonKindFilter("all");
                }}
                className="js-btn-ghost h-8 text-[12px]"
              >
                <RotateCcw className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                <span>Reset</span>
              </button>
            ) : null}
          </div>

          {!loadingLessons && !lessonsError ? (
            <span className="tabular-nums text-[12px] leading-4 text-[var(--ink-secondary)]">
              {lessons.length.toLocaleString()} {lessons.length === 1 ? "lesson" : "lessons"}
            </span>
          ) : null}
        </div>
      )}

      <div className="min-h-0 flex-1 overflow-auto">
        {subTab === "flows" ? (
          flowsError ? (
            <div className="flex flex-col items-start gap-3 px-6 py-8">
              <p className="text-[13px] leading-5 text-[var(--status-crimson)]">{flowsError}</p>
              <button type="button" onClick={() => void loadFlows()} className="js-btn-secondary">
                Retry
              </button>
            </div>
          ) : loadingFlows ? (
            <div className="divide-y divide-[var(--border-line)] px-6 py-2">
              {Array.from({ length: 4 }).map((_, idx) => (
                <div key={idx} className="flex h-10 items-center gap-4">
                  <div className="h-3.5 w-24 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
                  <div className="h-3.5 w-32 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
                  <div className="h-3.5 flex-1 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
                </div>
              ))}
            </div>
          ) : flows.length === 0 ? (
            <div className="flex flex-col items-start gap-3 px-6 py-12">
              <p className="text-[14px] font-medium leading-5 text-[var(--ink-primary)]">
                {hasFlowFilters ? "No matching static flows" : "No static flows saved"}
              </p>
              {hasFlowFilters ? (
                <button
                  type="button"
                  onClick={() => {
                    setFlowQuery("");
                    setDebouncedFlowQuery("");
                    setFlowProvider("all");
                  }}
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
                  <th className="w-10 pl-6 pr-2 font-medium" aria-label="Expand" />
                  <SortableHeader
                    label="Provider"
                    sortKey="provider"
                    activeSortBy={flowSortBy}
                    activeSortDir={flowSortDir}
                    onSort={handleFlowSort}
                    defaultDir="asc"
                    className="w-[140px] px-3"
                  />
                  <SortableHeader
                    label="Company"
                    sortKey="company"
                    activeSortBy={flowSortBy}
                    activeSortDir={flowSortDir}
                    onSort={handleFlowSort}
                    defaultDir="asc"
                    className="w-[180px] px-3"
                  />
                  <SortableHeader
                    label="URL pattern"
                    sortKey="url_pattern"
                    activeSortBy={flowSortBy}
                    activeSortDir={flowSortDir}
                    onSort={handleFlowSort}
                    defaultDir="asc"
                    className="px-3"
                  />
                  <SortableHeader
                    label="Steps"
                    sortKey="steps"
                    activeSortBy={flowSortBy}
                    activeSortDir={flowSortDir}
                    onSort={handleFlowSort}
                    defaultDir="desc"
                    align="right"
                    className="w-[84px] px-3"
                  />
                  <SortableHeader
                    label="Custom fields"
                    sortKey="custom_fields"
                    activeSortBy={flowSortBy}
                    activeSortDir={flowSortDir}
                    onSort={handleFlowSort}
                    defaultDir="desc"
                    align="right"
                    className="w-[124px] px-3"
                  />
                  <SortableHeader
                    label="Verified"
                    sortKey="verified"
                    activeSortBy={flowSortBy}
                    activeSortDir={flowSortDir}
                    onSort={handleFlowSort}
                    defaultDir="desc"
                    align="right"
                    className="w-[112px] pl-3 pr-6"
                  />
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-line)]">
                {flows.map((flow) => {
                  const expanded = expandedFlowId === flow.id;
                  return (
                    <Fragment key={flow.id}>
                      <tr
                        onClick={() => setExpandedFlowId(expanded ? null : flow.id)}
                        className={`h-10 cursor-pointer text-[13px] leading-5 transition-colors ${
                          expanded
                            ? "bg-[var(--surface-selected)]"
                            : "hover:bg-[var(--surface-subtle)]"
                        }`}
                      >
                        <td className="pl-6 pr-2 text-[var(--ink-secondary)]">
                          {expanded ? (
                            <ChevronDown className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                          ) : (
                            <ChevronRight className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                          )}
                        </td>
                        <td className="px-3 font-medium text-[var(--ink-primary)]">
                          {formatProvider(flow.provider)}
                        </td>
                        <td className="px-3 text-[var(--ink-primary)]">
                          {flow.company === "_default" ? "Default" : flow.company}
                        </td>
                        <td className="max-w-[300px] truncate px-3 font-mono text-[12px] leading-4 text-[var(--ink-secondary)]">
                          {flow.url_pattern || flow.file_path}
                        </td>
                        <td className="tabular-nums px-3 text-right text-[var(--ink-primary)]">
                          {flow.step_count}
                        </td>
                        <td className="tabular-nums px-3 text-right text-[var(--ink-secondary)]">
                          {flow.custom_questions.length}
                        </td>
                        <td className="tabular-nums pl-3 pr-6 text-right text-[var(--ink-secondary)]">
                          {formatDate(flow.verified_at)}
                        </td>
                      </tr>

                      {expanded ? (
                        <tr className="bg-[var(--surface-subtle)]">
                          <td colSpan={7} className="px-6 py-4">
                            <table className="w-full border-collapse text-left">
                              <thead>
                                <tr className="h-8 border-b border-[var(--border-line)] text-[12px] font-medium leading-4 text-[var(--ink-secondary)]">
                                  <th className="w-10 pr-3 font-medium">#</th>
                                  <th className="w-[144px] px-3 font-medium">Action</th>
                                  <th className="px-3 font-medium">Selector</th>
                                  <th className="w-[240px] px-3 font-medium">Value template</th>
                                  <th className="w-[96px] pl-3 text-right font-medium">Timeout</th>
                                </tr>
                              </thead>
                              <tbody className="divide-y divide-[var(--border-line)]">
                                {flow.steps.map((step, index) => (
                                  <tr key={step.id} className="h-9 text-[12px] leading-4">
                                    <td className="tabular-nums pr-3 text-[var(--ink-muted)]">
                                      {index + 1}
                                    </td>
                                    <td className="px-3 font-mono font-medium text-[var(--ink-primary)]">
                                      {step.action}
                                    </td>
                                    <td className="max-w-[360px] truncate px-3 font-mono text-[var(--ink-primary)]">
                                      {step.selector ?? ""}
                                    </td>
                                    <td className="max-w-[240px] truncate px-3 font-mono text-[var(--ink-secondary)]">
                                      {step.value === null || step.value === undefined
                                        ? ""
                                        : String(step.value)}
                                    </td>
                                    <td className="tabular-nums pl-3 text-right text-[var(--ink-secondary)]">
                                      {step.timeout_ms} ms
                                    </td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </td>
                        </tr>
                      ) : null}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          )
        ) : (
          <>
            {lessonActionError ? (
              <div className="border-b border-[var(--border-line)] px-6 py-3 text-[13px] leading-5 text-[var(--status-crimson)]">
                {lessonActionError}
              </div>
            ) : null}

            {lessonsError ? (
              <div className="flex flex-col items-start gap-3 px-6 py-8">
                <p className="text-[13px] leading-5 text-[var(--status-crimson)]">
                  {lessonsError}
                </p>
                <button
                  type="button"
                  onClick={() => void loadLessons()}
                  className="js-btn-secondary"
                >
                  Retry
                </button>
              </div>
            ) : loadingLessons ? (
              <div className="divide-y divide-[var(--border-line)] px-6 py-2">
                {Array.from({ length: 4 }).map((_, idx) => (
                  <div key={idx} className="flex h-12 items-center gap-4">
                    <div className="h-3.5 w-48 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
                    <div className="h-3.5 flex-1 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
                  </div>
                ))}
              </div>
            ) : lessons.length === 0 ? (
              <div className="flex flex-col items-start gap-3 px-6 py-12">
                <p className="text-[14px] font-medium leading-5 text-[var(--ink-primary)]">
                  {hasLessonFilters ? "No matching lessons" : "No lessons recorded"}
                </p>
                {hasLessonFilters ? (
                  <button
                    type="button"
                    onClick={() => {
                      setLessonQuery("");
                      setDebouncedLessonQuery("");
                      setLessonStatusFilter("all");
                      setLessonKindFilter("all");
                    }}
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
                      label="Cue"
                      sortKey="cue"
                      activeSortBy={lessonSortBy}
                      activeSortDir={lessonSortDir}
                      onSort={handleLessonSort}
                      defaultDir="asc"
                      className="w-[220px] pl-6 pr-3"
                    />
                    <SortableHeader
                      label="Action"
                      sortKey="action"
                      activeSortBy={lessonSortBy}
                      activeSortDir={lessonSortDir}
                      onSort={handleLessonSort}
                      defaultDir="asc"
                      className="px-3"
                    />
                    <SortableHeader
                      label="Scope"
                      sortKey="scope"
                      activeSortBy={lessonSortBy}
                      activeSortDir={lessonSortDir}
                      onSort={handleLessonSort}
                      defaultDir="asc"
                      className="w-[116px] px-3"
                    />
                    <SortableHeader
                      label="Kind"
                      sortKey="kind"
                      activeSortBy={lessonSortBy}
                      activeSortDir={lessonSortDir}
                      onSort={handleLessonSort}
                      defaultDir="asc"
                      className="w-[92px] px-3"
                    />
                    <SortableHeader
                      label="Support"
                      sortKey="support"
                      activeSortBy={lessonSortBy}
                      activeSortDir={lessonSortDir}
                      onSort={handleLessonSort}
                      defaultDir="desc"
                      align="right"
                      className="w-[88px] px-3"
                    />
                    <SortableHeader
                      label="Status"
                      sortKey="status"
                      activeSortBy={lessonSortBy}
                      activeSortDir={lessonSortDir}
                      onSort={handleLessonSort}
                      defaultDir="asc"
                      className="w-[96px] px-3"
                    />
                    <SortableHeader
                      label="Updated"
                      sortKey="updated"
                      activeSortBy={lessonSortBy}
                      activeSortDir={lessonSortDir}
                      onSort={handleLessonSort}
                      defaultDir="desc"
                      align="right"
                      className="w-[104px] px-3"
                    />
                    <th className="w-[132px] pl-3 pr-6 text-right font-medium">Decision</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-line)]">
                  {lessons.map((lesson) => (
                    <tr
                      key={lesson.id}
                      className="text-[13px] leading-5 transition-colors hover:bg-[var(--surface-subtle)]"
                    >
                      <td className="py-3 pl-6 pr-3 align-top font-medium text-[var(--ink-primary)]">
                        {lesson.cue}
                      </td>
                      <td className="py-3 px-3 align-top text-[var(--ink-primary)]">
                        {lesson.action}
                      </td>
                      <td className="py-3 px-3 align-top text-[var(--ink-secondary)]">
                        {lesson.scope_company || "Global"}
                      </td>
                      <td
                        className={`py-3 px-3 align-top font-medium ${
                          lesson.kind === "caution"
                            ? "text-[var(--status-amber)]"
                            : lesson.kind === "negative"
                              ? "text-[var(--status-crimson)]"
                              : "text-[var(--status-emerald)]"
                        }`}
                      >
                        {formatLessonKind(lesson.kind)}
                      </td>
                      <td className="tabular-nums py-3 px-3 text-right align-top text-[var(--ink-primary)]">
                        {lesson.support_count}
                      </td>
                      <td className="py-3 px-3 align-top text-[var(--ink-secondary)]">
                        {formatLessonStatus(lesson.status)}
                      </td>
                      <td className="tabular-nums whitespace-nowrap py-3 px-3 text-right align-top text-[var(--ink-secondary)]">
                        {formatDate(lesson.updated_at)}
                      </td>
                      <td className="py-3 pl-3 pr-6 text-right align-top">
                        <div className="inline-flex items-center gap-1">
                          {lesson.status !== "adopted" ? (
                            <button
                              type="button"
                              onClick={() => void handleUpdateLessonStatus(lesson, "adopted")}
                              className="js-btn-ghost"
                            >
                              Adopt
                            </button>
                          ) : null}
                          {lesson.status !== "retired" ? (
                            <button
                              type="button"
                              onClick={() => void handleUpdateLessonStatus(lesson, "retired")}
                              className="js-btn-ghost"
                            >
                              Retire
                            </button>
                          ) : null}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </>
        )}
      </div>
    </div>
  );
}
