import crypto from "node:crypto";

const TRACKING_PARAM_PREFIXES = ["utm_"];
const TRACKING_PARAMS = new Set([
  "gh_src",
  "ref",
  "source",
  "lever-source",
  "fbclid",
  "gclid",
  "trk",
  "ashby_jid",
]);
const PRESERVED_IDENTIFYING_PARAMS = new Set([
  "gh_jid",
  "jobid",
  "id",
  "posting_id",
]);

export function canonicalizeUrl(rawUrl: string): string {
  const trimmed = rawUrl.trim();
  if (!trimmed) {
    throw new Error("URL cannot be empty.");
  }

  let parsed: URL;
  try {
    parsed = new URL(trimmed);
  } catch {
    throw new Error("Enter a valid http or https URL.");
  }

  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new Error("URL must start with http:// or https://.");
  }

  const protocol = parsed.protocol.toLowerCase();
  const hostname = parsed.hostname.toLowerCase();
  const port = parsed.port ? `:${parsed.port}` : "";

  let pathname = parsed.pathname.replace(/\/+$/, "");
  if (!pathname) {
    pathname = "";
  }

  const keptParams: [string, string][] = [];
  for (const [key, value] of parsed.searchParams.entries()) {
    const lowerKey = key.toLowerCase();
    if (
      TRACKING_PARAMS.has(lowerKey) ||
      TRACKING_PARAM_PREFIXES.some((prefix) => lowerKey.startsWith(prefix))
    ) {
      continue;
    }
    if (PRESERVED_IDENTIFYING_PARAMS.has(lowerKey)) {
      keptParams.push([key, value]);
    } else {
      keptParams.push([key, value]);
    }
  }

  keptParams.sort((a, b) => {
    if (a[0] !== b[0]) return a[0].localeCompare(b[0]);
    return a[1].localeCompare(b[1]);
  });

  const search =
    keptParams.length > 0
      ? `?${keptParams.map(([k, v]) => `${encodeURIComponent(k)}=${encodeURIComponent(v)}`).join("&")}`
      : "";

  return `${protocol}//${hostname}${port}${pathname}${search}`;
}

export function urlHash(rawUrl: string): string {
  const canonical = canonicalizeUrl(rawUrl);
  return crypto.createHash("sha256").update(canonical, "utf8").digest("hex");
}

function slugPart(value: string): string {
  return value
    .trim()
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "");
}

export function companyTitleFingerprint(company: string, title: string): string {
  const c = slugPart(company);
  const t = slugPart(title);
  if (!c || !t) {
    throw new Error("Both company and title are required for fingerprinting.");
  }
  return `${c}::${t}`;
}

export interface DetectedBoard {
  provider: string;
  slug: string;
  board_url: string;
  company: string;
  auto_detected: boolean;
}

function titleCaseSlug(slug: string): string {
  return slug
    .split(/[-_]+/)
    .filter(Boolean)
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

export function detectBoardFromUrl(
  rawUrl: string,
  companyOverride?: string | null,
): DetectedBoard {
  const canonical = canonicalizeUrl(rawUrl);
  const parsed = new URL(canonical);
  const host = parsed.hostname.toLowerCase();
  const segments = parsed.pathname.split("/").filter(Boolean);

  let provider = "custom";
  let slug = "";
  let boardUrl = canonical;

  if (
    host === "boards.greenhouse.io" ||
    host === "job-boards.greenhouse.io"
  ) {
    provider = "greenhouse";
    slug = segments[0] ?? "";
    if (slug) boardUrl = `https://${host}/${slug}`;
  } else if (
    host === "boards-api.greenhouse.io" &&
    segments[0] === "v1" &&
    segments[1] === "boards" &&
    segments[2]
  ) {
    provider = "greenhouse";
    slug = segments[2];
    boardUrl = `https://boards.greenhouse.io/${slug}`;
  } else if (host === "jobs.lever.co") {
    provider = "lever";
    slug = segments[0] ?? "";
    if (slug) boardUrl = `https://jobs.lever.co/${slug}`;
  } else if (host === "jobs.ashbyhq.com") {
    provider = "ashby";
    slug = segments[0] ?? "";
    if (slug) boardUrl = `https://jobs.ashbyhq.com/${slug}`;
  } else if (host === "apply.workable.com") {
    provider = "workable";
    slug = segments[0] ?? "";
    if (slug) boardUrl = `https://apply.workable.com/${slug}`;
  } else if (host === "ats.rippling.com") {
    provider = "rippling";
    slug = segments[0] ?? "";
    if (slug) boardUrl = `https://ats.rippling.com/${slug}`;
  } else if (host === "jobs.smartrecruiters.com") {
    provider = "smartrecruiters";
    slug = segments[0] ?? "";
    if (slug) boardUrl = `https://jobs.smartrecruiters.com/${slug}`;
  }

  if (!slug) {
    provider = "custom";
    const strippedHost = host.replace(/^(www|jobs|careers|apply)\./, "");
    slug = slugPart(strippedHost.split(".")[0] || host);
    boardUrl = canonical;
  }

  const company =
    companyOverride?.trim() || titleCaseSlug(slug) || "Custom Board";

  return {
    provider,
    slug,
    board_url: boardUrl,
    company,
    auto_detected: provider !== "custom",
  };
}
