import type { SortDir } from "./types";

export interface SortColumnSpec {
  expr: string;
  nullable?: boolean;
}

export type ParseSortResult<K extends string> =
  | { ok: true; sortBy: K; sortDir: SortDir }
  | { ok: false; error: string };

export type ParsePaginationResult =
  | { ok: true; limit: number; offset: number }
  | { ok: false; error: string };

export function parseSortParams<K extends string>(
  searchParams: URLSearchParams,
  allowed: Readonly<Record<K, unknown>>,
  defaultKey: K,
  defaultDir: SortDir = "desc",
): ParseSortResult<K> {
  const rawKey = searchParams.get("sortBy");
  const trimmedKey = rawKey === null ? "" : rawKey.trim();
  const sortBy = (trimmedKey || defaultKey) as K;

  if (!Object.prototype.hasOwnProperty.call(allowed, sortBy)) {
    const valid = Object.keys(allowed).join(", ");
    return {
      ok: false,
      error: `Invalid sortBy: "${trimmedKey}". Allowed values: ${valid}.`,
    };
  }

  const rawDir = searchParams.get("sortDir");
  const trimmedDir = rawDir === null ? "" : rawDir.trim().toLowerCase();
  let sortDir: SortDir = defaultDir;

  if (trimmedDir) {
    if (trimmedDir !== "asc" && trimmedDir !== "desc") {
      return {
        ok: false,
        error: `Invalid sortDir: "${rawDir?.trim() ?? ""}". Allowed values: asc, desc.`,
      };
    }
    sortDir = trimmedDir;
  }

  return { ok: true, sortBy, sortDir };
}

export function buildOrderBy(
  spec: SortColumnSpec,
  sortDir: SortDir,
  tieBreaker: string,
): string {
  const sqlDir = sortDir === "asc" ? "ASC" : "DESC";
  const nullsClause = spec.nullable ? " NULLS LAST" : "";
  return `ORDER BY ${spec.expr} ${sqlDir}${nullsClause}, ${tieBreaker}`;
}

export function parsePagination(
  searchParams: URLSearchParams,
  defaultLimit: number,
  maxLimit = 200,
): ParsePaginationResult {
  const rawLimit = searchParams.get("limit");
  let limit = defaultLimit;
  if (rawLimit !== null && rawLimit.trim() !== "") {
    if (!/^\d+$/.test(rawLimit.trim())) {
      return {
        ok: false,
        error: `Invalid limit: "${rawLimit.trim()}". Must be a positive integer.`,
      };
    }
    const parsedLimit = Number(rawLimit.trim());
    if (!Number.isSafeInteger(parsedLimit) || parsedLimit < 1) {
      return {
        ok: false,
        error: `Invalid limit: "${rawLimit.trim()}". Must be between 1 and ${maxLimit}.`,
      };
    }
    limit = Math.min(parsedLimit, maxLimit);
  }

  const rawOffset = searchParams.get("offset");
  let offset = 0;
  if (rawOffset !== null && rawOffset.trim() !== "") {
    if (!/^\d+$/.test(rawOffset.trim())) {
      return {
        ok: false,
        error: `Invalid offset: "${rawOffset.trim()}". Must be a non-negative integer.`,
      };
    }
    const parsedOffset = Number(rawOffset.trim());
    if (!Number.isSafeInteger(parsedOffset) || parsedOffset < 0) {
      return {
        ok: false,
        error: `Invalid offset: "${rawOffset.trim()}". Must be a non-negative integer.`,
      };
    }
    offset = parsedOffset;
  }

  return { ok: true, limit, offset };
}

export function parseOptionalBooleanParam(
  searchParams: URLSearchParams,
  name: string,
): { ok: true; value: boolean | null } | { ok: false; error: string } {
  const raw = searchParams.get(name);
  if (raw === null || raw.trim() === "" || raw.trim().toLowerCase() === "all") {
    return { ok: true, value: null };
  }
  const normalized = raw.trim().toLowerCase();
  if (normalized === "true") return { ok: true, value: true };
  if (normalized === "false") return { ok: true, value: false };
  return {
    ok: false,
    error: `Invalid ${name}: "${raw.trim()}". Allowed values: true, false, all.`,
  };
}

export function nextSortState<K extends string>(
  currentKey: K,
  currentDir: SortDir,
  clickedKey: K,
  defaultDir: SortDir,
): { sortBy: K; sortDir: SortDir } {
  if (currentKey === clickedKey) {
    return { sortBy: clickedKey, sortDir: currentDir === "asc" ? "desc" : "asc" };
  }
  return { sortBy: clickedKey, sortDir: defaultDir };
}
