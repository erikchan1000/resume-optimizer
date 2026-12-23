"use client";

import { useCallback, useEffect, useState } from "react";
import type { JobBoardRow } from "@/lib/types";
import { formatDate, formatProvider } from "./format";

interface BoardsViewProps {
  onMutated: () => void;
}

export function BoardsView({ onMutated }: BoardsViewProps) {
  const [boards, setBoards] = useState<JobBoardRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [boardUrl, setBoardUrl] = useState("");
  const [company, setCompany] = useState("");
  const [adding, setAdding] = useState(false);
  const [addError, setAddError] = useState<string | null>(null);
  const [addSuccess, setAddSuccess] = useState<string | null>(null);

  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [rowError, setRowError] = useState<string | null>(null);

  const loadBoards = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const res = await fetch("/api/boards");
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.error || "Couldn't load job boards.");
      }
      const data = (await res.json()) as { items: JobBoardRow[] };
      setBoards(data.items);
    } catch (err: unknown) {
      setLoadError(err instanceof Error ? err.message : "Couldn't load job boards.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadBoards();
  }, [loadBoards]);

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
      onMutated();
    } catch (err: unknown) {
      setRowError(err instanceof Error ? err.message : "Couldn't remove board.");
    }
  }

  return (
    <div className="flex h-full min-w-0 flex-1 flex-col overflow-hidden">
      <header className="flex h-12 shrink-0 items-center justify-between border-b border-[var(--border-line)] px-6">
        <h1 className="text-[16px] font-semibold leading-6 text-[var(--ink-primary)]">
          Job boards
        </h1>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto">
        <section className="border-b border-[var(--border-line)] px-6 py-5">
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

        {rowError ? (
          <div className="border-b border-[var(--border-line)] px-6 py-3 text-[13px] leading-5 text-[var(--status-crimson)]">
            {rowError}
          </div>
        ) : null}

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
          <div className="px-6 py-12">
            <p className="text-[14px] font-medium leading-5 text-[var(--ink-primary)]">
              No job boards configured
            </p>
          </div>
        ) : (
          <table className="w-full border-collapse text-left">
            <thead className="sticky top-0 z-10 bg-[var(--surface-subtle)]">
              <tr className="h-9 border-b border-[var(--border-line)] text-[12px] font-medium leading-4 text-[var(--ink-secondary)]">
                <th className="pl-6 pr-3 font-medium">Company</th>
                <th className="w-[140px] px-3 font-medium">Provider</th>
                <th className="w-[200px] px-3 font-medium">Slug</th>
                <th className="w-[96px] px-3 font-medium">Enabled</th>
                <th className="w-[100px] px-3 text-right font-medium">Jobs synced</th>
                <th className="w-[116px] px-3 text-right font-medium">Last synced</th>
                <th className="w-[148px] pl-3 pr-6 text-right font-medium">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-[var(--border-line)]">
              {boards.map((board) => (
                <tr
                  key={board.id}
                  className="h-11 text-[13px] leading-5 transition-colors hover:bg-[var(--surface-subtle)]"
                >
                  <td className="pl-6 pr-3">
                    <div className="font-medium text-[var(--ink-primary)]">{board.company}</div>
                    {board.last_error ? (
                      <div className="truncate text-[12px] leading-4 text-[var(--status-crimson)]">
                        {board.last_error}
                      </div>
                    ) : null}
                  </td>
                  <td className="px-3 text-[var(--ink-secondary)]">
                    {formatProvider(board.provider)}
                  </td>
                  <td className="max-w-[200px] truncate px-3 font-mono text-[12px] leading-4 text-[var(--ink-secondary)]">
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
    </div>
  );
}
