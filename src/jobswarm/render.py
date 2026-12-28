"""Deterministic HTML/CSS -> Chromium PDF (and optional DOCX) resume renderer."""

from __future__ import annotations

import html
from pathlib import Path

from docx import Document
from docx.shared import Inches, Pt
from playwright.sync_api import sync_playwright

from jobswarm.models import LayoutReport, TailoredResume
from jobswarm.verify import verify_pdf_layout

RESUME_CSS = """
@page {
  size: letter;
  margin: 0.28in 0.34in;
}
* {
  box-sizing: border-box;
}
body {
  margin: 0;
  padding: 0;
  font-family: -apple-system, BlinkMacSystemFont, "Helvetica Neue", Helvetica, Arial, sans-serif;
  font-size: 10.2pt;
  line-height: 1.42;
  color: #000000;
}
a {
  color: #1d4ed8;
  text-decoration: none;
}
header {
  text-align: center;
  margin-bottom: 8pt;
}
h1 {
  margin: 0 0 3pt 0;
  font-size: 24pt;
  font-weight: 700;
  letter-spacing: 0.2pt;
  line-height: 1.1;
  color: #000000;
}
.contact {
  font-size: 9.5pt;
  color: #000000;
}
section {
  margin-top: 11pt;
}
h2 {
  margin: 0 0 5pt 0;
  padding-bottom: 2pt;
  font-size: 10.6pt;
  font-weight: 700;
  letter-spacing: 0.4pt;
  text-transform: uppercase;
  border-bottom: 1.1pt solid #000000;
  color: #000000;
}
.entry {
  margin-bottom: 9.5pt;
}
.entry:last-child {
  margin-bottom: 0;
}
.row {
  display: flex;
  justify-content: space-between;
  align-items: baseline;
  gap: 8pt;
}
.primary {
  font-weight: 700;
  font-size: 10.3pt;
  color: #000000;
}
.loc {
  font-weight: 400;
  font-size: 10.0pt;
  color: #000000;
}
.meta {
  font-weight: 700;
  font-size: 9.9pt;
  color: #000000;
  white-space: nowrap;
}
.subrow {
  font-size: 9.8pt;
  margin-top: 0.5pt;
  color: #000000;
}
.role {
  font-style: normal;
  font-weight: 700;
}
.stack {
  color: #111111;
}
ul {
  margin: 3.2pt 0 0 0;
  padding-left: 14pt;
}
li {
  margin-bottom: 5.0pt;
  text-wrap: pretty;
}
li:last-child {
  margin-bottom: 0;
}
.skills-row {
  margin-bottom: 3.4pt;
  font-size: 9.8pt;
  line-height: 1.41;
  text-wrap: pretty;
}
.skills-row:last-child {
  margin-bottom: 0;
}
.skills-label {
  font-weight: 700;
}
"""


def _esc(s: str) -> str:
    return html.escape(s, quote=True)


