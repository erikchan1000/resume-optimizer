"use client";

import {
  Briefcase,
  ExternalLink,
  GitMerge,
  Globe,
  HelpCircle,
  Monitor,
  SlidersHorizontal,
  User,
  Workflow,
} from "lucide-react";
import type { OverviewStats } from "@/lib/types";

export type NavSection =
  | "applications"
  | "dedupe"
  | "boards"
  | "filters"
  | "profile"
  | "questions"
  | "flows";

export type NavView = NavSection;

type SidebarOverview = OverviewStats & {
  profile_answered_count?: number;
  profile_total_prompts?: number;
};

interface SidebarProps {
  active: NavSection;
  onSelect: (section: NavSection) => void;
  overview: SidebarOverview | null;
}

const NAV_ITEMS: ReadonlyArray<{
  id: NavSection;
  label: string;
  icon: typeof Briefcase;
}> = [
  { id: "applications", label: "Applications", icon: Briefcase },
  { id: "dedupe", label: "Dedupe", icon: GitMerge },
  { id: "boards", label: "Job boards", icon: Globe },
  { id: "filters", label: "Filters", icon: SlidersHorizontal },
  { id: "profile", label: "Profile", icon: User },
  { id: "questions", label: "Questions", icon: HelpCircle },
  { id: "flows", label: "Flows & lessons", icon: Workflow },
];

export function Sidebar({ active, onSelect, overview }: SidebarProps) {
  const openQuestions = overview ? overview.open_questions_count : 0;
  const profileAnswered =
    overview && typeof overview.profile_answered_count === "number"
      ? overview.profile_answered_count
      : 0;
  const profileTotal =
    overview && typeof overview.profile_total_prompts === "number"
      ? overview.profile_total_prompts
      : 0;

  return (
    <aside className="flex h-full w-[220px] shrink-0 flex-col border-r border-[var(--border-line)] bg-[var(--surface-rail)]">
      <div className="flex h-12 items-center gap-2 border-b border-[var(--border-line)] px-4">
        <svg
          width="16"
          height="16"
          viewBox="0 0 16 16"
          fill="none"
          aria-hidden="true"
          className="shrink-0 text-[var(--ink-primary)]"
        >
          <rect x="2" y="2" width="5" height="5" rx="1" fill="currentColor" />
          <rect x="9" y="2" width="5" height="5" rx="1" stroke="currentColor" strokeWidth="1.5" />
          <rect x="2" y="9" width="5" height="5" rx="1" stroke="currentColor" strokeWidth="1.5" />
          <rect x="9" y="9" width="5" height="5" rx="1" fill="currentColor" />
        </svg>
        <span className="text-[14px] font-semibold leading-5 text-[var(--ink-primary)]">
          JobSwarm
        </span>
      </div>

      <nav className="flex flex-1 flex-col gap-1 p-2" aria-label="Primary">
        {NAV_ITEMS.map((item) => {
          const Icon = item.icon;
          const isActive = active === item.id;
          const showQuestionCount = item.id === "questions" && openQuestions > 0;
          const showProfileProgress =
            item.id === "profile" &&
            profileTotal > 0 &&
            profileAnswered < profileTotal;

          return (
            <button
              key={item.id}
              type="button"
              onClick={() => onSelect(item.id)}
              aria-current={isActive ? "page" : undefined}
              className={`flex h-8 w-full items-center justify-between rounded-[var(--radius-sm)] border px-2 text-left text-[13px] leading-5 transition-colors ${
                isActive
                  ? "border-[var(--border-line)] bg-[var(--surface-canvas)] font-medium text-[var(--ink-primary)]"
                  : "border-transparent font-normal text-[var(--ink-secondary)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink-primary)]"
              }`}
            >
              <span className="flex items-center gap-2">
                <Icon
                  className={`h-4 w-4 shrink-0 ${
                    isActive ? "text-[var(--accent-primary)]" : "text-[var(--ink-muted)]"
                  }`}
                  strokeWidth={1.75}
                  aria-hidden="true"
                />
                <span>{item.label}</span>
              </span>

              {showQuestionCount ? (
                <span className="tabular-nums text-[12px] font-semibold leading-4 text-[var(--status-amber)]">
                  {openQuestions}
                </span>
              ) : showProfileProgress ? (
                <span className="tabular-nums text-[12px] font-medium leading-4 text-[var(--ink-secondary)]">
                  {profileAnswered}/{profileTotal}
                </span>
              ) : null}
            </button>
          );
        })}
      </nav>

      <div className="border-t border-[var(--border-line)] px-3 py-2.5 text-[12px] leading-4">
        <a
          href="http://localhost:6080/vnc.html?autoconnect=true&resize=scale"
          target="_blank"
          rel="noreferrer"
          className="flex h-7 items-center justify-between rounded-[var(--radius-sm)] px-1 text-[var(--ink-secondary)] transition-colors hover:bg-[var(--surface-subtle)] hover:text-[var(--ink-primary)]"
          title="Open the isolated Docker headful browser (noVNC)"
        >
          <span className="flex items-center gap-2">
            <Monitor className="h-3.5 w-3.5 shrink-0 text-[var(--ink-muted)]" strokeWidth={1.75} aria-hidden="true" />
            <span>Live browser</span>
          </span>
          <ExternalLink className="h-3 w-3 shrink-0 text-[var(--ink-muted)]" strokeWidth={1.75} aria-hidden="true" />
        </a>

        {overview ? (
          <div className="mt-2 flex items-center justify-between px-1 text-[var(--ink-secondary)]">
            <span>Daily submits</span>
            <span className="tabular-nums font-medium text-[var(--ink-primary)]">
              {overview.daily_submits_used} / {overview.daily_submits_cap}
            </span>
          </div>
        ) : null}
      </div>
    </aside>
  );
}
