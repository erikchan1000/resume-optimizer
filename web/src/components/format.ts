import type {
  ApplicationStatus,
  DedupeMatchBy,
  LessonKind,
  LessonStatus,
  SideQuestionCategory,
} from "@/lib/types";

export function formatJobId(id: number): string {
  return `#${String(id).padStart(4, "0")}`;
}

export function formatDate(iso: string | null | undefined): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const now = new Date();
  const sameYear = date.getFullYear() === now.getFullYear();
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    ...(sameYear ? {} : { year: "numeric" }),
  }).format(date);
}

export function formatDateTime(iso: string | null | undefined): string {
  if (!iso) return "";
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat("en-US", {
    month: "short",
    day: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hour12: false,
  }).format(date);
}

export function formatStatusLabel(status: ApplicationStatus): string {
  switch (status) {
    case "discovered":
      return "Discovered";
    case "scoped_out":
      return "Scoped out";
    case "triaged":
      return "Triaged";
    case "skipped":
      return "Skipped";
    case "tailored":
      return "Tailored";
    case "verified":
      return "Verified";
    case "staged":
      return "Staged";
    case "blocked":
      return "Blocked";
    case "applied":
      return "Applied";
    case "interview":
      return "Interview";
    case "rejected":
      return "Rejected";
    case "offer":
      return "Offer";
  }
}

export function formatProvider(provider: string | null | undefined): string {
  if (!provider) return "";
  switch (provider.toLowerCase()) {
    case "greenhouse":
      return "Greenhouse";
    case "ashby":
      return "Ashby";
    case "lever":
      return "Lever";
    case "workable":
      return "Workable";
    case "rippling":
      return "Rippling";
    case "smartrecruiters":
      return "SmartRecruiters";
    case "custom":
      return "Custom";
    case "manual":
      return "Manual";
    default:
      return provider.charAt(0).toUpperCase() + provider.slice(1);
  }
}

export function formatMatchBy(matchBy: DedupeMatchBy | null): string {
  if (!matchBy) return "";
  switch (matchBy) {
    case "provider_external_id":
      return "ATS ID";
    case "canonical_url":
      return "Canonical URL";
    case "canonical_apply_url":
      return "Apply URL";
    case "company_title":
      return "Company and role";
  }
}

export function formatQuestionCategory(category: SideQuestionCategory): string {
  switch (category) {
    case "missing_profile":
      return "Missing profile";
    case "custom_question":
      return "Custom question";
    case "blocker":
      return "Blocker";
    case "approval":
      return "Approval";
  }
}

export function formatLessonKind(kind: LessonKind): string {
  switch (kind) {
    case "positive":
      return "Positive";
    case "negative":
      return "Negative";
    case "caution":
      return "Caution";
  }
}

export function formatLessonStatus(status: LessonStatus): string {
  switch (status) {
    case "candidate":
      return "Candidate";
    case "adopted":
      return "Adopted";
    case "retired":
      return "Retired";
  }
}

export function formatEventType(eventType: string): string {
  const spaced = eventType.replaceAll("_", " ").trim();
  if (!spaced) return "Event";
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

export function formatScore(score: number | null | undefined): string {
  if (score === null || score === undefined || Number.isNaN(score)) return "";
  return Number.isInteger(score) ? `${score}.0` : score.toFixed(1);
}
