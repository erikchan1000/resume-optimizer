"use client";

import { useCallback, useEffect, useState } from "react";
import { RotateCcw, Search } from "lucide-react";
import { nextSortState } from "@/lib/sorting";
import type { BoardSortKey, JobBoardRow, SortDir } from "@/lib/types";
import { PaginationBar } from "./PaginationBar";
import { SortableHeader } from "./SortableHeader";
import { formatDate, formatProvider } from "./format";

const PAGE_SIZE = 100;

const PROVIDER_OPTIONS = [
  { value: "all", label: "All providers" },
  { value: "ashby", label: "Ashby" },
  { value: "greenhouse", label: "Greenhouse" },
  { value: "lever", label: "Lever" },
  { value: "workable", label: "Workable" },
  { value: "rippling", label: "Rippling" },
  { value: "smartrecruiters", label: "SmartRecruiters" },
  { value: "custom", label: "Custom" },
] as const;

interface BoardsViewProps {
  onMutated: () => void;
}

export function BoardsView({ onMutated }: BoardsViewProps) {
  const [boards, setBoards] = useState<JobBoardRow[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [query, setQuery] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [providerFilter, setProviderFilter] = useState("all");
  const [enabledFilter, setEnabledFilter] = useState("all");
  const [errorFilter, setErrorFilter] = useState("all");
  const [sortBy, setSortBy] = useState<BoardSortKey>("updated");
  const [sortDir, setSortDir] = useState<SortDir>("desc");
  const [offset, setOffset] = useState(0);

  const [boardUrl, setBoardUrl] = useState("");
  const [company, setCompany] = useState("");
  const [adding, setAdding] = useState(false);
  const [addError, setAddError] = useState<string | null>(null);
  const [addSuccess, setAddSuccess] = useState<string | null>(null);

  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [rowError, setRowError] = useState<string | null>(null);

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

  const loadBoards = useCallback(async () => {
    setLoading(true);
    setLoadError(null);

    const params = new URLSearchParams();
    if (debouncedQuery) params.set("q", debouncedQuery);
    if (providerFilter !== "all") params.set("provider", providerFilter);
    if (enabledFilter !== "all") params.set("enabled", enabledFilter);
    if (errorFilter !== "all") params.set("hasError", errorFilter);
    params.set("sortBy", sortBy);
    params.set("sortDir", sortDir);
    params.set("limit", String(PAGE_SIZE));
    params.set("offset", String(offset));

    try {
      const res = await fetch(`/api/boards?${params.toString()}`);
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.error || "Couldn't load job boards.");
      }
      const data = (await res.json()) as { items: JobBoardRow[]; total: number };
      setBoards(data.items);
      setTotal(data.total);
    } catch (err: unknown) {
      setLoadError(err instanceof Error ? err.message : "Couldn't load job boards.");
    } finally {
      setLoading(false);
    }
  }, [debouncedQuery, providerFilter, enabledFilter, errorFilter, sortBy, sortDir, offset]);

  useEffect(() => {
    void loadBoards();
  }, [loadBoards]);

  const handleSort = useCallback(
    (key: BoardSortKey, defaultDir: SortDir) => {
      const next = nextSortState(sortBy, sortDir, key, defaultDir);
      setSortBy(next.sortBy);
      setSortDir(next.sortDir);
      setOffset(0);
    },
    [sortBy, sortDir],
  );

  const handleResetFilters = useCallback(() => {
    setQuery("");
    setDebouncedQuery("");
    setProviderFilter("all");
    setEnabledFilter("all");
    setErrorFilter("all");
    setOffset(0);
  }, []);

  async function handleAddBoard(e: React.FormEvent) {
    e.preventDefault();
    if (adding) return;

    const cleanUrl = boardUrl.trim();
    const cleanCompany = company.trim();

    if (!cleanUrl) {
      setAddError("Enter a job board URL.");
      return;
    }

    setAdding(true);
    setAddError(null);
    setAddSuccess(null);

    try {
      const res = await fetch("/api/boards", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          board_url: cleanUrl,
          ...(cleanCompany ? { company: cleanCompany } : {}),
          probe: true,
        }),
      });
      const body = await res.json().catch(() => null);
      if (!res.ok) {
        throw new Error(body?.error || "Couldn't add job board.");
      }

      const created = (body as { board: JobBoardRow }).board;
      setBoardUrl("");
      setCompany("");
      setAddSuccess(
        `Added ${created.company} (${formatProvider(created.provider)}, ${created.last_job_count} jobs).`,
      );
      setOffset(0);
      await loadBoards();
      onMutated();
    } catch (err: unknown) {
      setAddError(err instanceof Error ? err.message : "Couldn't add job board.");
    } finally {
      setAdding(false);
    }
  }

  async function handleToggleEnabled(board: JobBoardRow) {
    setRowError(null);
    const nextEnabled = !board.enabled;
    setBoards((prev) =>
      prev.map((b) => (b.id === board.id ? { ...b, enabled: nextEnabled } : b)),
    );

    try {
      const res = await fetch(`/api/boards/${board.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enabled: nextEnabled }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.error || "Couldn't update board.");
      }
      onMutated();
    } catch (err: unknown) {
      setBoards((prev) =>
        prev.map((b) => (b.id === board.id ? { ...b, enabled: board.enabled } : b)),
      );
      setRowError(err instanceof Error ? err.message : "Couldn't update board.");
    }
  }

  async function handleDeleteBoard(boardId: number) {
    setRowError(null);
    try {
      const res = await fetch(`/api/boards/${boardId}`, { method: "DELETE" });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.error || "Couldn't remove board.");
      }
      setConfirmDeleteId(null);
      setBoards((prev) => prev.filter((b) => b.id !== boardId));
      setTotal((prev) => Math.max(0, prev - 1));
      onMutated();
    } catch (err: unknown) {
      setRowError(err instanceof Error ? err.message : "Couldn't remove board.");
    }
  }

  const hasFilters =
    debouncedQuery.length > 0 ||
    providerFilter !== "all" ||
    enabledFilter !== "all" ||
    errorFilter !== "all";

  return (
    <div className="flex h-full min-w-0 flex-1 flex-col overflow-hidden">
      <header className="flex h-12 shrink-0 items-center justify-between border-b border-[var(--border-line)] px-6">
        <h1 className="text-[16px] font-semibold leading-6 text-[var(--ink-primary)]">
          Job boards
        </h1>
      </header>

      <section className="shrink-0 border-b border-[var(--border-line)] px-6 py-4">
        <form onSubmit={handleAddBoard} className="flex max-w-[960px] flex-col gap-3">
          <div className="flex items-end gap-3">
            <div className="flex flex-1 flex-col gap-1">
              <label
                htmlFor="board-url"
                className="text-[12px] font-medium leading-4 text-[var(--ink-secondary)]"
              >
                Board URL
              </label>
              <input
                id="board-url"
                type="text"
                value={boardUrl}
                onChange={(e) => setBoardUrl(e.target.value)}
                placeholder="https://jobs.ashbyhq.com/company or https://boards.greenhouse.io/company"
                className="js-input w-full font-mono text-[12px]"
              />
            </div>

            <div className="flex w-[220px] flex-col gap-1">
              <label
                htmlFor="board-company"
                className="text-[12px] font-medium leading-4 text-[var(--ink-secondary)]"
              >
                Company (optional)
              </label>
              <input
                id="board-company"
                type="text"
                value={company}
                onChange={(e) => setCompany(e.target.value)}
                placeholder="Stripe"
                className="js-input w-full"
              />
            </div>

            <button type="submit" className="js-btn-primary">
              {adding ? "Checking" : "Add board"}
            </button>
          </div>

          {addError ? (
            <p className="text-[13px] leading-5 text-[var(--status-crimson)]">{addError}</p>
          ) : null}
          {addSuccess ? (
            <p className="text-[13px] leading-5 text-[var(--status-emerald)]">{addSuccess}</p>
          ) : null}
        </form>
      </section>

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
              placeholder="Search company, slug, error"
              aria-label="Search job boards"
              className="js-input h-8 w-[220px] pl-8 text-[12px]"
            />
          </div>

          <select
            value={providerFilter}
            onChange={(e) => {
              setProviderFilter(e.target.value);
              setOffset(0);
            }}
            aria-label="Filter by provider"
            className="js-input h-8 text-[12px]"
          >
            {PROVIDER_OPTIONS.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
          </select>

          <select
            value={enabledFilter}
            onChange={(e) => {
              setEnabledFilter(e.target.value);
              setOffset(0);
            }}
            aria-label="Filter by enabled status"
            className="js-input h-8 text-[12px]"
          >
            <option value="all">All statuses</option>
            <option value="true">Enabled</option>
            <option value="false">Disabled</option>
          </select>

          <select
            value={errorFilter}
            onChange={(e) => {
              setErrorFilter(e.target.value);
              setOffset(0);
            }}
            aria-label="Filter by sync health"
            className="js-input h-8 text-[12px]"
          >
            <option value="all">All health</option>
            <option value="true">With errors</option>
            <option value="false">Healthy</option>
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

        {!loading && !loadError ? (
          <span className="tabular-nums text-[12px] leading-4 text-[var(--ink-secondary)]">
            {total.toLocaleString()} {total === 1 ? "board" : "boards"}
          </span>
        ) : null}
      </div>

      {rowError ? (
        <div className="shrink-0 border-b border-[var(--border-line)] px-6 py-3 text-[13px] leading-5 text-[var(--status-crimson)]">
          {rowError}
        </div>
      ) : null}

      <div className="min-h-0 flex-1 overflow-auto">
        {loadError ? (
          <div className="flex flex-col items-start gap-3 px-6 py-8">
            <p className="text-[13px] leading-5 text-[var(--status-crimson)]">{loadError}</p>
            <button type="button" onClick={() => void loadBoards()} className="js-btn-secondary">
              Retry
            </button>
          </div>
        ) : loading ? (
          <div className="divide-y divide-[var(--border-line)] px-6 py-2">
            {Array.from({ length: 6 }).map((_, idx) => (
              <div key={idx} className="flex h-10 items-center gap-4">
                <div className="h-3.5 w-32 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
                <div className="h-3.5 w-24 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
                <div className="h-3.5 flex-1 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
              </div>
            ))}
          </div>
        ) : boards.length === 0 ? (
          <div className="flex flex-col items-start gap-3 px-6 py-12">
            <p className="text-[14px] font-medium leading-5 text-[var(--ink-primary)]">
              {hasFilters ? "No matching job boards" : "No job boards configured"}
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
                  label="Company"
                  sortKey="company"
                  activeSortBy={sortBy}
                  activeSortDir={sortDir}
                  onSort={handleSort}
                  defaultDir="asc"
                  className="pl-6 pr-3"
                />
                <SortableHeader
                  label="Provider"
                  sortKey="provider"
                  activeSortBy={sortBy}
                  activeSortDir={sortDir}
                  onSort={handleSort}
                  defaultDir="asc"
                  className="w-[128px] px-3"
                />
                <SortableHeader
                  label="Slug"
                  sortKey="slug"
                  activeSortBy={sortBy}
                  activeSortDir={sortDir}
                  onSort={handleSort}
                  defaultDir="asc"
                  className="w-[184px] px-3"
                />
                <SortableHeader
                  label="Enabled"
                  sortKey="enabled"
                  activeSortBy={sortBy}
                  activeSortDir={sortDir}
                  onSort={handleSort}
                  defaultDir="desc"
                  className="w-[96px] px-3"
                />
                <SortableHeader
                  label="Jobs"
                  sortKey="jobs"
                  activeSortBy={sortBy}
                  activeSortDir={sortDir}
                  onSort={handleSort}
                  defaultDir="desc"
                  align="right"
                  className="w-[84px] px-3"
                />
                <SortableHeader
                  label="Last synced"
                  sortKey="last_synced"
                  activeSortBy={sortBy}
                  activeSortDir={sortDir}
                  onSort={handleSort}
                  defaultDir="desc"
                  align="right"
                  className="w-[120px] px-3"
                />
                <SortableHeader
                  label="Updated"
                  sortKey="updated"
                  activeSortBy={sortBy}
                  activeSortDir={sortDir}
                  onSort={handleSort}
                  defaultDir="desc"
                  align="right"
                  className="w-[104px] px-3"
                />
                <th className="w-[132px] pl-3 pr-6 text-right font-medium">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border-line)]">
              {boards.map((board) => (
                <tr
                  key={board.id}
                  className="h-11 text-[13px] leading-5 transition-colors hover:bg-[var(--surface-subtle)]"
                >
                  <td className="max-w-[260px] pl-6 pr-3">
                    <div className="truncate font-medium text-[var(--ink-primary)]">
                      {board.company}
                    </div>
                    {board.last_error ? (
                      <div className="truncate text-[12px] leading-4 text-[var(--status-crimson)]">
                        {board.last_error}
                      </div>
                    ) : null}
                  </td>
                  <td className="whitespace-nowrap px-3 text-[var(--ink-secondary)]">
                    {formatProvider(board.provider)}
                  </td>
                  <td className="max-w-[184px] truncate px-3 font-mono text-[12px] leading-4 text-[var(--ink-secondary)]">
                    {board.slug}
                  </td>
                  <td className="px-3">
                    <button
                      type="button"
                      role="switch"
                      aria-checked={board.enabled}
                      aria-label={`Toggle ${board.company}`}
                      onClick={() => void handleToggleEnabled(board)}
                      className={`relative inline-flex h-5 w-9 items-center rounded-full border transition-colors ${
                        board.enabled
                          ? "border-[var(--ink-primary)] bg-[var(--ink-primary)]"
                          : "border-[var(--border-strong)] bg-[var(--surface-rail)]"
                      }`}
                    >
                      <span
                        className={`inline-block h-3.5 w-3.5 rounded-full transition-transform ${
                          board.enabled
                            ? "translate-x-4 bg-[var(--surface-canvas)]"
                            : "translate-x-0.5 bg-[var(--ink-secondary)]"
                        }`}
                      />
                    </button>
                  </td>
                  <td className="tabular-nums px-3 text-right text-[var(--ink-primary)]">
                    {board.last_job_count}
                  </td>
                  <td className="tabular-nums whitespace-nowrap px-3 text-right text-[var(--ink-secondary)]">
                    {formatDate(board.last_synced_at)}
                  </td>
                  <td className="tabular-nums whitespace-nowrap px-3 text-right text-[var(--ink-secondary)]">
                    {formatDate(board.updated_at)}
                  </td>
                  <td className="whitespace-nowrap pl-3 pr-6 text-right">
                    {confirmDeleteId === board.id ? (
                      <div className="inline-flex items-center gap-2">
                        <button
                          type="button"
                          onClick={() => void handleDeleteBoard(board.id)}
                          className="js-btn-danger"
                        >
                          Remove
                        </button>
                        <button
                          type="button"
                          onClick={() => setConfirmDeleteId(null)}
                          className="js-btn-ghost"
                        >
                          Cancel
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        onClick={() => setConfirmDeleteId(board.id)}
                        className="js-btn-ghost"
                      >
                        Remove
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>

      {!loading && !loadError ? (
        <PaginationBar
          total={total}
          limit={PAGE_SIZE}
          offset={offset}
          onPageChange={setOffset}
          label="boards"
        />
      ) : null}
    </div>
  );
}
