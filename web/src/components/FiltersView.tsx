"use client";

import { useCallback, useEffect, useState } from "react";
import { X } from "lucide-react";
import type { SubmitMode, TargetingFilterConfig } from "@/lib/types";

interface FiltersViewProps {
  onMutated: () => void;
}

interface TagListFieldProps {
  id: string;
  label: string;
  values: string[];
  placeholder: string;
  onChange: (next: string[]) => void;
}

function TagListField({ id, label, values, placeholder, onChange }: TagListFieldProps) {
  const [draft, setDraft] = useState("");

  function commitRaw(raw: string) {
    const parts = raw
      .split(",")
      .map((s) => s.trim())
      .filter(Boolean);
    if (parts.length === 0) return;

    const existingLower = new Set(values.map((v) => v.toLowerCase()));
    const merged = [...values];
    for (const part of parts) {
      if (!existingLower.has(part.toLowerCase())) {
        merged.push(part);
        existingLower.add(part.toLowerCase());
      }
    }
    onChange(merged);
    setDraft("");
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLInputElement>) {
    if (e.key === "Enter" || e.key === ",") {
      e.preventDefault();
      commitRaw(draft);
    } else if (e.key === "Backspace" && draft === "" && values.length > 0) {
      onChange(values.slice(0, -1));
    }
  }

  return (
    <div className="flex flex-col gap-2">
      <label
        htmlFor={id}
        className="text-[13px] font-medium leading-5 text-[var(--ink-primary)]"
      >
        {label}
      </label>

      <div className="flex min-h-[40px] flex-wrap items-center gap-2 rounded-[var(--radius-sm)] border border-[var(--border-strong)] bg-[var(--surface-canvas)] p-2 focus-within:border-[var(--accent-primary)] focus-within:outline focus-within:outline-2 focus-within:outline-offset-[-1px] focus-within:outline-[var(--accent-primary)]">
        {values.map((item) => (
          <span
            key={item}
            className="inline-flex items-center gap-1 rounded-[var(--radius-sm)] border border-[var(--border-line)] bg-[var(--surface-subtle)] px-2 py-1 text-[12px] leading-4 text-[var(--ink-primary)]"
          >
            <span>{item}</span>
            <button
              type="button"
              onClick={() => onChange(values.filter((v) => v !== item))}
              aria-label={`Remove ${item}`}
              className="text-[var(--ink-muted)] hover:text-[var(--ink-primary)]"
            >
              <X className="h-3 w-3" strokeWidth={1.75} aria-hidden="true" />
            </button>
          </span>
        ))}
        <input
          id={id}
          type="text"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={handleKeyDown}
          onBlur={() => {
            if (draft.trim()) commitRaw(draft);
          }}
          placeholder={values.length === 0 ? placeholder : ""}
          className="min-w-[140px] flex-1 bg-transparent text-[13px] leading-5 text-[var(--ink-primary)] placeholder:text-[var(--ink-muted)] focus:outline-none"
        />
      </div>
    </div>
  );
}

