"use client";

import { ArrowDown, ArrowUp, ArrowUpDown } from "lucide-react";
import type { SortDir } from "@/lib/types";

interface SortableHeaderProps<K extends string> {
  label: string;
  sortKey: K;
  activeSortBy: K;
  activeSortDir: SortDir;
  onSort: (key: K, defaultDir: SortDir) => void;
  defaultDir?: SortDir;
  align?: "left" | "right";
  className?: string;
}

export function SortableHeader<K extends string>({
  label,
  sortKey,
  activeSortBy,
  activeSortDir,
  onSort,
  defaultDir = "asc",
  align = "left",
  className = "",
}: SortableHeaderProps<K>) {
  const isActive = activeSortBy === sortKey;
  const ariaSort = isActive
    ? activeSortDir === "asc"
      ? "ascending"
      : "descending"
    : "none";

  return (
    <th
      aria-sort={ariaSort}
      className={`font-medium ${align === "right" ? "text-right" : "text-left"} ${className}`}
    >
      <button
        type="button"
        onClick={() => onSort(sortKey, defaultDir)}
        className={`group inline-flex h-7 items-center gap-1 whitespace-nowrap rounded-[var(--radius-sm)] transition-colors hover:text-[var(--ink-primary)] focus-visible:outline-2 focus-visible:outline-[var(--accent-primary)] ${
          isActive ? "font-semibold text-[var(--ink-primary)]" : "text-[var(--ink-secondary)]"
        } ${align === "right" ? "flex-row-reverse" : ""}`}
      >
        <span>{label}</span>
        {isActive ? (
          activeSortDir === "asc" ? (
            <ArrowUp
              className="h-3 w-3 shrink-0 text-[var(--accent-primary)]"
              strokeWidth={2}
              aria-hidden="true"
            />
          ) : (
            <ArrowDown
              className="h-3 w-3 shrink-0 text-[var(--accent-primary)]"
              strokeWidth={2}
              aria-hidden="true"
            />
          )
        ) : (
          <ArrowUpDown
            className="h-3 w-3 shrink-0 text-[var(--ink-muted)] opacity-50 transition-opacity group-hover:opacity-100"
            strokeWidth={1.75}
            aria-hidden="true"
          />
        )}
      </button>
    </th>
  );
}
