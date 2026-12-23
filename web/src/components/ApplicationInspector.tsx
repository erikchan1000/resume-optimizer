"use client";

import { useEffect, useState } from "react";
import { Download, ExternalLink, X } from "lucide-react";
import {
  APPLICATION_STATUSES,
  type ApplicationDetail,
  type ApplicationStatus,
  type ArtifactRecord,
} from "@/lib/types";
import {
  formatDateTime,
  formatEventType,
  formatJobId,
  formatMatchBy,
  formatProvider,
  formatScore,
  formatStatusLabel,
} from "./format";

type InspectorTab = "overview" | "resume" | "activity" | "form";

interface ApplicationInspectorProps {
  jobId: number;
  onClose: () => void;
  onStatusChanged: (updated: ApplicationDetail) => void;
}

function findResumePreview(artifacts: ArtifactRecord[]): ArtifactRecord | null {
  return (
    artifacts.find(
      (a) =>
        a.kind === "resume_png" ||
        a.kind === "resume_page1" ||
        a.path.toLowerCase().endsWith("resume_page1.png"),
    ) ?? null
  );
}

function findResumePdf(artifacts: ArtifactRecord[]): ArtifactRecord | null {
  return (
    artifacts.find(
      (a) => a.kind === "resume_pdf" || a.path.toLowerCase().endsWith(".pdf"),
    ) ?? null
  );
}

function findFormScreenshots(artifacts: ArtifactRecord[]): ArtifactRecord[] {
  return artifacts.filter((a) => {
    const lower = a.path.toLowerCase();
    const isImage = lower.endsWith(".png") || lower.endsWith(".jpg") || lower.endsWith(".webp");
    const isResumePreview =
      a.kind === "resume_png" ||
      a.kind === "resume_page1" ||
      lower.endsWith("resume_page1.png");
    return isImage && !isResumePreview;
  });
}

function summarizePayload(payload: Record<string, unknown>): string {
  const parts: string[] = [];
  const fromStatus = payload.from_status ?? payload.from;
  const toStatus = payload.to_status ?? payload.to;
  if (typeof fromStatus === "string" && typeof toStatus === "string") {
    parts.push(`${fromStatus.replaceAll("_", " ")} to ${toStatus.replaceAll("_", " ")}`);
  } else if (typeof payload.status === "string") {
    parts.push(payload.status.replaceAll("_", " "));
  }
  if (typeof payload.note === "string" && payload.note.trim()) {
    parts.push(payload.note.trim());
  }
  if (typeof payload.reason === "string" && payload.reason.trim()) {
    parts.push(payload.reason.trim().replaceAll("_", " "));
  }
  if (typeof payload.outcome === "string" && payload.outcome.trim()) {
    parts.push(payload.outcome.trim().replaceAll("_", " "));
  }
  return parts.join(", ");
}

