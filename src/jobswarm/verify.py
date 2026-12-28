"""Deterministic truth-receipt and 1-page PDF layout verification gates.

Hard invariants enforced before any tailored resume can reach `verified`:
  1. Contact info matches canonical profile/experience_bank.yaml verbatim.
  2. Experience companies, locations, dates, and roles match canonical bank verbatim.
  3. Education schools, degrees, dates, and GPA match canonical bank verbatim.
  4. Every tailored bullet cites >= 1 valid `source_id` belonging to that item.
  5. Every numeric claim/metric in a tailored bullet appears in the cited source bullet(s).
  6. Rendered PDF is EXACTLY 1 page, ATS-text-extractable, and exported as PNG for visual QA.
"""

from __future__ import annotations

import re
from pathlib import Path

import fitz

from jobswarm.db import file_sha256
from jobswarm.models import (
    ExperienceBank,
    LayoutReport,
    TailoredResume,
    VerificationIssue,
    VerificationReport,
)

# Extracts numeric tokens with optional unit/multiplier suffix (e.g. 40%, 3x, 3M, 100ms, 600,000+)
_NUMBER_RE = re.compile(r"\b\d[\d,]*(?:\.\d+)?(?:%|\+|[a-zA-Z]{1,4}\b\+?)?")
_WORD_RE = re.compile(r"[a-zA-Z0-9]+(?:[-'][a-zA-Z0-9]+)*")


def _normalize_number(token: str) -> str:
    return token.replace(",", "").rstrip("+").lower()


def _extract_numbers(text: str) -> set[str]:
    return {_normalize_number(m.group(0)) for m in _NUMBER_RE.finditer(text)}


