"use client";

import { Fragment, useCallback, useEffect, useState } from "react";
import { ChevronDown, ChevronRight } from "lucide-react";
import type { LessonRow, LessonStatus, StaticFlowSummary } from "@/lib/types";
import {
  formatDate,
  formatLessonKind,
  formatLessonStatus,
  formatProvider,
} from "./format";

type SubTab = "flows" | "lessons";

export function FlowsLessonsView() {
  const [subTab, setSubTab] = useState<SubTab>("flows");

  const [flows, setFlows] = useState<StaticFlowSummary[]>([]);
  const [loadingFlows, setLoadingFlows] = useState(true);
  const [flowsError, setFlowsError] = useState<string | null>(null);
  const [expandedFlowId, setExpandedFlowId] = useState<string | null>(null);

  const [lessons, setLessons] = useState<LessonRow[]>([]);
  const [loadingLessons, setLoadingLessons] = useState(true);
  const [lessonsError, setLessonsError] = useState<string | null>(null);
  const [lessonActionError, setLessonActionError] = useState<string | null>(null);

  const loadFlows = useCallback(async () => {
    setLoadingFlows(true);
    setFlowsError(null);
    try {
      const res = await fetch("/api/flows");
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.error || "Couldn't load static flows.");
      }
      const data = (await res.json()) as { items: StaticFlowSummary[] };
      setFlows(data.items);
    } catch (err: unknown) {
      setFlowsError(err instanceof Error ? err.message : "Couldn't load static flows.");
    } finally {
      setLoadingFlows(false);
    }
  }, []);

  const loadLessons = useCallback(async () => {
    setLoadingLessons(true);
    setLessonsError(null);
    try {
      const res = await fetch("/api/lessons");
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.error || "Couldn't load lessons.");
      }
      const data = (await res.json()) as { items: LessonRow[] };
      setLessons(data.items);
    } catch (err: unknown) {
      setLessonsError(err instanceof Error ? err.message : "Couldn't load lessons.");
    } finally {
      setLoadingLessons(false);
    }
  }, []);

  useEffect(() => {
    void loadFlows();
    void loadLessons();
  }, [loadFlows, loadLessons]);

  async function handleUpdateLessonStatus(lesson: LessonRow, nextStatus: LessonStatus) {
    setLessonActionError(null);
    const prevStatus = lesson.status;
    setLessons((prev) =>
      prev.map((l) => (l.id === lesson.id ? { ...l, status: nextStatus } : l)),
    );

    try {
      const res = await fetch(`/api/lessons/${lesson.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ status: nextStatus }),
      });
      if (!res.ok) {
        const body = await res.json().catch(() => null);
        throw new Error(body?.error || "Couldn't update lesson.");
      }
    } catch (err: unknown) {
      setLessons((prev) =>
        prev.map((l) => (l.id === lesson.id ? { ...l, status: prevStatus } : l)),
      );
      setLessonActionError(err instanceof Error ? err.message : "Couldn't update lesson.");
    }
  }

  return (
    <div className="flex h-full min-w-0 flex-1 flex-col overflow-hidden">
      <header className="flex h-12 shrink-0 items-center justify-between border-b border-[var(--border-line)] px-6">
        <h1 className="text-[16px] font-semibold leading-6 text-[var(--ink-primary)]">
          Flows &amp; lessons
        </h1>
      </header>

      <div
        className="flex h-10 shrink-0 items-center gap-5 border-b border-[var(--border-line)] px-6"
        role="tablist"
        aria-label="Automation library"
      >
        {(
          [
            { id: "flows", label: "Static flows" },
            { id: "lessons", label: "Lessons" },
          ] as const
        ).map((tab) => {
          const active = subTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              role="tab"
              aria-selected={active}
              onClick={() => setSubTab(tab.id)}
              className={`relative flex h-10 items-center text-[13px] leading-5 transition-colors ${
                active
                  ? "font-medium text-[var(--ink-primary)]"
                  : "text-[var(--ink-secondary)] hover:text-[var(--ink-primary)]"
              }`}
            >
              {tab.label}
              {active ? (
                <span className="absolute inset-x-0 bottom-0 h-[2px] bg-[var(--accent-primary)]" />
              ) : null}
            </button>
          );
        })}
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto">
        {subTab === "flows" ? (
          flowsError ? (
            <div className="flex flex-col items-start gap-3 px-6 py-8">
              <p className="text-[13px] leading-5 text-[var(--status-crimson)]">{flowsError}</p>
              <button type="button" onClick={() => void loadFlows()} className="js-btn-secondary">
                Retry
              </button>
            </div>
          ) : loadingFlows ? (
            <div className="divide-y divide-[var(--border-line)] px-6 py-2">
              {Array.from({ length: 4 }).map((_, idx) => (
                <div key={idx} className="flex h-10 items-center gap-4">
                  <div className="h-3.5 w-24 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
                  <div className="h-3.5 w-32 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
                  <div className="h-3.5 flex-1 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
                </div>
              ))}
            </div>
          ) : flows.length === 0 ? (
            <div className="px-6 py-12">
              <p className="text-[14px] font-medium leading-5 text-[var(--ink-primary)]">
                No static flows saved
              </p>
            </div>
          ) : (
            <table className="w-full border-collapse text-left">
              <thead className="sticky top-0 z-10 bg-[var(--surface-subtle)]">
                <tr className="h-9 border-b border-[var(--border-line)] text-[12px] font-medium leading-4 text-[var(--ink-secondary)]">
                  <th className="w-10 pl-6 pr-2 font-medium" aria-label="Expand" />
                  <th className="w-[140px] px-3 font-medium">Provider</th>
                  <th className="w-[180px] px-3 font-medium">Company</th>
                  <th className="px-3 font-medium">URL pattern</th>
                  <th className="w-[80px] px-3 text-right font-medium">Steps</th>
                  <th className="w-[116px] px-3 text-right font-medium">Custom fields</th>
                  <th className="w-[104px] pl-3 pr-6 text-right font-medium">Verified</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--border-line)]">
                {flows.map((flow) => {
                  const expanded = expandedFlowId === flow.id;
                  return (
                    <Fragment key={flow.id}>
                      <tr
                        onClick={() => setExpandedFlowId(expanded ? null : flow.id)}
                        className={`h-10 cursor-pointer text-[13px] leading-5 transition-colors ${
                          expanded
                            ? "bg-[var(--surface-selected)]"
                            : "hover:bg-[var(--surface-subtle)]"
                        }`}
                      >
                        <td className="pl-6 pr-2 text-[var(--ink-secondary)]">
                          {expanded ? (
                            <ChevronDown className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                          ) : (
                            <ChevronRight className="h-4 w-4" strokeWidth={1.75} aria-hidden="true" />
                          )}
                        </td>
                        <td className="px-3 font-medium text-[var(--ink-primary)]">
                          {formatProvider(flow.provider)}
                        </td>
                        <td className="px-3 text-[var(--ink-primary)]">
                          {flow.company === "_default" ? "Default" : flow.company}
                        </td>
                        <td className="max-w-[300px] truncate px-3 font-mono text-[12px] leading-4 text-[var(--ink-secondary)]">
                          {flow.url_pattern || flow.file_path}
                        </td>
                        <td className="tabular-nums px-3 text-right text-[var(--ink-primary)]">
                          {flow.step_count}
                        </td>
                        <td className="tabular-nums px-3 text-right text-[var(--ink-secondary)]">
                          {flow.custom_questions.length}
                        </td>
                        <td className="tabular-nums pl-3 pr-6 text-right text-[var(--ink-secondary)]">
                          {formatDate(flow.verified_at)}
                        </td>
                      </tr>

                      {expanded ? (
                        <tr className="bg-[var(--surface-subtle)]">
                          <td colSpan={7} className="px-6 py-4">
                            <table className="w-full border-collapse text-left">
                              <thead>
                                <tr className="h-8 border-b border-[var(--border-line)] text-[12px] font-medium leading-4 text-[var(--ink-secondary)]">
                                  <th className="w-10 pr-3 font-medium">#</th>
                                  <th className="w-[144px] px-3 font-medium">Action</th>
                                  <th className="px-3 font-medium">Selector</th>
                                  <th className="w-[240px] px-3 font-medium">Value template</th>
                                  <th className="w-[96px] pl-3 text-right font-medium">Timeout</th>
                                </tr>
                              </thead>
                              <tbody className="divide-y divide-[var(--border-line)]">
                                {flow.steps.map((step, index) => (
                                  <tr key={step.id} className="h-9 text-[12px] leading-4">
                                    <td className="tabular-nums pr-3 text-[var(--ink-muted)]">
                                      {index + 1}
                                    </td>
                                    <td className="px-3 font-mono font-medium text-[var(--ink-primary)]">
                                      {step.action}
                                    </td>
                                    <td className="max-w-[360px] truncate px-3 font-mono text-[var(--ink-primary)]">
                                      {step.selector ?? ""}
                                    </td>
                                    <td className="max-w-[240px] truncate px-3 font-mono text-[var(--ink-secondary)]">
                                      {step.value === null || step.value === undefined
                                        ? ""
                                        : String(step.value)}
                                    </td>
                                    <td className="tabular-nums pl-3 text-right text-[var(--ink-secondary)]">
                                      {step.timeout_ms} ms
                                    </td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </td>
                        </tr>
                      ) : null}
                    </Fragment>
                  );
                })}
              </tbody>
            </table>
          )
        ) : (
          <>
            {lessonActionError ? (
              <div className="border-b border-[var(--border-line)] px-6 py-3 text-[13px] leading-5 text-[var(--status-crimson)]">
                {lessonActionError}
              </div>
            ) : null}

            {lessonsError ? (
              <div className="flex flex-col items-start gap-3 px-6 py-8">
                <p className="text-[13px] leading-5 text-[var(--status-crimson)]">
                  {lessonsError}
                </p>
                <button
                  type="button"
                  onClick={() => void loadLessons()}
                  className="js-btn-secondary"
                >
                  Retry
                </button>
              </div>
            ) : loadingLessons ? (
              <div className="divide-y divide-[var(--border-line)] px-6 py-2">
                {Array.from({ length: 4 }).map((_, idx) => (
                  <div key={idx} className="flex h-12 items-center gap-4">
                    <div className="h-3.5 w-48 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
                    <div className="h-3.5 flex-1 rounded-[var(--radius-sm)] bg-[var(--surface-rail)]" />
                  </div>
                ))}
              </div>
            ) : lessons.length === 0 ? (
              <div className="px-6 py-12">
                <p className="text-[14px] font-medium leading-5 text-[var(--ink-primary)]">
                  No lessons recorded
                </p>
              </div>
            ) : (
              <table className="w-full border-collapse text-left">
                <thead className="sticky top-0 z-10 bg-[var(--surface-subtle)]">
                  <tr className="h-9 border-b border-[var(--border-line)] text-[12px] font-medium leading-4 text-[var(--ink-secondary)]">
                    <th className="w-[240px] pl-6 pr-3 font-medium">Cue</th>
                    <th className="px-3 font-medium">Action</th>
                    <th className="w-[120px] px-3 font-medium">Scope</th>
                    <th className="w-[96px] px-3 font-medium">Kind</th>
                    <th className="w-[76px] px-3 text-right font-medium">Support</th>
                    <th className="w-[96px] px-3 font-medium">Status</th>
                    <th className="w-[144px] pl-3 pr-6 text-right font-medium">Decision</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-[var(--border-line)]">
                  {lessons.map((lesson) => (
                    <tr
                      key={lesson.id}
                      className="text-[13px] leading-5 transition-colors hover:bg-[var(--surface-subtle)]"
                    >
                      <td className="py-3 pl-6 pr-3 align-top font-medium text-[var(--ink-primary)]">
                        {lesson.cue}
                      </td>
                      <td className="py-3 px-3 align-top text-[var(--ink-primary)]">
                        {lesson.action}
                      </td>
                      <td className="py-3 px-3 align-top text-[var(--ink-secondary)]">
                        {lesson.scope_company || "Global"}
                      </td>
                      <td
                        className={`py-3 px-3 align-top font-medium ${
                          lesson.kind === "caution"
                            ? "text-[var(--status-amber)]"
                            : lesson.kind === "negative"
                              ? "text-[var(--status-crimson)]"
                              : "text-[var(--status-emerald)]"
                        }`}
                      >
                        {formatLessonKind(lesson.kind)}
                      </td>
                      <td className="tabular-nums py-3 px-3 text-right align-top text-[var(--ink-primary)]">
                        {lesson.support_count}
                      </td>
                      <td className="py-3 px-3 align-top text-[var(--ink-secondary)]">
                        {formatLessonStatus(lesson.status)}
                      </td>
                      <td className="py-3 pl-3 pr-6 text-right align-top">
                        <div className="inline-flex items-center gap-1">
                          {lesson.status !== "adopted" ? (
                            <button
                              type="button"
                              onClick={() => void handleUpdateLessonStatus(lesson, "adopted")}
                              className="js-btn-ghost"
                            >
                              Adopt
                            </button>
                          ) : null}
                          {lesson.status !== "retired" ? (
                            <button
                              type="button"
                              onClick={() => void handleUpdateLessonStatus(lesson, "retired")}
                              className="js-btn-ghost"
                            >
                              Retire
                            </button>
                          ) : null}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </>
        )}
      </div>
    </div>
  );
}
