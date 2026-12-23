"use client";

import {
  AlertTriangle,
  Ban,
  Check,
  CheckCircle2,
  Circle,
  CircleDashed,
  CircleDot,
  FileText,
  MinusCircle,
  XCircle,
} from "lucide-react";
import type { ApplicationStatus } from "@/lib/types";
import { formatStatusLabel } from "./format";

interface StatusGlyphProps {
  status: ApplicationStatus;
}

export function StatusGlyph({ status }: StatusGlyphProps) {
  const label = formatStatusLabel(status);

  switch (status) {
    case "blocked":
      return (
        <span className="inline-flex items-center gap-2 text-[13px] leading-5 font-medium text-[var(--status-amber)]">
          <AlertTriangle className="h-3.5 w-3.5 shrink-0" strokeWidth={1.75} aria-hidden="true" />
          <span>{label}</span>
        </span>
      );
    case "rejected":
      return (
        <span className="inline-flex items-center gap-2 text-[13px] leading-5 font-medium text-[var(--status-crimson)]">
          <XCircle className="h-3.5 w-3.5 shrink-0" strokeWidth={1.75} aria-hidden="true" />
          <span>{label}</span>
        </span>
      );
    case "applied":
    case "interview":
    case "offer":
      return (
        <span className="inline-flex items-center gap-2 text-[13px] leading-5 font-medium text-[var(--status-emerald)]">
          <CheckCircle2 className="h-3.5 w-3.5 shrink-0" strokeWidth={1.75} aria-hidden="true" />
          <span>{label}</span>
        </span>
      );
    case "staged":
      return (
        <span className="inline-flex items-center gap-2 text-[13px] leading-5 font-medium text-[var(--ink-primary)]">
          <CircleDot className="h-3.5 w-3.5 shrink-0" strokeWidth={1.75} aria-hidden="true" />
          <span>{label}</span>
        </span>
      );
    case "verified":
      return (
        <span className="inline-flex items-center gap-2 text-[13px] leading-5 font-medium text-[var(--ink-primary)]">
          <Check className="h-3.5 w-3.5 shrink-0" strokeWidth={2} aria-hidden="true" />
          <span>{label}</span>
        </span>
      );
    case "tailored":
      return (
        <span className="inline-flex items-center gap-2 text-[13px] leading-5 text-[var(--ink-secondary)]">
          <FileText className="h-3.5 w-3.5 shrink-0" strokeWidth={1.75} aria-hidden="true" />
          <span>{label}</span>
        </span>
      );
    case "triaged":
      return (
        <span className="inline-flex items-center gap-2 text-[13px] leading-5 text-[var(--ink-secondary)]">
          <CircleDashed className="h-3.5 w-3.5 shrink-0" strokeWidth={1.75} aria-hidden="true" />
          <span>{label}</span>
        </span>
      );
    case "discovered":
      return (
        <span className="inline-flex items-center gap-2 text-[13px] leading-5 text-[var(--ink-muted)]">
          <Circle className="h-3.5 w-3.5 shrink-0" strokeWidth={1.75} aria-hidden="true" />
          <span>{label}</span>
        </span>
      );
    case "scoped_out":
      return (
        <span className="inline-flex items-center gap-2 text-[13px] leading-5 text-[var(--ink-muted)]">
          <Ban className="h-3.5 w-3.5 shrink-0" strokeWidth={1.75} aria-hidden="true" />
          <span>{label}</span>
        </span>
      );
    case "skipped":
      return (
        <span className="inline-flex items-center gap-2 text-[13px] leading-5 text-[var(--ink-muted)]">
          <MinusCircle className="h-3.5 w-3.5 shrink-0" strokeWidth={1.75} aria-hidden="true" />
          <span>{label}</span>
        </span>
      );
  }
}