def verify_tailored_resume(tailored: TailoredResume, bank: ExperienceBank) -> VerificationReport:
    errors: list[VerificationIssue] = []
    warnings: list[VerificationIssue] = []

    # 1. Canonical contact check
    if tailored.contact != bank.contact:
        errors.append(
            VerificationIssue(
                severity="error",
                field="contact",
                message="Contact fields must match profile/experience_bank.yaml verbatim.",
            )
        )

    # 2. Experience entries, tech_stack & bullet receipts
    exp_by_id = {e.id: e for e in bank.experience}
    seen_exp_ids: set[str] = set()
    for idx, exp in enumerate(tailored.experience):
        prefix = f"experience[{idx}]"
        if exp.experience_id in seen_exp_ids:
            errors.append(
                VerificationIssue(
                    severity="error",
                    field=f"{prefix}.experience_id",
                    message=f"Duplicate experience_id {exp.experience_id!r} in tailored resume.",
                )
            )
            continue
        seen_exp_ids.add(exp.experience_id)

        canon = exp_by_id.get(exp.experience_id)
        if canon is None:
            errors.append(
                VerificationIssue(
                    severity="error",
                    field=f"{prefix}.experience_id",
                    message=f"Unknown experience_id {exp.experience_id!r}; not in experience_bank.yaml.",
                )
            )
            continue

        for attr in ("company", "location", "dates", "role"):
            if getattr(exp, attr) != getattr(canon, attr):
                errors.append(
                    VerificationIssue(
                        severity="error",
                        field=f"{prefix}.{attr}",
                        message=(
                            f"Immutable field {attr!r} altered: got {getattr(exp, attr)!r}, "
                            f"expected {getattr(canon, attr)!r}."
                        ),
                    )
                )

        canon_stack = {t.lower() for t in canon.tech_stack}
        unverified_stack = [t for t in exp.tech_stack if t.lower() not in canon_stack]
        if unverified_stack:
            errors.append(
                VerificationIssue(
                    severity="error",
                    field=f"{prefix}.tech_stack",
                    message=(
                        f"Unverified tech_stack item(s) {unverified_stack} not in canonical "
                        f"experience {exp.experience_id!r} tech_stack {canon.tech_stack}."
                    ),
                )
            )

        allowed_bullets = {b.id: b for b in canon.bullets}
        for b_idx, bullet in enumerate(exp.bullets):
            _verify_bullet(
                bullet_text=bullet.text,
                source_ids=bullet.source_ids,
                allowed_bullets=allowed_bullets,
                field_prefix=f"{prefix}.bullets[{b_idx}]",
                errors=errors,
                warnings=warnings,
            )

    # 3. Project entries, tech_stack & bullet receipts
    proj_by_id = {p.id: p for p in bank.projects}
    seen_proj_ids: set[str] = set()
    for idx, proj in enumerate(tailored.projects):
        prefix = f"projects[{idx}]"
        if proj.project_id in seen_proj_ids:
            errors.append(
                VerificationIssue(
                    severity="error",
                    field=f"{prefix}.project_id",
                    message=f"Duplicate project_id {proj.project_id!r} in tailored resume.",
                )
            )
            continue
        seen_proj_ids.add(proj.project_id)

        canon = proj_by_id.get(proj.project_id)
        if canon is None:
            errors.append(
                VerificationIssue(
                    severity="error",
                    field=f"{prefix}.project_id",
                    message=f"Unknown project_id {proj.project_id!r}; not in experience_bank.yaml.",
                )
            )
            continue

        if proj.title != canon.title:
            errors.append(
                VerificationIssue(
                    severity="error",
                    field=f"{prefix}.title",
                    message=f"Project title altered: got {proj.title!r}, expected {canon.title!r}.",
                )
            )

        canon_stack = {t.lower() for t in canon.tech_stack}
        unverified_stack = [t for t in proj.tech_stack if t.lower() not in canon_stack]
        if unverified_stack:
            errors.append(
                VerificationIssue(
                    severity="error",
                    field=f"{prefix}.tech_stack",
                    message=(
                        f"Unverified tech_stack item(s) {unverified_stack} not in canonical "
                        f"project {proj.project_id!r} tech_stack {canon.tech_stack}."
                    ),
                )
            )

        allowed_bullets = {b.id: b for b in canon.bullets}
        for b_idx, bullet in enumerate(proj.bullets):
            _verify_bullet(
                bullet_text=bullet.text,
                source_ids=bullet.source_ids,
                allowed_bullets=allowed_bullets,
                field_prefix=f"{prefix}.bullets[{b_idx}]",
                errors=errors,
                warnings=warnings,
            )

    # 4. Education entries
    edu_by_id = {e.id: e for e in bank.education}
    for idx, edu in enumerate(tailored.education):
        prefix = f"education[{idx}]"
        canon = edu_by_id.get(edu.education_id)
        if canon is None:
            errors.append(
                VerificationIssue(
                    severity="error",
                    field=f"{prefix}.education_id",
                    message=f"Unknown education_id {edu.education_id!r}; not in experience_bank.yaml.",
                )
            )
            continue
        for attr in ("school", "degree", "dates", "gpa"):
            if getattr(edu, attr) != getattr(canon, attr):
                errors.append(
                    VerificationIssue(
                        severity="error",
                        field=f"{prefix}.{attr}",
                        message=(
                            f"Education field {attr!r} altered: got {getattr(edu, attr)!r}, "
                            f"expected {getattr(canon, attr)!r}."
                        ),
                    )
                )

    # 5. Skills grounding check: category keys must match bank verbatim and every skill must exist
    canonical_skill_categories = list(bank.skills.keys())
    canonical_skill_vocab: set[str] = set()
    for skill_list in bank.skills.values():
        canonical_skill_vocab.update(s.lower() for s in skill_list)
    for exp in bank.experience:
        canonical_skill_vocab.update(t.lower() for t in exp.tech_stack)
    for proj in bank.projects:
        canonical_skill_vocab.update(t.lower() for t in proj.tech_stack)

    for category, items in tailored.skills.items():
        if '"' in category or "'" in category:
            errors.append(
                VerificationIssue(
                    severity="error",
                    field=f"skills.{category}",
                    message=(
                        f"Skill category key {category!r} contains literal quote characters; "
                        f"raw YAML quotes leaked into JSON keys. Use exact canonical keys: "
                        f"{canonical_skill_categories}."
                    ),
                )
            )
        elif category not in bank.skills:
            errors.append(
                VerificationIssue(
                    severity="error",
                    field=f"skills.{category}",
                    message=(
                        f"Unknown skill category key {category!r}; must match a canonical key "
                        f"in profile/experience_bank.yaml verbatim: {canonical_skill_categories}."
                    ),
                )
            )
        for skill in items:
            if skill.lower() not in canonical_skill_vocab:
                errors.append(
                    VerificationIssue(
                        severity="error",
                        field=f"skills.{category}",
                        message=(
                            f"Skill {skill!r} is not present in profile/experience_bank.yaml "
                            f"(add it to the bank first if genuinely verified)."
                        ),
                    )
                )

    return VerificationReport(ok=len(errors) == 0, errors=errors, warnings=warnings)


