"use client";

import { useCallback, useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, ExternalLink } from "lucide-react";
import type { DedupeAliasRow, DedupeCheckResult } from "@/lib/types";
import { StatusGlyph } from "./StatusGlyph";
import {
  formatDate,
  formatDateTime,
  formatJobId,
  formatMatchBy,
  formatProvider,
} from "./format";

interface DedupeViewProps {
  onOpenApplication: (jobId: number) => void;
  onMutated: () => void;
}

const PROVIDERS = [
  "",
  "greenhouse",
  "ashby",
  "lever",
  "workable",
  "rippling",
  "smartrecruiters",
  "custom",
] as const;

export function DedupeView({ onOpenApplication, onMutated }: DedupeViewProps) {
  const [url, setUrl] = useState("");
  const [provider, setProvider] = useState("");
  const [externalId, setExternalId] = useState("");
  const [company, setCompany] = useState("");
  const [title, setTitle] = useState("");

  const [checking, setChecking] = useState(false);
  const [formError, setFormError] = useState<string | null>(null);
  const [result, setResult] = useState<DedupeCheckResult | null>(null);

  const [trackCompany, setTrackCompany] = useState("");
  const [trackTitle, setTrackTitle] = useState("");
  const [trackLocation, setTrackLocation] = useState("");
  const [tracking, setTracking] = useState(false);
  const [trackError, setTrackError] = useState<string | null>(null);
  const [trackedJobId, setTrackedJobId] = useState<number | null>(null);

  const [aliases, setAliases] = useState<DedupeAliasRow[]>([]);
  const [loadingAliases, setLoadingAliases] = useState(true);
  const [aliasesError, setAliasesError] = useState<string | null>(null);

  const loadAliases = useCallback(async () => {
    setLoadingAliases(true);
    setAliasesError(null);
    try {
      const res = await fetch("/api/dedupe/aliases?limit=50");
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.error || "Couldn't load duplicate sightings.");
      }
      const data = (await res.json()) as { items: DedupeAliasRow[] };
      setAliases(data.items);
    } catch (err: unknown) {
      setAliasesError(
        err instanceof Error ? err.message : "Couldn't load duplicate sightings.",
      );
    } finally {
      setLoadingAliases(false);
    }
  }, []);

  useEffect(() => {
    void loadAliases();
  }, [loadAliases]);

  async function handleCheck(e: React.FormEvent) {
    e.preventDefault();
    if (checking) return;

    const cleanUrl = url.trim();
    const cleanProvider = provider.trim();
    const cleanExternalId = externalId.trim();
    const cleanCompany = company.trim();
    const cleanTitle = title.trim();

    const hasUrl = cleanUrl.length > 0;
    const hasProviderId = cleanProvider.length > 0 && cleanExternalId.length > 0;
    const hasCompanyTitle = cleanCompany.length > 0 && cleanTitle.length > 0;

    if (!hasUrl && !hasProviderId && !hasCompanyTitle) {
      setFormError("Enter a job URL, provider and external ID, or company and role.");
      return;
    }

    setChecking(true);
    setFormError(null);
    setTrackError(null);
    setTrackedJobId(null);

    try {
      const res = await fetch("/api/dedupe/check", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...(hasUrl ? { url: cleanUrl } : {}),
          ...(cleanProvider ? { provider: cleanProvider } : {}),
          ...(cleanExternalId ? { external_id: cleanExternalId } : {}),
          ...(cleanCompany ? { company: cleanCompany } : {}),
          ...(cleanTitle ? { title: cleanTitle } : {}),
        }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.error || "Couldn't run duplicate check.");
      }
      const data = (await res.json()) as DedupeCheckResult;
      setResult(data);
      if (!data.duplicate) {
        setTrackCompany(cleanCompany);
        setTrackTitle(cleanTitle);
        setTrackLocation("");
      }
    } catch (err: unknown) {
      setFormError(err instanceof Error ? err.message : "Couldn't run duplicate check.");
    } finally {
      setChecking(false);
    }
  }

  async function handleTrackJob(e: React.FormEvent) {
    e.preventDefault();
    if (tracking) return;

    const cleanUrl = url.trim();
    const cleanCompany = trackCompany.trim();
    const cleanTitle = trackTitle.trim();
    const cleanLocation = trackLocation.trim();

    if (!cleanUrl || !cleanCompany || !cleanTitle) {
      setTrackError("Enter URL, company, and role to track this job.");
      return;
    }

    setTracking(true);
    setTrackError(null);

    try {
      const res = await fetch("/api/jobs", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          url: cleanUrl,
          company: cleanCompany,
          title: cleanTitle,
          location: cleanLocation || undefined,
        }),
      });
      const body = await res.json().catch(() => null);
      if (res.status === 409 && body?.existing) {
        setResult(body.existing as DedupeCheckResult);
        return;
      }
      if (!res.ok) {
        throw new Error(body?.error || "Couldn't track job.");
      }
      setTrackedJobId((body as { job_id: number }).job_id);
      onMutated();
    } catch (err: unknown) {
      setTrackError(err instanceof Error ? err.message : "Couldn't track job.");
    } finally {
      setTracking(false);
    }
  }

  return (
    <div className="flex h-full min-w-0 flex-1 flex-col overflow-hidden">
      <header className="flex h-12 shrink-0 items-center justify-between border-b border-[var(--border-line)] px-6">
        <h1 className="text-[16px] font-semibold leading-6 text-[var(--ink-primary)]">
          Dedupe
        </h1>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto">
        <section className="border-b border-[var(--border-line)] px-6 py-5">
          <form onSubmit={handleCheck} className="flex max-w-[960px] flex-col gap-3">
            <div className="flex items-end gap-3">
              <div className="flex flex-1 flex-col gap-1">
                <label
                  htmlFor="dedupe-url"
                  className="text-[12px] font-medium leading-4 text-[var(--ink-secondary)]"
                >
                  Job URL
                </label>
                <input
                  id="dedupe-url"
                  type="text"
                  value={url}
                  onChange={(e) => setUrl(e.target.value)}
                  placeholder="https://jobs.ashbyhq.com/temporal/351a4688-4edf-4156-ac3f-53eb61cb1148"
                  className="js-input w-full font-mono text-[12px]"
                />
              </div>
              <button type="submit" className="js-btn-primary">
                {checking ? "Checking" : "Check duplicate"}
              </button>
            </div>

            <div className="grid grid-cols-4 gap-3">
              <div className="flex flex-col gap-1">
                <label
                  htmlFor="dedupe-provider"
                  className="text-[12px] font-medium leading-4 text-[var(--ink-secondary)]"
                >
                  Provider (optional)
                </label>
                <select
                  id="dedupe-provider"
                  value={provider}
                  onChange={(e) => setProvider(e.target.value)}
                  className="js-input w-full"
                >
                  {PROVIDERS.map((p) => (
                    <option key={p || "any"} value={p}>
                      {p ? formatProvider(p) : "Any"}
                    </option>
                  ))}
                </select>
              </div>

              <div className="flex flex-col gap-1">
                <label
                  htmlFor="dedupe-external-id"
                  className="text-[12px] font-medium leading-4 text-[var(--ink-secondary)]"
                >
                  External ID (optional)
                </label>
                <input
                  id="dedupe-external-id"
                  type="text"
                  value={externalId}
                  onChange={(e) => setExternalId(e.target.value)}
                  placeholder="7482910"
                  className="js-input w-full font-mono text-[12px]"
                />
              </div>

              <div className="flex flex-col gap-1">
                <label
                  htmlFor="dedupe-company"
                  className="text-[12px] font-medium leading-4 text-[var(--ink-secondary)]"
                >
                  Company (optional)
                </label>
                <input
                  id="dedupe-company"
                  type="text"
                  value={company}
                  onChange={(e) => setCompany(e.target.value)}
                  placeholder="Temporal"
                  className="js-input w-full"
                />
              </div>

              <div className="flex flex-col gap-1">
                <label
                  htmlFor="dedupe-title"
                  className="text-[12px] font-medium leading-4 text-[var(--ink-secondary)]"
                >
                  Role (optional)
                </label>
                <input
                  id="dedupe-title"
                  type="text"
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  placeholder="Staff Backend Engineer"
                  className="js-input w-full"
                />
              </div>
            </div>

            {formError ? (
              <p className="text-[13px] leading-5 text-[var(--status-crimson)]">{formError}</p>
            ) : null}
          </form>

          {result ? (
            <div className="mt-4 max-w-[960px] rounded-[var(--radius-md)] border border-[var(--border-line)] bg-[var(--surface-subtle)] p-4">
              {result.duplicate ? (
                <div className="flex flex-col gap-4">
                  <div className="flex items-center justify-between gap-4">
                    <div className="flex items-center gap-2 text-[14px] font-semibold leading-5 text-[var(--status-amber)]">
                      <AlertTriangle className="h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
                      <span>Already tracked</span>
                    </div>
                    {result.job_id !== null ? (
                      <button
                        type="button"
                        onClick={() => onOpenApplication(result.job_id!)}
                        className="js-btn-secondary"
                      >
                        Open record
                      </button>
                    ) : null}
                  </div>

                  <dl className="grid grid-cols-2 gap-x-6 gap-y-2 text-[13px] leading-5 sm:grid-cols-3">
                    <div className="flex flex-col gap-1">
                      <dt className="text-[12px] leading-4 text-[var(--ink-secondary)]">Record</dt>
                      <dd className="font-mono text-[12px] font-medium text-[var(--ink-primary)]">
                        {result.job_id !== null ? formatJobId(result.job_id) : ""}
                      </dd>
                    </div>
                    <div className="flex flex-col gap-1">
                      <dt className="text-[12px] leading-4 text-[var(--ink-secondary)]">Company</dt>
                      <dd className="font-medium text-[var(--ink-primary)]">{result.company}</dd>
                    </div>
                    <div className="flex flex-col gap-1">
                      <dt className="text-[12px] leading-4 text-[var(--ink-secondary)]">Role</dt>
                      <dd className="text-[var(--ink-primary)]">{result.title}</dd>
                    </div>
                    <div className="flex flex-col gap-1">
                      <dt className="text-[12px] leading-4 text-[var(--ink-secondary)]">Status</dt>
                      <dd>{result.status ? <StatusGlyph status={result.status} /> : null}</dd>
                    </div>
                    <div className="flex flex-col gap-1">
                      <dt className="text-[12px] leading-4 text-[var(--ink-secondary)]">Matched by</dt>
                      <dd className="text-[var(--ink-primary)]">
                        {formatMatchBy(result.matched_by)}
                      </dd>
                    </div>
                    <div className="flex flex-col gap-1">
                      <dt className="text-[12px] leading-4 text-[var(--ink-secondary)]">
                        Reapply cooldown
                      </dt>
                      <dd
                        className={`tabular-nums ${
                          result.within_cooldown
                            ? "font-medium text-[var(--status-amber)]"
                            : "text-[var(--ink-primary)]"
                        }`}
                      >
                        {result.within_cooldown
                          ? `Blocked (${result.cooldown_days} days)`
                          : `${result.cooldown_days} days`}
                      </dd>
                    </div>
                    {result.submitted_at ? (
                      <div className="flex flex-col gap-1">
                        <dt className="text-[12px] leading-4 text-[var(--ink-secondary)]">
                          Submitted
                        </dt>
                        <dd className="tabular-nums text-[var(--ink-primary)]">
                          {formatDateTime(result.submitted_at)}
                        </dd>
                      </div>
                    ) : null}
                    {result.canonical_url ? (
                      <div className="col-span-2 flex flex-col gap-1">
                        <dt className="text-[12px] leading-4 text-[var(--ink-secondary)]">
                          Canonical URL
                        </dt>
                        <dd className="min-w-0">
                          <a
                            href={result.url || result.canonical_url}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex max-w-full items-center gap-1 font-mono text-[12px] text-[var(--accent-primary)] hover:underline"
                          >
                            <span className="truncate">{result.canonical_url}</span>
                            <ExternalLink className="h-3 w-3 shrink-0" strokeWidth={1.75} aria-hidden="true" />
                          </a>
                        </dd>
                      </div>
                    ) : null}
                  </dl>
                </div>
              ) : (
                <div className="flex flex-col gap-4">
                  <div className="flex items-center justify-between gap-4">
                    <div className="flex items-center gap-2 text-[14px] font-semibold leading-5 text-[var(--status-emerald)]">
                      <CheckCircle2 className="h-4 w-4 shrink-0" strokeWidth={1.75} aria-hidden="true" />
                      <span>Not seen</span>
                    </div>
                    {trackedJobId !== null ? (
                      <button
                        type="button"
                        onClick={() => onOpenApplication(trackedJobId)}
                        className="js-btn-secondary"
                      >
                        Open record
                      </button>
                    ) : null}
                  </div>

                  {trackedJobId !== null ? (
                    <p className="text-[13px] leading-5 text-[var(--ink-primary)]">
                      Tracked as{" "}
                      <span className="font-mono text-[12px] font-medium">
                        {formatJobId(trackedJobId)}
                      </span>
                      .
                    </p>
                  ) : (
                    <form onSubmit={handleTrackJob} className="flex flex-col gap-3">
                      <div className="grid grid-cols-3 gap-3">
                        <div className="flex flex-col gap-1">
                          <label
                            htmlFor="track-company"
                            className="text-[12px] font-medium leading-4 text-[var(--ink-secondary)]"
                          >
                            Company
                          </label>
                          <input
                            id="track-company"
                            type="text"
                            value={trackCompany}
                            onChange={(e) => setTrackCompany(e.target.value)}
                            placeholder="Company name"
                            className="js-input w-full"
                          />
                        </div>
                        <div className="flex flex-col gap-1">
                          <label
                            htmlFor="track-title"
                            className="text-[12px] font-medium leading-4 text-[var(--ink-secondary)]"
                          >
                            Role
                          </label>
                          <input
                            id="track-title"
                            type="text"
                            value={trackTitle}
                            onChange={(e) => setTrackTitle(e.target.value)}
                            placeholder="Role title"
                            className="js-input w-full"
                          />
                        </div>
                        <div className="flex flex-col gap-1">
                          <label
                            htmlFor="track-location"
                            className="text-[12px] font-medium leading-4 text-[var(--ink-secondary)]"
                          >
                            Location (optional)
                          </label>
                          <input
                            id="track-location"
                            type="text"
                            value={trackLocation}
                            onChange={(e) => setTrackLocation(e.target.value)}
                            placeholder="San Francisco, CA"
                            className="js-input w-full"
                          />
                        </div>
                      </div>
                      <div className="flex items-center gap-3">
                        <button type="submit" className="js-btn-secondary">
                          {tracking ? "Tracking" : "Track job"}
                        </button>
                        {trackError ? (
                          <span className="text-[13px] leading-5 text-[var(--status-crimson)]">
                            {trackError}
                          </span>
                        ) : null}
                      </div>
                    </form>
                  )}
                </div>
              )}
            </div>
          ) : null}
        </section>

        <section>
          <div className="flex items-center justify-between px-6 pb-3 pt-5">
            <h2 className="text-[14px] font-semibold leading-5 text-[var(--ink-primary)]">
              Duplicate sightings
            </h2>
          </div>

          {aliasesError ? (
            <div className="flex flex-col items-start gap-3 px-6 py-4">
              <p className="text-[13px] leading-5 text-[var(--status-crimson)]">{aliasesError}</p>
              <button
                type="button"
                onClick={() => void loadAliases()}
                className="js-btn-secondary"
              >
                Retry
              </button>
            </div>
          ) : loadingAliases ? (
            <div className="divide-y divide-[var(--border-line)] px-6">
              {Array.from({ length: 4 }).map((_, idx) => (
                <div key={idx} className="flex h-10 items-center gap-4">
                  <div className="h-3.5 w-12 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
                  <div className="h-3.5 w-28 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
                  <div className="h-3.5 flex-1 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
                </div>
              ))}
            </div>
          ) : aliases.length === 0 ? (
            <div className="px-6 py-8">
              <p className="text-[13px] font-medium leading-5 text-[var(--ink-primary)]">
                No duplicate sightings
              </p>
            </div>
          ) : (
            <table className="w-full border-collapse text-left">
              <thead className="bg-[var(--surface-subtle)]">
                <tr className="h-9 border-y border-[var(--border-line)] text-[12px] font-medium leading-4 text-[var(--ink-secondary)]">
                  <th className="w-[76px] pl-6 pr-3 font-medium">Job</th>
                  <th className="w-[144px] px-3 font-medium">Company</th>
                  <th className="w-[220px] px-3 font-medium">Role</th>
                  <th className="w-[132px] px-3 font-medium">Matched by</th>
                  <th className="px-3 font-medium">Seen URL</th>
                  <th className="w-[84px] px-3 text-right font-medium">Count</th>
                  <th className="w-[96px] pl-3 pr-6 text-right font-medium">Last seen</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-line)]">
                {aliases.map((alias) => (
                  <tr
                    key={alias.id}
                    onClick={() => onOpenApplication(alias.job_id)}
                    className="h-10 cursor-pointer text-[13px] leading-5 transition-colors hover:bg-[var(--surface-subtle)]"
                  >
                    <td className="pl-6 pr-3 font-mono text-[12px] leading-4 text-[var(--ink-secondary)]">
                      {formatJobId(alias.job_id)}
                    </td>
                    <td className="max-w-[144px] truncate px-3 font-medium text-[var(--ink-primary)]">
                      {alias.canonical_company}
                    </td>
                    <td className="max-w-[220px] truncate px-3 text-[var(--ink-primary)]">
                      {alias.canonical_title}
                    </td>
                    <td className="whitespace-nowrap px-3 text-[var(--ink-secondary)]">
                      {formatMatchBy(alias.matched_by)}
                    </td>
                    <td className="max-w-[280px] truncate px-3 font-mono text-[12px] leading-4 text-[var(--ink-secondary)]">
                      {alias.seen_url}
                    </td>
                    <td className="tabular-nums px-3 text-right text-[var(--ink-primary)]">
                      {alias.seen_count}
                    </td>
                    <td className="tabular-nums whitespace-nowrap pl-3 pr-6 text-right text-[var(--ink-secondary)]">
                      {formatDate(alias.last_seen_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          )}
        </section>
      </div>
    </div>
  );
}
