"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { Columns3, RotateCcw, Search, Table2 } from "lucide-react";
import { nextSortState } from "@/lib/sorting";
import type {
  ApplicationDetail,
  ApplicationRow,
  ApplicationSortKey,
  ApplicationStatus,
  OverviewStats,
  SortDir,
} from "@/lib/types";
import { ApplicationInspector } from "./ApplicationInspector";
import { PaginationBar } from "./PaginationBar";
import { SortableHeader } from "./SortableHeader";
import { StatusGlyph } from "./StatusGlyph";
import {
  formatDate,
  formatJobId,
  formatProvider,
  formatScore,
  formatStatusLabel,
} from "./format";

type StatusFilterKey =
  | "active"
  | "triaged"
  | "verified"
  | "staged"
  | "applied"
  | "blocked"
  | "scoped_out";

type ViewMode = "table" | "board";

const PAGE_SIZE = 50;
const BOARD_LIMIT = 200;

const PROVIDER_OPTIONS = [
  { value: "all", label: "All ATS" },
  { value: "greenhouse", label: "Greenhouse" },
  { value: "ashby", label: "Ashby" },
  { value: "lever", label: "Lever" },
  { value: "workable", label: "Workable" },
  { value: "rippling", label: "Rippling" },
  { value: "smartrecruiters", label: "SmartRecruiters" },
  { value: "custom", label: "Custom" },
] as const;

const SCORE_OPTIONS = [
  { value: "all", label: "All scores" },
  { value: "7", label: "Score >= 7.0" },
  { value: "8", label: "Score >= 8.0" },
  { value: "9", label: "Score >= 9.0" },
] as const;

const LOCATION_OPTIONS = [
  { value: "all", label: "All locations" },
  { value: "california", label: "California" },
  { value: "remote", label: "Remote" },
  { value: "san francisco", label: "San Francisco" },
  { value: "new york", label: "New York" },
  { value: "united states", label: "United States" },
] as const;

interface ApplicationsViewProps {
  overview: OverviewStats | null;
  selectedJobId: number | null;
  onSelectJobId: (jobId: number | null) => void;
  onMutated: () => void;
  onNavigateBoards: () => void;
}

const FILTER_TABS: ReadonlyArray<{ id: StatusFilterKey; label: string }> = [
  { id: "active", label: "All active" },
  { id: "triaged", label: "Triaged" },
  { id: "verified", label: "Verified" },
  { id: "staged", label: "Staged" },
  { id: "applied", label: "Applied" },
  { id: "blocked", label: "Blocked" },
  { id: "scoped_out", label: "Scoped out" },
];

const BOARD_STAGES: ReadonlyArray<ApplicationStatus> = [
  "triaged",
  "tailored",
  "verified",
  "staged",
  "blocked",
  "applied",
  "interview",
  "offer",
];

function getTabCount(overview: OverviewStats | null, key: StatusFilterKey): number {
  if (!overview) return 0;
  const c = overview.status_counts;
  if (key === "active") {
    return (
      (c.discovered ?? 0) +
      (c.triaged ?? 0) +
      (c.tailored ?? 0) +
      (c.verified ?? 0) +
      (c.staged ?? 0) +
      (c.blocked ?? 0) +
      (c.applied ?? 0) +
      (c.interview ?? 0) +
      (c.offer ?? 0)
    );
  }
  return c[key] ?? 0;
}