def _verify_bullet(
    *,
    bullet_text: str,
    source_ids: list[str],
    allowed_bullets: dict[str, object],
    field_prefix: str,
    errors: list[VerificationIssue],
    warnings: list[VerificationIssue],
) -> None:
    cited_numbers: set[str] = set()
    valid_sources = 0

    for sid in source_ids:
        src = allowed_bullets.get(sid)
        if src is None:
            errors.append(
                VerificationIssue(
                    severity="error",
                    field=f"{field_prefix}.source_ids",
                    message=f"Invalid source_id {sid!r} for this section.",
                )
            )
            continue
        valid_sources += 1
        src_text = getattr(src, "text")
        src_metrics = getattr(src, "metrics")
        cited_numbers.update(_extract_numbers(src_text))
        for m in src_metrics:
            cited_numbers.update(_extract_numbers(m))

    if valid_sources > 0:
        claim_numbers = _extract_numbers(bullet_text)
        ungrounded = sorted(claim_numbers - cited_numbers)
        if ungrounded:
            errors.append(
                VerificationIssue(
                    severity="error",
                    field=f"{field_prefix}.text",
                    message=(
                        f"Ungrounded numeric claim(s) {ungrounded} not present in cited "
                        f"source_ids {source_ids}."
                    ),
                )
            )

    if len(bullet_text) > 220:
        warnings.append(
            VerificationIssue(
                severity="warning",
                field=f"{field_prefix}.text",
                message=f"Bullet is {len(bullet_text)} chars (>220); may wrap to 3+ lines and risk 1-page overflow.",
            )
        )


def build_semantic_diff(tailored: TailoredResume, bank: ExperienceBank) -> list[dict[str, object]]:
    """Build side-by-side canonical-vs-tailored bullet pairs with added/dropped words."""
    exp_by_id = {e.id: e for e in bank.experience}
    proj_by_id = {p.id: p for p in bank.projects}
    diffs: list[dict[str, object]] = []

    def _collect(section: str, entry_id: str, bullets: list[object], canon_bullets: dict[str, object]) -> None:
        for bullet in bullets:
            source_ids = getattr(bullet, "source_ids")
            tailored_text = getattr(bullet, "text")
            cited_texts = [
                getattr(canon_bullets[sid], "text")
                for sid in source_ids
                if sid in canon_bullets
            ]
            canon_words = {w.lower() for text in cited_texts for w in _WORD_RE.findall(text)}
            tailored_words = {w.lower() for w in _WORD_RE.findall(tailored_text)}
            diffs.append(
                {
                    "section": section,
                    "entry_id": entry_id,
                    "source_ids": list(source_ids),
                    "canonical_texts": cited_texts,
                    "tailored_text": tailored_text,
                    "added_words": sorted(tailored_words - canon_words),
                    "dropped_words": sorted(canon_words - tailored_words),
                }
            )

    for exp in tailored.experience:
        canon_exp = exp_by_id.get(exp.experience_id)
        canon_bullets = {b.id: b for b in canon_exp.bullets} if canon_exp is not None else {}
        _collect("experience", exp.experience_id, exp.bullets, canon_bullets)

    for proj in tailored.projects:
        canon_proj = proj_by_id.get(proj.project_id)
        canon_bullets = {b.id: b for b in canon_proj.bullets} if canon_proj is not None else {}
        _collect("project", proj.project_id, proj.bullets, canon_bullets)

    return diffs


