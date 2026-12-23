"use client";

import { useCallback, useEffect, useState } from "react";
import type { OverviewStats } from "@/lib/types";
import { ApplicationsView } from "@/components/ApplicationsView";
import { BoardsView } from "@/components/BoardsView";
import { DedupeView } from "@/components/DedupeView";
import { FiltersView } from "@/components/FiltersView";
import { FlowsLessonsView } from "@/components/FlowsLessonsView";
import { ProfileView } from "@/components/ProfileView";
import { QuestionsView } from "@/components/QuestionsView";
import { Sidebar, type NavSection } from "@/components/Sidebar";

export default function DashboardPage() {
  const [section, setSection] = useState<NavSection>("applications");
  const [selectedJobId, setSelectedJobId] = useState<number | null>(null);
  const [overview, setOverview] = useState<OverviewStats | null>(null);

  const refreshOverview = useCallback(async () => {
    try {
      const res = await fetch("/api/overview");
      if (!res.ok) return;
      const data = (await res.json()) as OverviewStats;
      setOverview(data);
    } catch {
      // Overview sidebar stats remain last known until next refresh.
    }
  }, []);

  useEffect(() => {
    void refreshOverview();
  }, [refreshOverview]);

  const handleOpenApplication = useCallback((jobId: number) => {
    setSelectedJobId(jobId);
    setSection("applications");
  }, []);

  return (
    <div className="flex h-screen w-screen overflow-hidden bg-[var(--surface-canvas)] text-[var(--ink-primary)]">
      <Sidebar active={section} onSelect={setSection} overview={overview} />

      <main className="flex min-w-0 flex-1 overflow-hidden">
        {section === "applications" ? (
          <ApplicationsView
            overview={overview}
            selectedJobId={selectedJobId}
            onSelectJobId={setSelectedJobId}
            onMutated={() => void refreshOverview()}
            onNavigateBoards={() => setSection("boards")}
          />
        ) : null}

        {section === "dedupe" ? (
          <DedupeView
            onOpenApplication={handleOpenApplication}
            onMutated={() => void refreshOverview()}
          />
        ) : null}

        {section === "boards" ? (
          <BoardsView onMutated={() => void refreshOverview()} />
        ) : null}

        {section === "filters" ? (
          <FiltersView onMutated={() => void refreshOverview()} />
        ) : null}

        {section === "profile" ? (
          <ProfileView onUpdated={refreshOverview} />
        ) : null}

        {section === "questions" ? (
          <QuestionsView
            onOpenApplication={handleOpenApplication}
            onMutated={() => void refreshOverview()}
          />
        ) : null}

        {section === "flows" ? <FlowsLessonsView /> : null}
      </main>
    </div>
  );
}