def render_resume_html(resume: TailoredResume) -> str:
    c = resume.contact
    contact_parts = [
        f'<a href="mailto:{_esc(c.email)}">{_esc(c.email)}</a>',
        f'<a href="{_esc(c.linkedin)}">LinkedIn</a>',
        f'<a href="{_esc(c.github)}">GitHub</a>',
    ]
    if c.website:
        contact_parts.append(f'<a href="{_esc(c.website)}">Website</a>')
    contact_parts.extend([_esc(c.phone), _esc(c.location)])

    exp_blocks: list[str] = []
    for exp in resume.experience:
        bullets_html = "".join(f"<li>{_esc(b.text)}</li>" for b in exp.bullets)
        exp_blocks.append(
            f"""
            <div class="entry">
              <div class="row">
                <div class="primary">{_esc(exp.company)} <span class="loc">| {_esc(exp.location)}</span></div>
                <div class="meta">{_esc(exp.dates)}</div>
              </div>
              <div class="subrow">
                <span class="role">{_esc(exp.role)}</span>
              </div>
              <ul>{bullets_html}</ul>
            </div>
            """
        )

    proj_section = ""
    if resume.projects:
        proj_blocks: list[str] = []
        for proj in resume.projects:
            bullets_html = "".join(f"<li>{_esc(b.text)}</li>" for b in proj.bullets)
            title_html = (
                f'<a href="{_esc(proj.url)}">{_esc(proj.title)}</a>' if proj.url else _esc(proj.title)
            )
            stack_str = ", ".join(proj.tech_stack)
            proj_blocks.append(
                f"""
                <div class="entry">
                  <div class="row">
                    <div class="primary">{title_html} <span class="stack">| {_esc(stack_str)}</span></div>
                  </div>
                  <ul>{bullets_html}</ul>
                </div>
                """
            )
        proj_section = f"<section><h2>Projects</h2>{''.join(proj_blocks)}</section>"

    skills_rows = "".join(
        f'<div class="skills-row"><span class="skills-label">{_esc(cat)}:</span> {_esc(", ".join(items))}</div>'
        for cat, items in resume.skills.items()
        if items
    )

    edu_blocks = []
    for edu in resume.education:
        parts = [p for p in [edu.degree, f"GPA: {edu.gpa}" if edu.gpa else None] if p]
        meta_part = f' <span class="primary">| {_esc(" | ".join(parts))}</span>' if parts else ""
        edu_blocks.append(
            f"""
            <div class="entry">
              <div class="row">
                <div class="primary">{_esc(edu.school)}{meta_part}</div>
                <div class="meta">{_esc(edu.dates)}</div>
              </div>
            </div>
            """
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <title>{_esc(c.name)} — Resume</title>
  <style>{RESUME_CSS}</style>
</head>
<body>
  <header>
    <h1>{_esc(c.name)}</h1>
    <div class="contact">{' &nbsp;|&nbsp; '.join(contact_parts)}</div>
  </header>
  <section>
    <h2>Work Experience</h2>
    {''.join(exp_blocks)}
  </section>
  {proj_section}
  <section>
    <h2>Skills</h2>
    {skills_rows}
  </section>
  <section>
    <h2>Education</h2>
    {''.join(edu_blocks)}
  </section>
</body>
</html>
"""


def render_resume_pdf(
    resume: TailoredResume,
    out_dir: Path,
    filename: str = "Erik_Chan_Resume.pdf",
    *,
    allow_orphans: bool = False,
) -> LayoutReport:
    """Render HTML -> headless Chromium PDF -> PyMuPDF 1-page gate + PNG preview."""
    out_dir.mkdir(parents=True, exist_ok=True)
    html_path = out_dir / "resume.html"
    pdf_path = out_dir / filename
    png_path = out_dir / "resume_page1.png"

    html_doc = render_resume_html(resume)
    html_path.write_text(html_doc, encoding="utf-8")

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome", headless=True)
        try:
            page = browser.new_page()
            page.set_content(html_doc, wait_until="load")
            page.pdf(
                path=str(pdf_path),
                format="Letter",
                print_background=True,
                prefer_css_page_size=True,
            )
        finally:
            browser.close()

    return verify_pdf_layout(pdf_path, png_path, allow_orphans=allow_orphans)


def render_resume_docx(resume: TailoredResume, out_path: Path) -> Path:
    """Optional clean ATS-friendly .docx export when an ATS requires Word format."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc = Document()
    for section in doc.sections:
        section.top_margin = Inches(0.30)
        section.bottom_margin = Inches(0.30)
        section.left_margin = Inches(0.36)
        section.right_margin = Inches(0.36)

    p_name = doc.add_paragraph()
    run = p_name.add_run(resume.contact.name)
    run.bold = True
    run.font.size = Pt(20)

    contact_line = " | ".join(
        x
        for x in [
            resume.contact.email,
            resume.contact.linkedin,
            resume.contact.github,
            resume.contact.website,
            resume.contact.phone,
            resume.contact.location,
        ]
        if x
    )
    p_contact = doc.add_paragraph(contact_line)
    p_contact.runs[0].font.size = Pt(9)

    def add_heading(text: str) -> None:
        p = doc.add_paragraph()
        r = p.add_run(text.upper())
        r.bold = True
        r.font.size = Pt(10)

    add_heading("Work Experience")
    for exp in resume.experience:
        p = doc.add_paragraph()
        r = p.add_run(f"{exp.company} | {exp.location} | {exp.dates}")
        r.bold = True
        r.font.size = Pt(9.5)
        p2 = doc.add_paragraph(exp.role)
        p2.runs[0].bold = True
        p2.runs[0].font.size = Pt(9.5)
        for b in exp.bullets:
            pb = doc.add_paragraph(b.text, style="List Bullet")
            pb.runs[0].font.size = Pt(9)

    if resume.projects:
        add_heading("Projects")
        for proj in resume.projects:
            p = doc.add_paragraph()
            r = p.add_run(f"{proj.title} | {', '.join(proj.tech_stack)}")
            r.bold = True
            r.font.size = Pt(9.5)
            for b in proj.bullets:
                pb = doc.add_paragraph(b.text, style="List Bullet")
                pb.runs[0].font.size = Pt(9)

    add_heading("Skills")
    for cat, items in resume.skills.items():
        if items:
            p = doc.add_paragraph()
            r1 = p.add_run(f"{cat}: ")
            r1.bold = True
            r1.font.size = Pt(9)
            r2 = p.add_run(", ".join(items))
            r2.font.size = Pt(9)

    add_heading("Education")
    for edu in resume.education:
        parts = [p for p in [edu.school, edu.degree, f"GPA: {edu.gpa}" if edu.gpa else None, edu.dates] if p]
        p = doc.add_paragraph(" | ".join(parts))
        p.runs[0].font.size = Pt(9.5)

    doc.save(str(out_path))
    return out_path
