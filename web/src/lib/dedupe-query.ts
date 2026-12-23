import { queryOne } from "@/lib/db";
import { companyTitleFingerprint, urlHash } from "@/lib/dedupe";
import type {
  ApplicationStatus,
  DedupeCheckResult,
  DedupeMatchBy,
} from "@/lib/types";

interface MatchedJobRow {
  job_id: string;
  application_id: string;
  status: ApplicationStatus;
  company: string;
  title: string;
  url: string;
  apply_url: string | null;
  canonical_url: string;
  submitted_at: string | null;
}

const MATCH_SELECT = `
  SELECT j.id::text AS job_id,
         a.id::text AS application_id,
         a.status,
         c.name AS company,
         j.title,
         j.url,
         COALESCE(j.apply_url, j.url) AS apply_url,
         j.canonical_url,
         a.submitted_at
  FROM jobs j
  JOIN companies c ON c.id = j.company_id
  JOIN applications a ON a.job_id = j.id
`;

export async function runDedupeCheck(input: {
  url?: string;
  provider?: string;
  external_id?: string;
  company?: string;
  title?: string;
}): Promise<DedupeCheckResult> {
  const cooldownRow = await queryOne<{ reapply_cooldown_days: number }>(
    `SELECT reapply_cooldown_days
     FROM targeting_filters
     WHERE is_active = true
     ORDER BY updated_at DESC
     LIMIT 1`,
  );
  const cooldownDays = cooldownRow?.reapply_cooldown_days ?? 90;

  let matched: MatchedJobRow | null = null;
  let matchedBy: DedupeMatchBy | null = null;

  if (input.provider && input.external_id) {
    matched = await queryOne<MatchedJobRow>(
      `${MATCH_SELECT} WHERE LOWER(j.provider) = LOWER($1) AND j.external_id = $2 LIMIT 1`,
      [input.provider, input.external_id],
    );
    if (matched) matchedBy = "provider_external_id";
  }

  if (!matched && input.url) {
    const hash = urlHash(input.url);
    matched = await queryOne<MatchedJobRow>(
      `${MATCH_SELECT} WHERE j.canonical_url_hash = $1 LIMIT 1`,
      [hash],
    );
    if (matched) {
      matchedBy = "canonical_url";
    } else {
      matched = await queryOne<MatchedJobRow>(
        `${MATCH_SELECT} WHERE j.canonical_apply_url_hash = $1 LIMIT 1`,
        [hash],
      );
      if (matched) matchedBy = "canonical_apply_url";
    }
  }

  if (!matched && input.company && input.title) {
    const key = companyTitleFingerprint(input.company, input.title);
    matched = await queryOne<MatchedJobRow>(
      `${MATCH_SELECT} WHERE j.company_title_key = $1 ORDER BY j.id DESC LIMIT 1`,
      [key],
    );
    if (matched) matchedBy = "company_title";
  }

  if (!matched) {
    return {
      duplicate: false,
      matched_by: null,
      job_id: null,
      application_id: null,
      status: null,
      company: null,
      title: null,
      url: null,
      apply_url: null,
      canonical_url: null,
      submitted_at: null,
      within_cooldown: false,
      cooldown_days: cooldownDays,
    };
  }

  let withinCooldown = false;
  if (matched.submitted_at) {
    const submittedMs = Date.parse(matched.submitted_at);
    if (!Number.isNaN(submittedMs)) {
      const ageDays = (Date.now() - submittedMs) / (1000 * 60 * 60 * 24);
      withinCooldown = ageDays <= cooldownDays;
    }
  }

  return {
    duplicate: true,
    matched_by: matchedBy,
    job_id: Number(matched.job_id),
    application_id: Number(matched.application_id),
    status: matched.status,
    company: matched.company,
    title: matched.title,
    url: matched.url,
    apply_url: matched.apply_url,
    canonical_url: matched.canonical_url,
    submitted_at: matched.submitted_at,
    within_cooldown: withinCooldown,
    cooldown_days: cooldownDays,
  };
}