export function FiltersView({ onMutated }: FiltersViewProps) {
  const [config, setConfig] = useState<TargetingFilterConfig | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [seedInput, setSeedInput] = useState("");
  const [distilling, setDistilling] = useState(false);
  const [distillMessage, setDistillMessage] = useState<string | null>(null);
  const [distillError, setDistillError] = useState<string | null>(null);

  const [saving, setSaving] = useState(false);
  const [saveMessage, setSaveMessage] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);

  const loadFilters = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const res = await fetch("/api/filters");
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.error || "Couldn't load filters.");
      }
      const data = (await res.json()) as { filter: TargetingFilterConfig };
      setConfig(data.filter);
      setSeedInput(data.filter.seed_role_text ?? "");
    } catch (err: unknown) {
      setLoadError(err instanceof Error ? err.message : "Couldn't load filters.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadFilters();
  }, [loadFilters]);

  async function handleDistill(e: React.FormEvent) {
    e.preventDefault();
    if (distilling || !config) return;

    setDistilling(true);
    setDistillError(null);
    setDistillMessage(null);
    setSaveMessage(null);

    const trimmedSeed = seedInput.trim();
    const isShortTitle = trimmedSeed.length > 0 && trimmedSeed.length <= 90 && !trimmedSeed.includes("\n");

    try {
      const res = await fetch("/api/filters/auto-distill", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...(isShortTitle ? { seed_title: trimmedSeed } : {}),
          ...(!isShortTitle && trimmedSeed ? { seed_job_text: trimmedSeed } : {}),
          save: false,
        }),
      });
      const body = await res.json().catch(() => null);
      if (!res.ok) {
        throw new Error(body?.error || "Couldn't distill filters from resume.");
      }

      const distilled = (body as { distilled: Partial<TargetingFilterConfig> }).distilled;
      setConfig((prev) => {
        if (!prev) return prev;
        return {
          ...prev,
          include_titles: distilled.include_titles ?? prev.include_titles,
          exclude_titles: distilled.exclude_titles ?? prev.exclude_titles,
          preferred_locations: distilled.preferred_locations ?? prev.preferred_locations,
          exclude_locations: distilled.exclude_locations ?? prev.exclude_locations,
          allow_remote:
            typeof distilled.allow_remote === "boolean"
              ? distilled.allow_remote
              : prev.allow_remote,
          company_blocklist: distilled.company_blocklist ?? prev.company_blocklist,
          priority_companies: distilled.priority_companies ?? prev.priority_companies,
          must_have_keywords: distilled.must_have_keywords ?? prev.must_have_keywords,
          nice_to_have_keywords: distilled.nice_to_have_keywords ?? prev.nice_to_have_keywords,
          min_triage_score:
            typeof distilled.min_triage_score === "number"
              ? distilled.min_triage_score
              : prev.min_triage_score,
          source: "resume_auto",
          seed_role_text: trimmedSeed || null,
        };
      });
      setDistillMessage("Populated from experience bank.");
    } catch (err: unknown) {
      setDistillError(
        err instanceof Error ? err.message : "Couldn't distill filters from resume.",
      );
    } finally {
      setDistilling(false);
    }
  }

  async function handleSave() {
    if (!config || saving) return;

    if (config.min_triage_score < 0 || config.min_triage_score > 10) {
      setSaveError("Min triage score must be between 0 and 10.");
      return;
    }
    if (config.reapply_cooldown_days < 0) {
      setSaveError("Reapply cooldown must be 0 or greater.");
      return;
    }
    if (config.max_applications_per_day < 1) {
      setSaveError("Daily apply cap must be at least 1.");
      return;
    }

    setSaving(true);
    setSaveError(null);
    setSaveMessage(null);

    try {
      const res = await fetch("/api/filters", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          ...config,
          seed_role_text: seedInput.trim() || null,
        }),
      });
      const body = await res.json().catch(() => null);
      if (!res.ok) {
        throw new Error(body?.error || "Couldn't save filters.");
      }
      const saved = (body as { filter: TargetingFilterConfig }).filter;
      setConfig(saved);
      setSaveMessage("Saved.");
      onMutated();
    } catch (err: unknown) {
      setSaveError(err instanceof Error ? err.message : "Couldn't save filters.");
    } finally {
      setSaving(false);
    }
  }

  function updateField<K extends keyof TargetingFilterConfig>(
    key: K,
    value: TargetingFilterConfig[K],
  ) {
    setSaveMessage(null);
    setSaveError(null);
    setConfig((prev) => (prev ? { ...prev, [key]: value } : prev));
  }

  return (
    <div className="flex h-full min-w-0 flex-1 flex-col overflow-hidden">
      <header className="flex h-12 shrink-0 items-center justify-between border-b border-[var(--border-line)] px-6">
        <h1 className="text-[16px] font-semibold leading-6 text-[var(--ink-primary)]">
          Filters
        </h1>

        <div className="flex items-center gap-3">
          {saveError ? (
            <span className="text-[13px] leading-5 text-[var(--status-crimson)]">{saveError}</span>
          ) : null}
          {saveMessage ? (
            <span className="text-[13px] leading-5 text-[var(--status-emerald)]">
              {saveMessage}
            </span>
          ) : null}
          <button type="button" onClick={() => void handleSave()} className="js-btn-primary">
            {saving ? "Saving" : "Save filters"}
          </button>
        </div>
      </header>

      <div className="min-h-0 flex-1 overflow-y-auto">
        {loadError ? (
          <div className="flex flex-col items-start gap-3 px-6 py-8">
            <p className="text-[13px] leading-5 text-[var(--status-crimson)]">{loadError}</p>
            <button type="button" onClick={() => void loadFilters()} className="js-btn-secondary">
              Retry
            </button>
          </div>
        ) : loading || !config ? (
          <div className="max-w-[960px] space-y-6 px-6 py-6">
            <div className="h-10 w-full rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
            <div className="grid grid-cols-2 gap-6">
              <div className="h-20 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
              <div className="h-20 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
              <div className="h-20 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
              <div className="h-20 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
            </div>
          </div>
        ) : (
          <>
            <section className="border-b border-[var(--border-line)] bg-[var(--surface-subtle)] px-6 py-4">
              <form onSubmit={handleDistill} className="flex max-w-[960px] flex-col gap-2">
                <div className="flex items-end gap-3">
                  <div className="flex flex-1 flex-col gap-1">
                    <label
                      htmlFor="seed-role"
                      className="text-[12px] font-medium leading-4 text-[var(--ink-secondary)]"
                    >
                      Sample target role or job description (optional)
                    </label>
                    <input
                      id="seed-role"
                      type="text"
                      value={seedInput}
                      onChange={(e) => setSeedInput(e.target.value)}
                      placeholder="Staff Backend Engineer, distributed systems, Go, Temporal"
                      className="js-input w-full"
                    />
                  </div>
                  <button type="submit" className="js-btn-secondary">
                    {distilling ? "Distilling" : "Distill from resume"}
                  </button>
                </div>
                {distillError ? (
                  <p className="text-[13px] leading-5 text-[var(--status-crimson)]">
                    {distillError}
                  </p>
                ) : null}
                {distillMessage ? (
                  <p className="text-[13px] leading-5 text-[var(--status-emerald)]">
                    {distillMessage}
                  </p>
                ) : null}
              </form>
            </section>

            <div className="max-w-[960px] space-y-6 px-6 py-6">
              <section className="space-y-4">
                <h2 className="text-[14px] font-semibold leading-5 text-[var(--ink-primary)]">
                  Titles and keywords
                </h2>
                <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
                  <TagListField
                    id="filter-include-titles"
                    label="Include titles"
                    values={config.include_titles}
                    placeholder="Senior Software Engineer"
                    onChange={(next) => updateField("include_titles", next)}
                  />
                  <TagListField
                    id="filter-exclude-titles"
                    label="Exclude titles"
                    values={config.exclude_titles}
                    placeholder="Intern, Manager"
                    onChange={(next) => updateField("exclude_titles", next)}
                  />
                  <TagListField
                    id="filter-must-keywords"
                    label="Must-have keywords"
                    values={config.must_have_keywords}
                    placeholder="Go, TypeScript, Distributed Systems"
                    onChange={(next) => updateField("must_have_keywords", next)}
                  />
                  <TagListField
                    id="filter-nice-keywords"
                    label="Nice-to-have keywords"
                    values={config.nice_to_have_keywords}
                    placeholder="Temporal, Postgres, LLMs"
                    onChange={(next) => updateField("nice_to_have_keywords", next)}
                  />
                </div>
              </section>

              <section className="space-y-4 border-t border-[var(--border-line)] pt-6">
                <h2 className="text-[14px] font-semibold leading-5 text-[var(--ink-primary)]">
                  Locations and companies
                </h2>
                <div className="grid grid-cols-1 gap-5 md:grid-cols-2">
                  <TagListField
                    id="filter-preferred-locations"
                    label="Preferred locations"
                    values={config.preferred_locations}
                    placeholder="San Francisco, Bay Area, Remote"
                    onChange={(next) => updateField("preferred_locations", next)}
                  />
                  <TagListField
                    id="filter-exclude-locations"
                    label="Exclude locations"
                    values={config.exclude_locations}
                    placeholder="Europe, Canada"
                    onChange={(next) => updateField("exclude_locations", next)}
                  />
                  <TagListField
                    id="filter-priority-companies"
                    label="Priority companies"
                    values={config.priority_companies}
                    placeholder="Temporal, Anthropic"
                    onChange={(next) => updateField("priority_companies", next)}
                  />
                  <TagListField
                    id="filter-company-blocklist"
                    label="Company blocklist"
                    values={config.company_blocklist}
                    placeholder="Current employer"
                    onChange={(next) => updateField("company_blocklist", next)}
                  />
                </div>

                <div className="flex items-center gap-3 pt-1">
                  <button
                    id="filter-allow-remote"
                    type="button"
                    role="switch"
                    aria-checked={config.allow_remote}
                    onClick={() => updateField("allow_remote", !config.allow_remote)}
                    className={`relative inline-flex h-5 w-9 items-center rounded-full border transition-colors ${
                      config.allow_remote
                        ? "border-[var(--ink-primary)] bg-[var(--ink-primary)]"
                        : "border-[var(--border-strong)] bg-[var(--surface-rail)]"
                    }`}
                  >
                    <span
                      className={`inline-block h-3.5 w-3.5 rounded-full transition-transform ${
                        config.allow_remote
                          ? "translate-x-4 bg-[var(--surface-canvas)]"
                          : "translate-x-0.5 bg-[var(--ink-secondary)]"
                      }`}
                    />
                  </button>
                  <label
                    htmlFor="filter-allow-remote"
                    className="cursor-pointer text-[13px] font-medium leading-5 text-[var(--ink-primary)]"
                  >
                    Allow remote roles
                  </label>
                </div>
              </section>

              <section className="space-y-4 border-t border-[var(--border-line)] pt-6">
                <h2 className="text-[14px] font-semibold leading-5 text-[var(--ink-primary)]">
                  Thresholds and pacing
                </h2>
                <div className="grid grid-cols-2 gap-4 md:grid-cols-4">
                  <div className="flex flex-col gap-1">
                    <label
                      htmlFor="filter-min-score"
                      className="text-[12px] font-medium leading-4 text-[var(--ink-secondary)]"
                    >
                      Min triage score
                    </label>
                    <input
                      id="filter-min-score"
                      type="number"
                      min={0}
                      max={10}
                      step={0.5}
                      value={config.min_triage_score}
                      onChange={(e) => updateField("min_triage_score", Number(e.target.value))}
                      className="js-input tabular-nums w-full"
                    />
                  </div>

                  <div className="flex flex-col gap-1">
                    <label
                      htmlFor="filter-cooldown"
                      className="text-[12px] font-medium leading-4 text-[var(--ink-secondary)]"
                    >
                      Reapply cooldown (days)
                    </label>
                    <input
                      id="filter-cooldown"
                      type="number"
                      min={0}
                      step={1}
                      value={config.reapply_cooldown_days}
                      onChange={(e) =>
                        updateField("reapply_cooldown_days", Number(e.target.value))
                      }
                      className="js-input tabular-nums w-full"
                    />
                  </div>

                  <div className="flex flex-col gap-1">
                    <label
                      htmlFor="filter-daily-cap"
                      className="text-[12px] font-medium leading-4 text-[var(--ink-secondary)]"
                    >
                      Daily apply cap
                    </label>
                    <input
                      id="filter-daily-cap"
                      type="number"
                      min={1}
                      step={1}
                      value={config.max_applications_per_day}
                      onChange={(e) =>
                        updateField("max_applications_per_day", Number(e.target.value))
                      }
                      className="js-input tabular-nums w-full"
                    />
                  </div>

                  <div className="flex flex-col gap-1">
                    <label
                      htmlFor="filter-submit-mode"
                      className="text-[12px] font-medium leading-4 text-[var(--ink-secondary)]"
                    >
                      Submit mode
                    </label>
                    <select
                      id="filter-submit-mode"
                      value={config.submit_default_mode}
                      onChange={(e) =>
                        updateField("submit_default_mode", e.target.value as SubmitMode)
                      }
                      className="js-input w-full"
                    >
                      <option value="stage">Stage</option>
                      <option value="dry-run">Dry run</option>
                      <option value="auto">Auto</option>
                    </select>
                  </div>
                </div>
              </section>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