export function ApplicationsView({
  overview,
  selectedJobId,
  onSelectJobId,
  onMutated,
  onNavigateBoards,
}: ApplicationsViewProps) {
  const [statusFilter, setStatusFilter] = useState<StatusFilterKey>("active");
  const [viewMode, setViewMode] = useState<ViewMode>("table");
  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [providerFilter, setProviderFilter] = useState("all");
  const [minScoreFilter, setMinScoreFilter] = useState("all");
  const [locationFilter, setLocationFilter] = useState("all");
  const [sortBy, setSortBy] = useState<ApplicationSortKey>("updated");
  const [sortDir, setSortDir] = useState<SortDir>("desc");
  const [offset, setOffset] = useState(0);

  const [items, setItems] = useState<ApplicationRow[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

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

  const effectiveLimit = viewMode === "board" ? BOARD_LIMIT : PAGE_SIZE;
  const effectiveOffset = viewMode === "board" ? 0 : offset;

  const loadApplications = useCallback(async () => {
    setLoading(true);
    setError(null);

    const params = new URLSearchParams();
    const effectiveFilter = viewMode === "board" ? "active" : statusFilter;
    params.set("status", effectiveFilter);
    if (debouncedQuery) {
      params.set("q", debouncedQuery);
    }
    if (providerFilter !== "all") {
      params.set("provider", providerFilter);
    }
    if (minScoreFilter !== "all") {
      params.set("minScore", minScoreFilter);
    }
    if (locationFilter !== "all") {
      params.set("location", locationFilter);
    }
    params.set("sortBy", sortBy);
    params.set("sortDir", sortDir);
    params.set("limit", String(effectiveLimit));
    params.set("offset", String(effectiveOffset));

    try {
      const res = await fetch(`/api/applications?${params.toString()}`);
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.error || "Couldn't load applications.");
      }
      const data = (await res.json()) as { items: ApplicationRow[]; total: number };
      setItems(data.items);
      setTotal(data.total);
    } catch (err: unknown) {
      setError(err instanceof Error ? err.message : "Couldn't load applications.");
    } finally {
      setLoading(false);
    }
  }, [
    statusFilter,
    debouncedQuery,
    providerFilter,
    minScoreFilter,
    locationFilter,
    sortBy,
    sortDir,
    viewMode,
    effectiveLimit,
    effectiveOffset,
  ]);

  useEffect(() => {
    void loadApplications();
  }, [loadApplications]);

  const handleSort = useCallback(
    (key: ApplicationSortKey, defaultDir: SortDir) => {
      const next = nextSortState(sortBy, sortDir, key, defaultDir);
      setSortBy(next.sortBy);
      setSortDir(next.sortDir);
      setOffset(0);
    },
    [sortBy, sortDir],
  );

  const handleResetFilters = useCallback(() => {
    setStatusFilter("active");
    setQuery("");
    setDebouncedQuery("");
    setProviderFilter("all");
    setMinScoreFilter("all");
    setLocationFilter("all");
    setOffset(0);
  }, []);

  const handleStatusUpdated = useCallback(
    (updated: ApplicationDetail) => {
      setItems((prev) =>
        prev.map((row) =>
          row.job_id === updated.job_id
            ? {
                ...row,
                status: updated.status,
                submitted_at: updated.submitted_at,
                updated_at: updated.updated_at,
              }
            : row,
        ),
      );
      onMutated();
    },
    [onMutated],
  );

  const boardColumns = useMemo(() => {
    const grouped = new Map<ApplicationStatus, ApplicationRow[]>();
    for (const stage of BOARD_STAGES) {
      grouped.set(stage, []);
    }
    for (const item of items) {
      const list = grouped.get(item.status);
      if (list) {
        list.push(item);
      }
    }
    return BOARD_STAGES.filter((stage) => {
      if (stage === "offer" || stage === "tailored") {
        return (grouped.get(stage)?.length ?? 0) > 0;
      }
      return true;
    }).map((stage) => ({
      stage,
      rows: grouped.get(stage) ?? [],
    }));
  }, [items]);

  const hasFilters =
    statusFilter !== "active" ||
    debouncedQuery.length > 0 ||
    providerFilter !== "all" ||
    minScoreFilter !== "all" ||
    locationFilter !== "all";

  return (
    <div className="flex h-full min-w-0 flex-1 overflow-hidden">
      <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
        <header className="flex h-12 shrink-0 items-center justify-between gap-4 border-b border-[var(--border-line)] px-6">
          <h1 className="text-[16px] font-semibold leading-6 text-[var(--ink-primary)]">
            Applications
          </h1>

          <div className="flex items-center gap-3">
            <div className="relative">
              <Search
                className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[var(--ink-muted)]"
                strokeWidth={1.75}
                aria-hidden="true"
              />
              <input
                type="search"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Search ID, company, role, location"
                aria-label="Search applications"
                className="js-input w-[264px] pl-8"
              />
            </div>

            <div
              className="flex items-center rounded-[var(--radius-md)] border border-[var(--border-line)] bg-[var(--surface-rail)] p-1"
              role="group"
              aria-label="Layout"
            >
              <button
                type="button"
                onClick={() => {
                  setViewMode("table");
                  setOffset(0);
                }}
                aria-pressed={viewMode === "table"}
                className={`inline-flex h-6 items-center gap-1 rounded-[var(--radius-sm)] border px-2 text-[12px] font-medium leading-4 transition-colors ${
                  viewMode === "table"
                    ? "border-[var(--border-line)] bg-[var(--surface-canvas)] text-[var(--ink-primary)]"
                    : "border-transparent text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
                }`}
              >
                <Table2 className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                <span>Table</span>
              </button>
              <button
                type="button"
                onClick={() => setViewMode("board")}
                aria-pressed={viewMode === "board"}
                className={`inline-flex h-6 items-center gap-1 rounded-[var(--radius-sm)] border px-2 text-[12px] font-medium leading-4 transition-colors ${
                  viewMode === "board"
                    ? "border-[var(--border-line)] bg-[var(--surface-canvas)] text-[var(--ink-primary)]"
                    : "border-transparent text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
                }`}
              >
                <Columns3 className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                <span>Board</span>
              </button>
            </div>
          </div>
        </header>

        {viewMode === "table" ? (
          <div
            className="flex h-10 shrink-0 items-center gap-5 overflow-x-auto border-b border-[var(--border-line)] px-6"
            role="tablist"
            aria-label="Application status"
          >
            {FILTER_TABS.map((tab) => {
              const active = statusFilter === tab.id;
              const count = getTabCount(overview, tab.id);
              const isBlockedCount = tab.id === "blocked" && count > 0;
              return (
                <button
                  key={tab.id}
                  type="button"
                  role="tab"
                  aria-selected={active}
                  onClick={() => {
                    setStatusFilter(tab.id);
                    setOffset(0);
                  }}
                  className={`relative flex h-10 shrink-0 items-center gap-2 text-[13px] leading-5 transition-colors ${
                    active
                      ? "font-medium text-[var(--ink-primary)]"
                      : "text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
                  }`}
                >
                  <span>{tab.label}</span>
                  {count > 0 ? (
                    <span
                      className={`tabular-nums text-[12px] leading-4 ${
                        isBlockedCount
                          ? "font-semibold text-[var(--status-amber)]"
                          : "text-[var(--ink-muted)]"
                      }`}
                    >
                      {count}
                    </span>
                  ) : null}
                  {active ? (
                    <span className="absolute inset-x-0 bottom-0 h-[2px] bg-[var(--accent-primary)]" />
                  ) : null}
                </button>
              );
            })}
          </div>
        ) : null}

        <div className="flex shrink-0 flex-wrap items-center justify-between gap-3 border-b border-[var(--border-line)] bg-[var(--surface-subtle)] px-6 py-2">
          <div className="flex flex-wrap items-center gap-2">
            <select
              value={providerFilter}
              onChange={(e) => {
                setProviderFilter(e.target.value);
                setOffset(0);
              }}
              aria-label="Filter by ATS provider"
              className="js-input h-8 text-[12px]"
            >
              {PROVIDER_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>

            <select
              value={minScoreFilter}
              onChange={(e) => {
                setMinScoreFilter(e.target.value);
                setOffset(0);
              }}
              aria-label="Filter by minimum score"
              className="js-input h-8 text-[12px]"
            >
              {SCORE_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>

            <select
              value={locationFilter}
              onChange={(e) => {
                setLocationFilter(e.target.value);
                setOffset(0);
              }}
              aria-label="Filter by location"
              className="js-input h-8 text-[12px]"
            >
              {LOCATION_OPTIONS.map((opt) => (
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
              {total.toLocaleString()} {total === 1 ? "application" : "applications"}
            </span>
          ) : null}
        </div>

        <div className="min-h-0 flex-1 overflow-auto">
          {error ? (
            <div className="flex flex-col items-start gap-3 px-6 py-8">
              <p className="text-[13px] leading-5 text-[var(--status-crimson)]">{error}</p>
              <button
                type="button"
                onClick={() => void loadApplications()}
                className="js-btn-secondary"
              >
                Retry
              </button>
            </div>
          ) : loading ? (
            <div className="divide-y divide-[var(--border-line)] px-6 py-2">
              {Array.from({ length: 8 }).map((_, idx) => (
                <div key={idx} className="flex h-10 items-center gap-4">
                  <div className="h-3.5 w-12 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
                  <div className="h-3.5 w-28 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
                  <div className="h-3.5 flex-1 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
                  <div className="h-3.5 w-24 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
                  <div className="h-3.5 w-16 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
                </div>
              ))}
            </div>
          ) : items.length === 0 ? (
            <div className="flex flex-col items-start gap-3 px-6 py-12">
              <p className="text-[14px] font-medium leading-5 text-[var(--ink-primary)]">
                {hasFilters ? "No matching applications" : "No applications yet"}
              </p>
              {hasFilters ? (
                <button
                  type="button"
                  onClick={handleResetFilters}
                  className="js-btn-secondary"
                >
                  Reset filters
                </button>
              ) : (
                <button
                  type="button"
                  onClick={onNavigateBoards}
                  className="js-btn-primary"
                >
                  Add job board
                </button>
              )}
            </div>
          ) : viewMode === "table" ? (
            <table className="w-full border-collapse text-left">
              <thead className="sticky top-0 z-10 bg-[var(--surface-subtle)]">
                <tr className="h-9 border-b border-[var(--border-line)] text-[12px] font-medium leading-4 text-[var(--ink-secondary)]">
                  <SortableHeader
                    label="ID"
                    sortKey="id"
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
                    className="w-[152px] px-3"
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
                    label="Location"
                    sortKey="location"
                    activeSortBy={sortBy}
                    activeSortDir={sortDir}
                    onSort={handleSort}
                    defaultDir="asc"
                    className="w-[156px] px-3"
                  />
                  <SortableHeader
                    label="Score"
                    sortKey="score"
                    activeSortBy={sortBy}
                    activeSortDir={sortDir}
                    onSort={handleSort}
                    defaultDir="desc"
                    align="right"
                    className="w-[80px] px-3"
                  />
                  <SortableHeader
                    label="Status"
                    sortKey="status"
                    activeSortBy={sortBy}
                    activeSortDir={sortDir}
                    onSort={handleSort}
                    defaultDir="asc"
                    className="w-[120px] px-3"
                  />
                  <SortableHeader
                    label="ATS"
                    sortKey="provider"
                    activeSortBy={sortBy}
                    activeSortDir={sortDir}
                    onSort={handleSort}
                    defaultDir="asc"
                    className="w-[108px] px-3"
                  />
                  <SortableHeader
                    label="Updated"
                    sortKey="updated"
                    activeSortBy={sortBy}
                    activeSortDir={sortDir}
                    onSort={handleSort}
                    defaultDir="desc"
                    align="right"
                    className="w-[104px] pl-3 pr-6"
                  />
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-line)]">
                {items.map((row) => {
                  const selected = selectedJobId === row.job_id;
                  return (
                    <tr
                      key={row.job_id}
                      onClick={() => onSelectJobId(row.job_id)}
                      className={`h-10 cursor-pointer text-[13px] leading-5 transition-colors ${
                        selected
                          ? "bg-[var(--surface-selected)]"
                          : "hover:bg-[var(--surface-subtle)]"
                      }`}
                    >
                      <td className="pl-6 pr-3 font-mono text-[12px] leading-4 text-[var(--ink-secondary)]">
                        {formatJobId(row.job_id)}
                      </td>
                      <td className="max-w-[152px] truncate px-3 font-medium text-[var(--ink-primary)]">
                        {row.company}
                      </td>
                      <td className="max-w-[320px] truncate px-3 text-[var(--ink-primary)]">
                        {row.title}
                      </td>
                      <td className="max-w-[156px] truncate px-3 text-[var(--ink-secondary)]">
                        {row.location}
                      </td>
                      <td className="tabular-nums px-3 text-right text-[var(--ink-primary)]">
                        {formatScore(row.triage_score)}
                      </td>
                      <td className="whitespace-nowrap px-3">
                        <StatusGlyph status={row.status} />
                      </td>
                      <td className="whitespace-nowrap px-3 text-[var(--ink-secondary)]">
                        {formatProvider(row.provider)}
                      </td>
                      <td className="tabular-nums whitespace-nowrap pl-3 pr-6 text-right text-[var(--ink-secondary)]">
                        {formatDate(row.updated_at)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          ) : (
            <div className="flex h-full min-h-0 overflow-x-auto">
              {boardColumns.map((col) => (
                <section
                  key={col.stage}
                  className="flex h-full w-[264px] shrink-0 flex-col border-r border-[var(--border-line)] bg-[var(--surface-subtle)]"
                >
                  <div className="flex h-10 shrink-0 items-center justify-between border-b border-[var(--border-line)] px-4">
                    <span className="text-[13px] font-medium leading-5 text-[var(--ink-primary)]">
                      {formatStatusLabel(col.stage)}
                    </span>
                    {col.rows.length > 0 ? (
                      <span className="tabular-nums text-[12px] leading-4 text-[var(--ink-secondary)]">
                        {col.rows.length}
                      </span>
                    ) : null}
                  </div>
                  <div className="flex flex-1 flex-col gap-2 overflow-y-auto p-3">
                    {col.rows.map((row) => {
                      const selected = selectedJobId === row.job_id;
                      return (
                        <button
                          key={row.job_id}
                          type="button"
                          onClick={() => onSelectJobId(row.job_id)}
                          className={`flex w-full flex-col gap-1 rounded-[var(--radius-md)] border p-3 text-left transition-colors ${
                            selected
                              ? "border-[var(--accent-primary)] bg-[var(--surface-selected)]"
                              : "border-[var(--border-line)] bg-[var(--surface-canvas)] hover:border-[var(--border-strong)]"
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-mono text-[12px] leading-4 text-[var(--ink-secondary)]">
                              {formatJobId(row.job_id)}
                            </span>
                            {row.triage_score !== null ? (
                              <span className="tabular-nums text-[12px] font-medium leading-4 text-[var(--ink-primary)]">
                                {formatScore(row.triage_score)}
                              </span>
                            ) : null}
                          </div>
                          <div className="truncate text-[13px] font-medium leading-5 text-[var(--ink-primary)]">
                            {row.title}
                          </div>
                          <div className="flex items-center justify-between gap-2 text-[12px] leading-4 text-[var(--ink-secondary)]">
                            <span className="truncate">{row.company}</span>
                            <span className="truncate">{row.location}</span>
                          </div>
                        </button>
                      );
                    })}
                  </div>
                </section>
              ))}
            </div>
          )}
        </div>

        {viewMode === "table" && !loading && !error ? (
          <PaginationBar
            total={total}
            limit={PAGE_SIZE}
            offset={offset}
            onPageChange={setOffset}
            label="applications"
          />
        ) : null}
      </div>

      {selectedJobId !== null ? (
        <ApplicationInspector
          jobId={selectedJobId}
          onClose={() => onSelectJobId(null)}
          onStatusChanged={handleStatusUpdated}
        />
      ) : null}
    </div>
  );
}
