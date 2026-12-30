"use client";

import { ChevronLeft, ChevronRight } from "lucide-react";

interface PaginationBarProps {
  total: number;
  limit: number;
  offset: number;
  onPageChange: (nextOffset: number) => void;
  label?: string;
}

export function PaginationBar({
  total,
  limit,
  offset,
  onPageChange,
  label = "results",
}: PaginationBarProps) {
  const start = total === 0 ? 0 : offset + 1;
  const end = Math.min(offset + limit, total);
  const currentPage = Math.floor(offset / limit) + 1;
  const totalPages = Math.max(1, Math.ceil(total / limit));
  const hasPrev = offset > 0;
  const hasNext = offset + limit < total;

  return (
    <div className="flex h-10 shrink-0 items-center justify-between gap-4 border-t border-[var(--border-line)] bg-[var(--surface-canvas)] px-6 text-[12px] leading-4 text-[var(--ink-secondary)]">
      <span className="tabular-nums">
        {total === 0
          ? `0 ${label}`
          : total <= limit && offset === 0
            ? `${total.toLocaleString()} ${label}`
            : `Showing ${start.toLocaleString()}–${end.toLocaleString()} of ${total.toLocaleString()} ${label}`}
      </span>

      {totalPages > 1 ? (
        <div className="flex items-center gap-2">
          <button
            type="button"
            disabled={!hasPrev}
            onClick={() => onPageChange(Math.max(0, offset - limit))}
            className="js-btn-ghost h-7 px-2 text-[12px] disabled:cursor-not-allowed disabled:opacity-40"
            aria-label="Previous page"
          >
            <ChevronLeft className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
            <span>Prev</span>
          </button>
          <span className="tabular-nums px-1 text-[var(--ink-primary)]">
            Page {currentPage.toLocaleString()} of {totalPages.toLocaleString()}
          </span>
          <button
            type="button"
            disabled={!hasNext}
            onClick={() => onPageChange(offset + limit)}
            className="js-btn-ghost h-7 px-2 text-[12px] disabled:cursor-not-allowed disabled:opacity-40"
            aria-label="Next page"
          >
            <span>Next</span>
            <ChevronRight className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
          </button>
        </div>
      ) : null}
    </div>
  );
}
