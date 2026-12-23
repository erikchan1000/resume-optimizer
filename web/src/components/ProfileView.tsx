"use client";

import { Fragment, useCallback, useEffect, useMemo, useState } from "react";
import { ChevronDown, ChevronRight, Search } from "lucide-react";

interface CandidateContextPrompt {
  id: number;
  prompt_key: string;
  category: string;
  question: string;
  rubric_guidance: string | null;
  evidence_hints: string[];
  answer: string | null;
  sort_order: number;
  updated_at: string | null;
}

interface CandidateAchievement {
  id: number;
  slug: string;
  title: string;
  project_or_company: string;
  timeframe: string;
  category: string;
  summary: string;
  technical_details: string;
  impact: string;
  truth_caveats: string | null;
  tags: string[];
  source_ref: string | null;
  created_at: string;
  updated_at: string;
}

interface CandidateContextResponse {
  answered_count: number;
  total_prompts: number;
  prompts: CandidateContextPrompt[];
  achievements: CandidateAchievement[];
}

interface ProfileViewProps {
  onUpdated: () => void | Promise<void>;
}

type ProfileSubTab = "discovery" | "achievements";

const CATEGORY_LABELS: Record<string, string> = {
  positioning: "Positioning",
  technical_depth: "Technical depth",
  "technical-depth": "Technical depth",
  leadership: "Leadership & collaboration",
  leadership_collaboration: "Leadership & collaboration",
  "leadership-collaboration": "Leadership & collaboration",
  leadership_and_collaboration: "Leadership & collaboration",
  collaboration: "Leadership & collaboration",
  goals: "Goals & fit",
  goals_fit: "Goals & fit",
  "goals-fit": "Goals & fit",
  goals_and_fit: "Goals & fit",
  fit: "Goals & fit",
};