export function ApplicationInspector({
  jobId,
  onClose,
  onStatusChanged,
}: ApplicationInspectorProps) {
  const [detail, setDetail] = useState<ApplicationDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [tab, setTab] = useState<InspectorTab>("overview");
  const [savingStatus, setSavingStatus] = useState(false);
  const [statusError, setStatusError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setLoadError(null);
    setStatusError(null);

    fetch(`/api/applications/${jobId}`)
      .then(async (res) => {
        if (!res.ok) {
          const body = await res.json().catch(() => null);
          throw new Error(body?.error || "Couldn't load application.");
        }
        return (await res.json()) as ApplicationDetail;
      })
      .then((data) => {
        if (!cancelled) {
          setDetail(data);
          setLoading(false);
        }
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setLoadError(err instanceof Error ? err.message : "Couldn't load application.");
          setLoading(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [jobId]);

  async function handleStatusChange(nextStatus: ApplicationStatus) {
    if (!detail || savingStatus || nextStatus === detail.status) return;
    setSavingStatus(true);
    setStatusError(null);

    try {
      const res = await fetch(`/api/applications/${detail.job_id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: nextStatus }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.error || "Couldn't update status.");
      }
      const updated = (await res.json()) as ApplicationDetail;
      setDetail(updated);
      onStatusChanged(updated);
    } catch (err: unknown) {
      setStatusError(err instanceof Error ? err.message : "Couldn't update status.");
    } finally {
      setSavingStatus(false);
    }
  }

  const resumePreview = detail ? findResumePreview(detail.artifacts) : null;
  const resumePdf = detail ? findResumePdf(detail.artifacts) : null;
  const formScreenshots = detail ? findFormScreenshots(detail.artifacts) : [];

  return (
    <aside
      className="flex h-full w-[420px] shrink-0 flex-col border-l border-[var(--border-line)] bg-[var(--surface-canvas)]"
      aria-label="Application inspector"
    >
      <div className="flex h-12 items-center justify-between border-b border-[var(--border-line)] px-4">
        <span className="font-mono text-[12px] font-medium leading-4 text-[var(--ink-secondary)]">
          {formatJobId(jobId)}
        </span>
        <button
          type="button"
          onClick={onClose}
          aria-label="Close inspector"
          className="flex h-7 w-7 items-center justify-center rounded-[var(--radius-sm)] text-[var(--ink-secondary)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink-primary)]"
        >
          <X className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
        </button>
      </div>

      {loading ? (
        <div className="flex flex-1 flex-col gap-4 p-4">
          <div className="h-5 w-48 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
          <div className="h-4 w-32 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
          <div className="h-8 w-full rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
          <div className="mt-4 space-y-3">
            <div className="h-4 w-full rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
            <div className="h-4 w-5/6 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
            <div className="h-4 w-2/3 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
          </div>
        </div>
      ) : loadError || !detail ? (
        <div className="flex flex-1 flex-col items-start gap-3 p-4">
          <p className="text-[13px] leading-5 text-[var(--status-crimson)]">
            {loadError || "Couldn't load application."}
          </p>
          <button
            type="button"
            onClick={() => {
              setLoading(true);
              setLoadError(null);
              fetch(`/api/applications/${jobId}`)
                .then((r) => (r.ok ? r.json() : Promise.reject(new Error("Couldn't load application."))))
                .then((d: ApplicationDetail) => {
                  setDetail(d);
                  setLoading(false);
                })
                .catch(() => {
                  setLoadError("Couldn't load application.");
                  setLoading(false);
                });
            }}
            className="js-btn-secondary"
          >
            Retry
          </button>
        </div>
      ) : (
        <>
          <div className="flex flex-col gap-3 border-b border-[var(--border-line)] px-4 py-4">
            <div className="flex flex-col gap-1">
              <h2 className="text-[16px] font-semibold leading-6 text-[var(--ink-primary)]">
                {detail.title}
              </h2>
              <div className="text-[13px] leading-5 text-[var(--ink-secondary)]">
                {detail.company}
              </div>
            </div>

            <div className="flex items-center gap-3">
              <label
                htmlFor="inspector-status-select"
                className="text-[12px] font-medium leading-4 text-[var(--ink-secondary)]"
              >
                Status
              </label>
              <select
                id="inspector-status-select"
                value={detail.status}
                onChange={(e) => handleStatusChange(e.target.value as ApplicationStatus)}
                className="js-input flex-1"
              >
                {APPLICATION_STATUSES.map((st) => (
                  <option key={st} value={st}>
                    {formatStatusLabel(st)}
                  </option>
                ))}
              </select>
              {savingStatus ? (
                <span className="text-[12px] leading-4 text-[var(--ink-muted)]">Saving</span>
              ) : null}
            </div>

            {statusError ? (
              <p className="text-[12px] leading-4 text-[var(--status-crimson)]">{statusError}</p>
            ) : null}
          </div>

          <div
            className="flex items-center gap-4 border-b border-[var(--border-line)] px-4"
            role="tablist"
            aria-label="Application sections"
          >
            {(
              [
                { id: "overview", label: "Overview" },
                { id: "resume", label: "Resume" },
                { id: "activity", label: "Activity" },
                { id: "form", label: "ATS Form" },
              ] as const
            ).map((item) => {
              const isSelected = tab === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  role="tab"
                  aria-selected={isSelected}
                  onClick={() => setTab(item.id)}
                  className={`relative h-10 text-[13px] leading-5 transition-colors ${
                    isSelected
                      ? "font-medium text-[var(--ink-primary)]"
                      : "text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
                  }`}
                >
                  {item.label}
                  {isSelected ? (
                    <span className="absolute inset-x-0 bottom-0 h-[2px] bg-[var(--accent-primary)]" />
                  ) : null}
                </button>
              );
            })}
          </div>

          <div className="flex-1 overflow-y-auto px-4 py-4">
            {tab === "overview" ? (
              <div className="flex flex-col gap-5">
                <dl className="grid grid-cols-[104px_1fr] gap-x-3 gap-y-2 text-[13px] leading-5">
                  <dt className="text-[var(--ink-secondary)]">Location</dt>
                  <dd className="text-[var(--ink-primary)]">{detail.location || "Unspecified"}</dd>

                  <dt className="text-[var(--ink-secondary)]">ATS</dt>
                  <dd className="text-[var(--ink-primary)]">{formatProvider(detail.provider)}</dd>

                  {detail.external_id ? (
                    <>
                      <dt className="text-[var(--ink-secondary)]">External ID</dt>
                      <dd className="break-all font-mono text-[12px] leading-5 text-[var(--ink-primary)]">
                        {detail.external_id}
                      </dd>
                    </>
                  ) : null}

                  <dt className="text-[var(--ink-secondary)]">Canonical URL</dt>
                  <dd className="min-w-0">
                    <a
                      href={detail.url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex max-w-full items-center gap-1 break-all font-mono text-[12px] leading-5 text-[var(--accent-primary)] hover:underline"
                    >
                      <span className="truncate">{detail.canonical_url || detail.url}</span>
                      <ExternalLink className="h-3 w-3 shrink-0" strokeWidth={1.75} aria-hidden="true" />
                    </a>
                  </dd>

                  {detail.apply_url && detail.apply_url !== detail.url ? (
                    <>
                      <dt className="text-[var(--ink-secondary)]">Apply URL</dt>
                      <dd className="min-w-0">
                        <a
                          href={detail.apply_url}
                          target="_blank"
                          rel="noreferrer"
                          className="inline-flex max-w-full items-center gap-1 break-all font-mono text-[12px] leading-5 text-[var(--accent-primary)] hover:underline"
                        >
                          <span className="truncate">{detail.apply_url}</span>
                          <ExternalLink className="h-3 w-3 shrink-0" strokeWidth={1.75} aria-hidden="true" />
                        </a>
                      </dd>
                    </>
                  ) : null}

                  {detail.company_title_key ? (
                    <>
                      <dt className="text-[var(--ink-secondary)]">Dedupe key</dt>
                      <dd className="break-all font-mono text-[12px] leading-5 text-[var(--ink-secondary)]">
                        {detail.company_title_key}
                      </dd>
                    </>
                  ) : null}

                  {detail.triage_score !== null ? (
                    <>
                      <dt className="text-[var(--ink-secondary)]">Score</dt>
                      <dd className="tabular-nums font-medium text-[var(--ink-primary)]">
                        {formatScore(detail.triage_score)}
                      </dd>
                    </>
                  ) : null}

                  {detail.submitted_at ? (
                    <>
                      <dt className="text-[var(--ink-secondary)]">Submitted</dt>
                      <dd className="tabular-nums text-[var(--ink-primary)]">
                        {formatDateTime(detail.submitted_at)}
                      </dd>
                    </>
                  ) : null}

                  <dt className="text-[var(--ink-secondary)]">Updated</dt>
                  <dd className="tabular-nums text-[var(--ink-primary)]">
                    {formatDateTime(detail.updated_at)}
                  </dd>
                </dl>

                {detail.triage_rationale ? (
                  <div className="border-t border-[var(--border-line)] pt-4">
                    <h3 className="mb-2 text-[12px] font-medium leading-4 text-[var(--ink-secondary)]">
                      Triage rationale
                    </h3>
                    <p className="text-[13px] leading-5 text-[var(--ink-primary)]">
                      {detail.triage_rationale}
                    </p>
                  </div>
                ) : null}

                {detail.scope_reasons.length > 0 ? (
                  <div className="border-t border-[var(--border-line)] pt-4">
                    <h3 className="mb-2 text-[12px] font-medium leading-4 text-[var(--ink-secondary)]">
                      Scope reasons
                    </h3>
                    <ul className="space-y-1 text-[13px] leading-5 text-[var(--ink-primary)]">
                      {detail.scope_reasons.map((reason, idx) => (
                        <li key={`${reason}-${idx}`}>{reason}</li>
                      ))}
                    </ul>
                  </div>
                ) : null}

                {detail.matched_keywords.length > 0 ? (
                  <div className="border-t border-[var(--border-line)] pt-4">
                    <h3 className="mb-2 text-[12px] font-medium leading-4 text-[var(--ink-secondary)]">
                      Matched keywords
                    </h3>
                    <div className="flex flex-wrap gap-2">
                      {detail.matched_keywords.map((kw) => (
                        <span
                          key={kw}
                          className="rounded-[var(--radius-sm)] border border-[var(--border-line)] bg-[var(--surface-subtle)] px-2 py-1 text-[12px] leading-4 text-[var(--ink-primary)]"
                        >
                          {kw}
                        </span>
                      ))}
                    </div>
                  </div>
                ) : null}

                {detail.missing_keywords.length > 0 ? (
                  <div className="border-t border-[var(--border-line)] pt-4">
                    <h3 className="mb-2 text-[12px] font-medium leading-4 text-[var(--ink-secondary)]">
                      Missing keywords
                    </h3>
                    <div className="flex flex-wrap gap-2">
                      {detail.missing_keywords.map((kw) => (
                        <span
                          key={kw}
                          className="rounded-[var(--radius-sm)] border border-[var(--border-line)] bg-[var(--surface-canvas)] px-2 py-1 text-[12px] leading-4 text-[var(--ink-secondary)]"
                        >
                          {kw}
                        </span>
                      ))}
                    </div>
                  </div>
                ) : null}

                {detail.dedupe_aliases.length > 0 ? (
                  <div className="border-t border-[var(--border-line)] pt-4">
                    <h3 className="mb-2 text-[12px] font-medium leading-4 text-[var(--ink-secondary)]">
                      Duplicate aliases
                    </h3>
                    <div className="space-y-2">
                      {detail.dedupe_aliases.map((alias) => (
                        <div
                          key={alias.id}
                          className="flex flex-col gap-1 border-b border-[var(--border-line)] pb-2 last:border-b-0 last:pb-0"
                        >
                          <span className="break-all font-mono text-[12px] leading-4 text-[var(--ink-primary)]">
                            {alias.seen_url}
                          </span>
                          <div className="flex items-center justify-between text-[12px] leading-4 text-[var(--ink-secondary)]">
                            <span>{formatMatchBy(alias.matched_by)}</span>
                            <span className="tabular-nums">{formatDateTime(alias.last_seen_at)}</span>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                ) : null}
              </div>
            ) : null}

            {tab === "resume" ? (
              <div className="flex flex-col gap-4">
                {resumePreview || resumePdf ? (
                  <>
                    {resumePdf ? (
                      <div className="flex items-center justify-between gap-3">
                        <a
                          href={`/api/artifacts/${resumePdf.id}`}
                          download
                          className="js-btn-primary"
                        >
                          <Download className="h-3.5 w-3.5" strokeWidth={1.75} aria-hidden="true" />
                          <span>Download PDF</span>
                        </a>
                        <span className="tabular-nums text-[12px] leading-4 text-[var(--ink-secondary)]">
                          {formatDateTime(resumePdf.created_at)}
                        </span>
                      </div>
                    ) : null}

                    {resumePreview ? (
                      <div className="overflow-hidden rounded-[var(--radius-md)] border border-[var(--border-line)] bg-[var(--surface-subtle)]">
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        <img
                          src={`/api/artifacts/${resumePreview.id}`}
                          alt={`${detail.company} ${detail.title} tailored resume`}
                          className="block w-full"
                        />
                      </div>
                    ) : null}

                    {(resumePdf || resumePreview) ? (
                      <dl className="grid grid-cols-[72px_1fr] gap-x-3 gap-y-2 border-t border-[var(--border-line)] pt-4 text-[12px] leading-4">
                        <dt className="text-[var(--ink-secondary)]">SHA-256</dt>
                        <dd className="break-all font-mono text-[var(--ink-primary)]">
                          {(resumePdf ?? resumePreview)!.sha256}
                        </dd>
                      </dl>
                    ) : null}
                  </>
                ) : (
                  <div className="py-8">
                    <p className="text-[13px] font-medium leading-5 text-[var(--ink-primary)]">
                      No tailored resume yet
                    </p>
                  </div>
                )}
              </div>
            ) : null}

            {tab === "activity" ? (
              detail.events.length > 0 ? (
                <ol className="divide-y divide-[var(--border-line)]">
                  {detail.events.map((ev) => {
                    const summary = summarizePayload(ev.payload);
                    return (
                      <li key={ev.id} className="flex flex-col gap-1 py-3 first:pt-0">
                        <div className="flex items-center justify-between gap-3">
                          <span className="text-[13px] font-medium leading-5 text-[var(--ink-primary)]">
                            {formatEventType(ev.event_type)}
                          </span>
                          <span className="tabular-nums text-[12px] leading-4 text-[var(--ink-secondary)]">
                            {formatDateTime(ev.created_at)}
                          </span>
                        </div>
                        <div className="flex items-center justify-between gap-3 text-[12px] leading-4 text-[var(--ink-secondary)]">
                          <span>{ev.actor}</span>
                          {summary ? <span className="truncate text-[var(--ink-primary)]">{summary}</span> : null}
                        </div>
                      </li>
                    );
                  })}
                </ol>
              ) : (
                <div className="py-8">
                  <p className="text-[13px] font-medium leading-5 text-[var(--ink-primary)]">
                    No recorded activity
                  </p>
                </div>
              )
            ) : null}

            {tab === "form" ? (
              formScreenshots.length > 0 ? (
                <div className="flex flex-col gap-5">
                  {formScreenshots.map((shot) => (
                    <div key={shot.id} className="flex flex-col gap-2">
                      <div className="flex items-center justify-between text-[12px] leading-4">
                        <span className="font-medium text-[var(--ink-primary)]">
                          {formatEventType(shot.kind)}
                        </span>
                        <span className="tabular-nums text-[var(--ink-secondary)]">
                          {formatDateTime(shot.created_at)}
                        </span>
                      </div>
                      <div className="overflow-hidden rounded-[var(--radius-md)] border border-[var(--border-line)] bg-[var(--surface-subtle)]">
                        {/* eslint-disable-next-line @next/next/no-img-element */}
                        <img
                          src={`/api/artifacts/${shot.id}`}
                          alt={`${detail.company} ${shot.kind}`}
                          className="block w-full"
                        />
                      </div>
                    </div>
                  ))}
                </div>
              ) : (
                <div className="py-8">
                  <p className="text-[13px] font-medium leading-5 text-[var(--ink-primary)]">
                    No form screenshots yet
                  </p>
                </div>
              )
            ) : null}
          </div>
        </>
      )}
    </aside>
  );
}