def verify_pdf_layout(
    pdf_path: Path,
    png_out: Path,
    *,
    allow_orphans: bool = False,
) -> LayoutReport:
    """Assert exact 1-page PDF, verify ATS-selectable text, compute fill/orphan metrics, and export PNG."""
    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF does not exist: {pdf_path}")

    errors: list[str] = []
    warnings: list[str] = []
    orphan_lines: list[str] = []
    vertical_fill_pct = 0.0

    with fitz.open(pdf_path) as doc:
        page_count = len(doc)
        extracted_text = "\n".join(page.get_text("text") for page in doc).strip()
        if page_count != 1:
            errors.append(f"Resume must be exactly 1 page, got {page_count} page(s).")
        if len(extracted_text) < 200:
            errors.append(
                f"Extracted ATS text is suspiciously short ({len(extracted_text)} chars)."
            )

        page = doc[0]
        page_height = page.rect.height
        page_width = page.rect.width
        text_dict = page.get_text("dict")

        block_lines_list: list[list[tuple[tuple[float, float, float, float], str, bool]]] = []
        min_x0: float | None = None
        max_x1: float | None = None
        max_y1 = 0.0

        for block in text_dict.get("blocks", []):
            if block.get("type") != 0:
                continue
            non_empty_lines: list[tuple[tuple[float, float, float, float], str, bool]] = []
            for line in block.get("lines", []):
                spans = [s for s in line.get("spans", []) if s.get("text", "").strip()]
                line_text = "".join(span.get("text", "") for span in line.get("spans", [])).strip()
                if not line_text:
                    continue
                is_italic = bool(spans) and all(bool(int(s.get("flags", 0)) & 2) for s in spans)
                bbox = tuple(float(v) for v in line["bbox"])
                x0, _, x1, y1 = bbox
                min_x0 = x0 if min_x0 is None else min(min_x0, x0)
                max_x1 = x1 if max_x1 is None else max(max_x1, x1)
                if y1 > max_y1:
                    max_y1 = y1
                non_empty_lines.append((bbox, line_text, is_italic))
            if non_empty_lines:
                block_lines_list.append(non_empty_lines)

        if page_height > 0:
            vertical_fill_pct = round((max_y1 / page_height) * 100.0, 2)
        if vertical_fill_pct < 82.0:
            warnings.append(
                f"Vertical fill is {vertical_fill_pct:.1f}% (< 82.0%); page looks under-filled."
            )
        elif vertical_fill_pct > 96.5:
            warnings.append(
                f"Vertical fill is {vertical_fill_pct:.1f}% (> 96.5%); dangerously close to 2-page overflow."
            )

        content_width = (max_x1 - min_x0) if (min_x0 is not None and max_x1 is not None and max_x1 > min_x0) else page_width * 0.85
        for lines in block_lines_list:
            for idx in range(1, len(lines)):
                prev_bbox, _, prev_is_italic = lines[idx - 1]
                curr_bbox, curr_text, curr_is_italic = lines[idx]
                # Only treat lines strictly below the previous line as wrapped continuations
                if curr_bbox[1] <= prev_bbox[1] + 2.0:
                    continue
                # A standalone italic subtitle (e.g. "Co-Founder & CTO") below a non-italic
                # company/date header is a separate element, not a wrapped orphan line.
                if curr_is_italic and not prev_is_italic:
                    continue
                # A real wrapped continuation shares the previous line's left column (or bullet
                # indent) AND follows a line that actually spanned most of the column width.
                # Short headers / right-aligned dates above a standalone role title never qualify.
                prev_width = prev_bbox[2] - prev_bbox[0]
                if abs(curr_bbox[0] - prev_bbox[0]) > 24.0 or prev_width < 0.55 * content_width:
                    continue
                line_width = curr_bbox[2] - curr_bbox[0]
                if len(curr_text.split()) <= 3 and line_width < 0.28 * content_width:
                    orphan_lines.append(curr_text)

        if orphan_lines:
            orphan_msg = (
                f"Detected {len(orphan_lines)} short orphan wrap line(s): {orphan_lines}"
            )
            if allow_orphans:
                warnings.append(orphan_msg)
            else:
                errors.append(orphan_msg)

        png_out.parent.mkdir(parents=True, exist_ok=True)
        pix = page.get_pixmap(dpi=180)
        pix.save(str(png_out))

    return LayoutReport(
        ok=len(errors) == 0,
        page_count=page_count,
        extracted_char_count=len(extracted_text),
        vertical_fill_pct=vertical_fill_pct,
        orphan_lines=orphan_lines,
        warnings=warnings,
        pdf_path=str(pdf_path.resolve()),
        png_path=str(png_out.resolve()),
        pdf_sha256=file_sha256(pdf_path),
        errors=errors,
    )