function formatCategoryLabel(raw: string): string {
  const normalizedKey = raw.trim().toLowerCase();
  if (normalizedKey in CATEGORY_LABELS) {
    return CATEGORY_LABELS[normalizedKey];
  }
  const spaced = raw.replaceAll("_", " ").replaceAll("-", " ").trim();
  if (!spaced) return "General";
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

interface AchievementFormState {
  title: string;
  project_or_company: string;
  timeframe: string;
  category: string;
  summary: string;
  technical_details: string;
  impact: string;
  truth_caveats: string;
  tags: string;
  source_ref: string;
}

const EMPTY_ACHIEVEMENT_FORM: AchievementFormState = {
  title: "",
  project_or_company: "",
  timeframe: "",
  category: "",
  summary: "",
  technical_details: "",
  impact: "",
  truth_caveats: "",
  tags: "",
  source_ref: "",
};

export function ProfileView({ onUpdated }: ProfileViewProps) {
  const [subTab, setSubTab] = useState<ProfileSubTab>("discovery");

  const [contextData, setContextData] = useState<CandidateContextResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [expandedHints, setExpandedHints] = useState<Record<string, boolean>>({});
  const [savingAnswers, setSavingAnswers] = useState(false);
  const [saveMessage, setSaveMessage] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);

  const [searchQuery, setSearchQuery] = useState("");
  const [showAddForm, setShowAddForm] = useState(false);
  const [formState, setFormState] = useState<AchievementFormState>(EMPTY_ACHIEVEMENT_FORM);
  const [creatingAchievement, setCreatingAchievement] = useState(false);
  const [createError, setCreateError] = useState<string | null>(null);

  const [expandedAchievementId, setExpandedAchievementId] = useState<number | null>(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState<number | null>(null);
  const [deletingId, setDeletingId] = useState<number | null>(null);
  const [rowError, setRowError] = useState<string | null>(null);

  const syncDraftsFromPrompts = useCallback((prompts: CandidateContextPrompt[]) => {
    const nextDrafts: Record<string, string> = {};
    for (const prompt of prompts) {
      nextDrafts[prompt.prompt_key] = prompt.answer ?? "";
    }
    setDrafts(nextDrafts);
  }, []);

  const loadProfileContext = useCallback(async () => {
    setLoading(true);
    setLoadError(null);
    try {
      const res = await fetch("/api/profile/context");
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.error || "Couldn't load profile context.");
      }
      const data = (await res.json()) as CandidateContextResponse;
      setContextData(data);
      syncDraftsFromPrompts(data.prompts);
    } catch (err: unknown) {
      setLoadError(err instanceof Error ? err.message : "Couldn't load profile context.");
    } finally {
      setLoading(false);
    }
  }, [syncDraftsFromPrompts]);

  useEffect(() => {
    void loadProfileContext();
  }, [loadProfileContext]);

  const sortedPrompts = useMemo(() => {
    if (!contextData) return [];
    return [...contextData.prompts].sort((a, b) => a.sort_order - b.sort_order);
  }, [contextData]);

  const groupedPrompts = useMemo(() => {
    const groups = new Map<string, CandidateContextPrompt[]>();
    for (const prompt of sortedPrompts) {
      const label = formatCategoryLabel(prompt.category);
      const bucket = groups.get(label);
      if (bucket) {
        bucket.push(prompt);
      } else {
        groups.set(label, [prompt]);
      }
    }
    return Array.from(groups.entries()).map(([label, prompts]) => ({
      label,
      prompts,
    }));
  }, [sortedPrompts]);

  const dirtyPrompts = useMemo(() => {
    return sortedPrompts.filter((prompt) => {
      const current = drafts[prompt.prompt_key] ?? "";
      const saved = prompt.answer ?? "";
      return current !== saved;
    });
  }, [sortedPrompts, drafts]);

  const filteredAchievements = useMemo(() => {
    if (!contextData) return [];
    const q = searchQuery.trim().toLowerCase();
    if (!q) return contextData.achievements;
    return contextData.achievements.filter((item) => {
      const haystack = [
        item.title,
        item.project_or_company,
        item.timeframe,
        item.category,
        item.summary,
        item.technical_details,
        item.impact,
        item.slug,
        ...item.tags,
      ]
        .join(" ")
        .toLowerCase();
      return haystack.includes(q);
    });
  }, [contextData, searchQuery]);

  function handleDraftChange(promptKey: string, value: string) {
    setSaveMessage(null);
    setSaveError(null);
    setDrafts((prev) => ({ ...prev, [promptKey]: value }));
  }

  function toggleEvidence(promptKey: string) {
    setExpandedHints((prev) => ({
      ...prev,
      [promptKey]: !prev[promptKey],
    }));
  }

  async function handleSaveAnswers() {
    if (savingAnswers || !contextData) return;

    if (dirtyPrompts.length === 0) {
      setSaveError(null);
      setSaveMessage("No changes.");
      return;
    }

    setSavingAnswers(true);
    setSaveError(null);
    setSaveMessage(null);

    try {
      const res = await fetch("/api/profile/context", {
        method: "PUT",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          answers: dirtyPrompts.map((prompt) => ({
            prompt_key: prompt.prompt_key,
            answer: drafts[prompt.prompt_key] ?? "",
          })),
        }),
      });
      const body = await res.json().catch(() => null);
      if (!res.ok) {
        throw new Error(body?.error || "Couldn't save answers.");
      }

      const updated = body as CandidateContextResponse;
      setContextData(updated);
      syncDraftsFromPrompts(updated.prompts);
      setSaveMessage("Saved.");
      void onUpdated();
    } catch (err: unknown) {
      setSaveError(err instanceof Error ? err.message : "Couldn't save answers.");
    } finally {
      setSavingAnswers(false);
    }
  }

  function updateAchievementField<K extends keyof AchievementFormState>(
    key: K,
    value: AchievementFormState[K],
  ) {
    setCreateError(null);
    setFormState((prev) => ({ ...prev, [key]: value }));
  }

  async function handleCreateAchievement(e: React.FormEvent) {
    e.preventDefault();
    if (creatingAchievement) return;

    const title = formState.title.trim();
    const projectOrCompany = formState.project_or_company.trim();
    const summary = formState.summary.trim();

    if (!title || !projectOrCompany || !summary) {
      setCreateError("Enter a title, project or company, and summary.");
      return;
    }

    const tags = formState.tags
      .split(",")
      .map((tag) => tag.trim())
      .filter(Boolean);

    setCreatingAchievement(true);
    setCreateError(null);

    try {
      const res = await fetch("/api/profile/achievements", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          title,
          project_or_company: projectOrCompany,
          timeframe: formState.timeframe.trim(),
          category: formState.category.trim(),
          summary,
          technical_details: formState.technical_details.trim(),
          impact: formState.impact.trim(),
          truth_caveats: formState.truth_caveats.trim() || null,
          tags,
          source_ref: formState.source_ref.trim() || null,
        }),
      });
      const body = await res.json().catch(() => null);
      if (!res.ok) {
        throw new Error(body?.error || "Couldn't save achievement.");
      }

      const created = body as CandidateAchievement;
      setContextData((prev) =>
        prev
          ? {
              ...prev,
              achievements: [created, ...prev.achievements],
            }
          : prev,
      );
      setFormState(EMPTY_ACHIEVEMENT_FORM);
      setShowAddForm(false);
      setExpandedAchievementId(created.id);
      void onUpdated();
    } catch (err: unknown) {
      setCreateError(err instanceof Error ? err.message : "Couldn't save achievement.");
    } finally {
      setCreatingAchievement(false);
    }
  }

  async function handleDeleteAchievement(achievementId: number) {
    if (deletingId !== null) return;
    setDeletingId(achievementId);
    setRowError(null);

    try {
      const res = await fetch(`/api/profile/achievements/${achievementId}`, {
        method: "DELETE",
      });
      const body = await res.json().catch(() => null);
      if (!res.ok) {
        throw new Error(body?.error || "Couldn't remove achievement.");
      }

      setConfirmDeleteId(null);
      setExpandedAchievementId((prev) => (prev === achievementId ? null : prev));
      setContextData((prev) =>
        prev
          ? {
              ...prev,
              achievements: prev.achievements.filter((item) => item.id !== achievementId),
            }
          : prev,
      );
      void onUpdated();
    } catch (err: unknown) {
      setRowError(err instanceof Error ? err.message : "Couldn't remove achievement.");
    } finally {
      setDeletingId(null);
    }
  }

  const achievementsCount = contextData ? contextData.achievements.length : 0;
  const totalPrompts = contextData ? contextData.total_prompts : 0;
  const answeredCount = contextData ? contextData.answered_count : 0;

  return (
    <div className="flex h-full min-w-0 flex-1 flex-col overflow-hidden">
      <header className="flex h-12 shrink-0 items-center justify-between gap-4 border-b border-[var(--border-line)] px-6">
        <h1 className="text-[16px] font-semibold leading-6 text-[var(--ink-primary)]">
          Profile
        </h1>

        <div className="flex items-center gap-3">
          {subTab === "discovery" ? (
            <>
              {saveError ? (
                <span className="text-[13px] leading-5 text-[var(--status-crimson)]">
                  {saveError}
                </span>
              ) : null}
              {saveMessage ? (
                <span className="text-[13px] leading-5 text-[var(--status-emerald)]">
                  {saveMessage}
                </span>
              ) : null}
              <button
                type="button"
                onClick={() => void handleSaveAnswers()}
                className="js-btn-primary"
              >
                {savingAnswers ? "Saving" : "Save answers"}
              </button>
            </>
          ) : !showAddForm ? (
            <button
              type="button"
              onClick={() => {
                setCreateError(null);
                setShowAddForm(true);
              }}
              className="js-btn-primary"
            >
              Add achievement
            </button>
          ) : null}
        </div>
      </header>

      <div
        className="flex h-10 shrink-0 items-center gap-6 border-b border-[var(--border-line)] px-6"
        role="tablist"
        aria-label="Profile sections"
      >
        <button
          type="button"
          role="tab"
          aria-selected={subTab === "discovery"}
          onClick={() => setSubTab("discovery")}
          className={`relative flex h-10 items-center gap-2 text-[13px] leading-5 transition-colors ${
            subTab === "discovery"
              ? "font-medium text-[var(--ink-primary)]"
              : "text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
          }`}
        >
          <span>Discovery</span>
          {totalPrompts > 0 ? (
            <span className="tabular-nums text-[12px] font-normal leading-4 text-[var(--ink-secondary)]">
              {answeredCount}/{totalPrompts}
            </span>
          ) : null}
          {subTab === "discovery" ? (
            <span className="absolute inset-x-0 bottom-0 h-[2px] bg-[var(--accent-primary)]" />
          ) : null}
        </button>

        <button
          type="button"
          role="tab"
          aria-selected={subTab === "achievements"}
          onClick={() => setSubTab("achievements")}
          className={`relative flex h-10 items-center gap-2 text-[13px] leading-5 transition-colors ${
            subTab === "achievements"
              ? "font-medium text-[var(--ink-primary)]"
              : "text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
          }`}
        >
          <span>Achievements</span>
          {achievementsCount > 0 ? (
            <span className="tabular-nums text-[12px] font-normal leading-4 text-[var(--ink-secondary)]">
              {achievementsCount}
            </span>
          ) : null}
          {subTab === "achievements" ? (
            <span className="absolute inset-x-0 bottom-0 h-[2px] bg-[var(--accent-primary)]" />
          ) : null}
        </button>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto">
        {loadError ? (
          <div className="flex flex-col items-start gap-3 px-6 py-8">
            <p className="text-[13px] leading-5 text-[var(--status-crimson)]">{loadError}</p>
            <button
              type="button"
              onClick={() => void loadProfileContext()}
              className="js-btn-secondary"
            >
              Retry
            </button>
          </div>
        ) : loading || !contextData ? (
          <div className="max-w-[840px] space-y-6 px-6 py-6">
            {Array.from({ length: 4 }).map((_, idx) => (
              <div key={idx} className="space-y-3 border-b border-[var(--border-line)] pb-6">
                <div className="h-4 w-72 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
                <div className="h-20 w-full rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
              </div>
            ))}
          </div>
        ) : subTab === "discovery" ? (
          groupedPrompts.length === 0 ? (
            <div className="px-6 py-12">
              <p className="text-[14px] font-medium leading-5 text-[var(--ink-primary)]">
                No discovery prompts configured
              </p>
            </div>
          ) : (
            <div className="max-w-[840px] px-6 py-6">
              {groupedPrompts.map((group, groupIndex) => (
                <section
                  key={group.label}
                  className={
                    groupIndex === 0
                      ? "pb-8"
                      : "border-t border-[var(--border-line)] pt-8 pb-8"
                  }
                >
                  <h2 className="mb-4 text-[14px] font-semibold leading-5 text-[var(--ink-primary)]">
                    {group.label}
                  </h2>

                  <div className="divide-y divide-[var(--border-line)]">
                    {group.prompts.map((prompt) => {
                      const draftValue = drafts[prompt.prompt_key] ?? "";
                      const isAnswered = (prompt.answer ?? "").trim().length > 0;
                      const hasEvidence =
                        prompt.evidence_hints.length > 0 ||
                        Boolean(prompt.rubric_guidance && prompt.rubric_guidance.trim());
                      const evidenceOpen = Boolean(expandedHints[prompt.prompt_key]);
                      const inputId = `profile-prompt-${prompt.prompt_key}`;

                      return (
                        <div key={prompt.prompt_key} className="flex flex-col gap-3 py-5 first:pt-2">
                          <div className="flex items-start justify-between gap-4">
                            <label
                              htmlFor={inputId}
                              className="text-[14px] font-medium leading-5 text-[var(--ink-primary)]"
                            >
                              {prompt.question}
                            </label>
                            <span
                              className={`shrink-0 text-[12px] leading-4 ${
                                isAnswered
                                  ? "font-medium text-[var(--ink-secondary)]"
                                  : "text-[var(--ink-muted)]"
                              }`}
                            >
                              {isAnswered ? "Answered" : "Unanswered"}
                            </span>
                          </div>

                          {hasEvidence ? (
                            <div className="flex flex-col items-start gap-2">
                              <button
                                type="button"
                                aria-expanded={evidenceOpen}
                                onClick={() => toggleEvidence(prompt.prompt_key)}
                                className="inline-flex h-6 items-center gap-1 text-[12px] font-medium leading-4 text-[var(--ink-secondary)] transition-colors hover:text-[var(--ink-primary)]"
                              >
                                {evidenceOpen ? (
                                  <ChevronDown
                                    className="h-4 w-4 shrink-0"
                                    strokeWidth={1.75}
                                    aria-hidden="true"
                                  />
                                ) : (
                                  <ChevronRight
                                    className="h-4 w-4 shrink-0"
                                    strokeWidth={1.75}
                                    aria-hidden="true"
                                  />
                                )}
                                <span>Evidence</span>
                              </button>

                              {evidenceOpen ? (
                                <div className="w-full space-y-2 border-l border-[var(--border-line)] pl-4">
                                  {prompt.rubric_guidance && prompt.rubric_guidance.trim() ? (
                                    <p className="text-[12px] leading-4 text-[var(--ink-muted)]">
                                      {prompt.rubric_guidance}
                                    </p>
                                  ) : null}
                                  {prompt.evidence_hints.length > 0 ? (
                                    <ul className="list-disc space-y-1 pl-4 text-[12px] leading-4 text-[var(--ink-secondary)]">
                                      {prompt.evidence_hints.map((hint, idx) => (
                                        <li key={idx}>{hint}</li>
                                      ))}
                                    </ul>
                                  ) : null}
                                </div>
                              ) : null}
                            </div>
                          ) : null}

                          <textarea
                            id={inputId}
                            rows={3}
                            value={draftValue}
                            onChange={(e) =>
                              handleDraftChange(prompt.prompt_key, e.target.value)
                            }
                            placeholder="Write your answer..."
                            className="js-textarea w-full resize-y"
                          />
                        </div>
                      );
                    })}
                  </div>
                </section>
              ))}
            </div>
          )
        ) : (
          <div className="flex flex-col">
            <div className="flex items-center justify-between gap-4 border-b border-[var(--border-line)] px-6 py-3">
              <div className="relative w-full max-w-[360px]">
                <Search
                  className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[var(--ink-muted)]"
                  strokeWidth={1.75}
                  aria-hidden="true"
                />
                <input
                  type="search"
                  value={searchQuery}
                  onChange={(e) => setSearchQuery(e.target.value)}
                  placeholder="Search achievements, tech, tags"
                  aria-label="Search achievements"
                  className="js-input w-full pl-8"
                />
              </div>
            </div>

            {showAddForm ? (
              <section className="border-b border-[var(--border-line)] bg-[var(--surface-subtle)] px-6 py-5">
                <form
                  onSubmit={handleCreateAchievement}
                  className="max-w-[840px] space-y-4"
                >
                  <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                    <div className="flex flex-col gap-1">
                      <label
                        htmlFor="achievement-title"
                        className="text-[12px] font-medium leading-4 text-[var(--ink-secondary)]"
                      >
                        Title
                      </label>
                      <input
                        id="achievement-title"
                        type="text"
                        value={formState.title}
                        onChange={(e) => updateAchievementField("title", e.target.value)}
                        placeholder="Distributed workflow migration"
                        className="js-input w-full"
                      />
                    </div>

                    <div className="flex flex-col gap-1">
                      <label
                        htmlFor="achievement-company"
                        className="text-[12px] font-medium leading-4 text-[var(--ink-secondary)]"
                      >
                        Project or company
                      </label>
                      <input
                        id="achievement-company"
                        type="text"
                        value={formState.project_or_company}
                        onChange={(e) =>
                          updateAchievementField("project_or_company", e.target.value)
                        }
                        placeholder="Temporal"
                        className="js-input w-full"
                      />
                    </div>

                    <div className="flex flex-col gap-1">
                      <label
                        htmlFor="achievement-timeframe"
                        className="text-[12px] font-medium leading-4 text-[var(--ink-secondary)]"
                      >
                        Timeframe (optional)
                      </label>
                      <input
                        id="achievement-timeframe"
                        type="text"
                        value={formState.timeframe}
                        onChange={(e) => updateAchievementField("timeframe", e.target.value)}
                        placeholder="2024-2025"
                        className="js-input tabular-nums w-full"
                      />
                    </div>

                    <div className="flex flex-col gap-1">
                      <label
                        htmlFor="achievement-category"
                        className="text-[12px] font-medium leading-4 text-[var(--ink-secondary)]"
                      >
                        Category (optional)
                      </label>
                      <input
                        id="achievement-category"
                        type="text"
                        value={formState.category}
                        onChange={(e) => updateAchievementField("category", e.target.value)}
                        placeholder="Architecture"
                        className="js-input w-full"
                      />
                    </div>
                  </div>

                  <div className="flex flex-col gap-1">
                    <label
                      htmlFor="achievement-summary"
                      className="text-[12px] font-medium leading-4 text-[var(--ink-secondary)]"
                    >
                      Summary
                    </label>
                    <textarea
                      id="achievement-summary"
                      rows={2}
                      value={formState.summary}
                      onChange={(e) => updateAchievementField("summary", e.target.value)}
                      placeholder="What you built and why it mattered"
                      className="js-textarea w-full resize-y"
                    />
                  </div>

                  <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
                    <div className="flex flex-col gap-1">
                      <label
                        htmlFor="achievement-technical"
                        className="text-[12px] font-medium leading-4 text-[var(--ink-secondary)]"
                      >
                        Technical details (optional)
                      </label>
                      <textarea
                        id="achievement-technical"
                        rows={3}
                        value={formState.technical_details}
                        onChange={(e) =>
                          updateAchievementField("technical_details", e.target.value)
                        }
                        placeholder="Architecture, systems, scale, tools"
                        className="js-textarea w-full resize-y"
                      />
                    </div>

                    <div className="flex flex-col gap-1">
                      <label
                        htmlFor="achievement-impact"
                        className="text-[12px] font-medium leading-4 text-[var(--ink-secondary)]"
                      >
                        Impact (optional)
                      </label>
                      <textarea
                        id="achievement-impact"
                        rows={3}
                        value={formState.impact}
                        onChange={(e) => updateAchievementField("impact", e.target.value)}
                        placeholder="Measurable outcomes and adoption"
                        className="js-textarea w-full resize-y"
                      />
                    </div>
                  </div>

                  <div className="grid grid-cols-1 gap-4 md:grid-cols-3">
                    <div className="flex flex-col gap-1">
                      <label
                        htmlFor="achievement-tags"
                        className="text-[12px] font-medium leading-4 text-[var(--ink-secondary)]"
                      >
                        Tags (optional)
                      </label>
                      <input
                        id="achievement-tags"
                        type="text"
                        value={formState.tags}
                        onChange={(e) => updateAchievementField("tags", e.target.value)}
                        placeholder="Go, Postgres, Distributed Systems"
                        className="js-input w-full"
                      />
                    </div>

                    <div className="flex flex-col gap-1">
                      <label
                        htmlFor="achievement-caveats"
                        className="text-[12px] font-medium leading-4 text-[var(--ink-secondary)]"
                      >
                        Truth caveats (optional)
                      </label>
                      <input
                        id="achievement-caveats"
                        type="text"
                        value={formState.truth_caveats}
                        onChange={(e) =>
                          updateAchievementField("truth_caveats", e.target.value)
                        }
                        placeholder="Scope limits or caveats"
                        className="js-input w-full"
                      />
                    </div>

                    <div className="flex flex-col gap-1">
                      <label
                        htmlFor="achievement-source"
                        className="text-[12px] font-medium leading-4 text-[var(--ink-secondary)]"
                      >
                        Source ref (optional)
                      </label>
                      <input
                        id="achievement-source"
                        type="text"
                        value={formState.source_ref}
                        onChange={(e) => updateAchievementField("source_ref", e.target.value)}
                        placeholder="commit:d2890f0e"
                        className="js-input w-full font-mono text-[12px]"
                      />
                    </div>
                  </div>

                  {createError ? (
                    <p className="text-[13px] leading-5 text-[var(--status-crimson)]">
                      {createError}
                    </p>
                  ) : null}

                  <div className="flex items-center gap-2 pt-1">
                    <button type="submit" className="js-btn-primary">
                      {creatingAchievement ? "Saving" : "Save achievement"}
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setShowAddForm(false);
                        setCreateError(null);
                      }}
                      className="js-btn-ghost"
                    >
                      Cancel
                    </button>
                  </div>
                </form>
              </section>
            ) : null}

            {rowError ? (
              <div className="border-b border-[var(--border-line)] px-6 py-3 text-[13px] leading-5 text-[var(--status-crimson)]">
                {rowError}
              </div>
            ) : null}

            {contextData.achievements.length === 0 ? (
              <div className="px-6 py-12">
                <p className="text-[14px] font-medium leading-5 text-[var(--ink-primary)]">
                  No achievements recorded
                </p>
              </div>
            ) : filteredAchievements.length === 0 ? (
              <div className="flex flex-col items-start gap-3 px-6 py-12">
                <p className="text-[14px] font-medium leading-5 text-[var(--ink-primary)]">
                  No matching achievements
                </p>
                <button
                  type="button"
                  onClick={() => setSearchQuery("")}
                  className="js-btn-secondary"
                >
                  Clear search
                </button>
              </div>
            ) : (
              <table className="w-full border-collapse text-left">
                <thead className="sticky top-0 z-10 bg-[var(--surface-subtle)]">
                  <tr className="h-9 border-b border-[var(--border-line)] text-[12px] font-medium leading-4 text-[var(--ink-secondary)]">
                    <th className="w-10 pl-6 pr-2 font-medium" aria-label="Expand" />
                    <th className="px-3 font-medium">Achievement</th>
                    <th className="w-[180px] px-3 font-medium">Project</th>
                    <th className="w-[140px] px-3 font-medium">Category</th>
                    <th className="w-[120px] px-3 text-right font-medium">Timeframe</th>
                    <th className="w-[148px] pl-3 pr-6 text-right font-medium">Action</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-line)]">
                  {filteredAchievements.map((item) => {
                    const expanded = expandedAchievementId === item.id;
                    const confirmingDelete = confirmDeleteId === item.id;

                    return (
                      <Fragment key={item.id}>
                        <tr
                          onClick={() =>
                            setExpandedAchievementId(expanded ? null : item.id)
                          }
                          className={`cursor-pointer text-[13px] leading-5 transition-colors ${
                            expanded
                              ? "bg-[var(--surface-selected)]"
                              : "hover:bg-[var(--surface-subtle)]"
                          }`}
                        >
                          <td className="py-3 pl-6 pr-2 align-top text-[var(--ink-secondary)]">
                            {expanded ? (
                              <ChevronDown
                                className="mt-1 h-4 w-4"
                                strokeWidth={1.75}
                                aria-hidden="true"
                              />
                            ) : (
                              <ChevronRight
                                className="mt-1 h-4 w-4"
                                strokeWidth={1.75}
                                aria-hidden="true"
                              />
                            )}
                          </td>
                          <td className="py-3 px-3 align-top">
                            <div className="font-medium text-[var(--ink-primary)]">
                              {item.title}
                            </div>
                            {item.summary ? (
                              <div
                                className={`mt-1 max-w-[600px] text-[13px] leading-5 text-[var(--ink-secondary)] ${
                                  expanded ? "whitespace-pre-wrap" : "line-clamp-2"
                                }`}
                              >
                                {item.summary}
                              </div>
                            ) : null}
                          </td>
                          <td className="py-3 px-3 align-top text-[var(--ink-primary)]">
                            {item.project_or_company}
                          </td>
                          <td className="py-3 px-3 align-top text-[var(--ink-secondary)]">
                            {item.category ? formatCategoryLabel(item.category) : ""}
                          </td>
                          <td className="tabular-nums whitespace-nowrap py-3 px-3 text-right align-top text-[var(--ink-secondary)]">
                            {item.timeframe}
                          </td>
                          <td
                            className="whitespace-nowrap py-3 pl-3 pr-6 text-right align-top"
                            onClick={(e) => e.stopPropagation()}
                          >
                            {confirmingDelete ? (
                              <div className="inline-flex items-center gap-2">
                                <button
                                  type="button"
                                  onClick={() => void handleDeleteAchievement(item.id)}
                                  className="js-btn-danger"
                                >
                                  {deletingId === item.id ? "Removing" : "Remove"}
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
                                onClick={() => setConfirmDeleteId(item.id)}
                                className="js-btn-ghost"
                              >
                                Remove
                              </button>
                            )}
                          </td>
                        </tr>

                        {expanded ? (
                          <tr className="bg-[var(--surface-subtle)]">
                            <td colSpan={6} className="px-6 py-4 pl-16">
                              <div className="max-w-[840px] space-y-4">
                                {item.technical_details || item.impact ? (
                                  <div className="grid grid-cols-1 gap-6 md:grid-cols-2">
                                    {item.technical_details ? (
                                      <div className="space-y-1">
                                        <div className="text-[12px] font-medium leading-4 text-[var(--ink-secondary)]">
                                          Technical details
                                        </div>
                                        <p className="whitespace-pre-wrap text-[13px] leading-5 text-[var(--ink-primary)]">
                                          {item.technical_details}
                                        </p>
                                      </div>
                                    ) : null}

                                    {item.impact ? (
                                      <div className="space-y-1">
                                        <div className="text-[12px] font-medium leading-4 text-[var(--ink-secondary)]">
                                          Impact
                                        </div>
                                        <p className="whitespace-pre-wrap text-[13px] leading-5 text-[var(--ink-primary)]">
                                          {item.impact}
                                        </p>
                                      </div>
                                    ) : null}
                                  </div>
                                ) : null}

                                {item.truth_caveats ? (
                                  <div className="space-y-1">
                                    <div className="text-[12px] font-medium leading-4 text-[var(--ink-secondary)]">
                                      Truth caveats
                                    </div>
                                    <p className="whitespace-pre-wrap text-[13px] leading-5 text-[var(--ink-secondary)]">
                                      {item.truth_caveats}
                                    </p>
                                  </div>
                                ) : null}

                                {item.tags.length > 0 || item.slug || item.source_ref ? (
                                  <div className="flex flex-wrap items-center justify-between gap-4 border-t border-[var(--border-line)] pt-3">
                                    {item.tags.length > 0 ? (
                                      <div className="flex flex-wrap items-center gap-2">
                                        {item.tags.map((tag) => (
                                          <span
                                            key={tag}
                                            className="rounded-[var(--radius-sm)] border border-[var(--border-line)] bg-[var(--surface-canvas)] px-2 py-1 text-[12px] leading-4 text-[var(--ink-secondary)]"
                                          >
                                            {tag}
                                          </span>
                                        ))}
                                      </div>
                                    ) : (
                                      <span />
                                    )}

                                    <div className="flex items-center gap-4 font-mono text-[12px] leading-4 text-[var(--ink-muted)]">
                                      <span>{item.slug}</span>
                                      {item.source_ref ? <span>{item.source_ref}</span> : null}
                                    </div>
                                  </div>
                                ) : null}
                              </div>
                            </td>
                          </tr>
                        ) : null}
                      </Fragment>
                    );
                  })}
                </tbody>
              </table>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
