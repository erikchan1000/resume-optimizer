/**
 * Turn a styled resume .docx (same content as ParsedResume) into a template
 * by replacing literal text with {{placeholders}} in document order.
 */
import JSZip from "jszip";
import type { ParsedResume } from "./types";

export type Replacement = readonly [from: string, to: string];

/** Pairs [literal text, placeholder] in document order (first occurrence each). */
export function buildReplacementsInDocumentOrder(parsed: ParsedResume): Replacement[] {
  const pairs: Replacement[] = [];

  if (parsed.contact?.name) pairs.push([parsed.contact.name, "{{contact.name}}"]);
  if (parsed.contact?.email) pairs.push([parsed.contact.email, "{{contact.email}}"]);
  if (parsed.contact?.phone) pairs.push([parsed.contact.phone, "{{contact.phone}}"]);
  if (parsed.contact?.location) pairs.push([parsed.contact.location, "{{contact.location}}"]);
  if (parsed.contact?.linkedin) pairs.push([parsed.contact.linkedin, "{{contact.linkedin}}"]);

  parsed.education?.forEach((e, i) => {
    if (e.school) pairs.push([e.school, `{{education.${i}.school}}`]);
    if (e.degree) pairs.push([e.degree, `{{education.${i}.degree}}`]);
    if (e.dates) pairs.push([e.dates, `{{education.${i}.dates}}`]);
    if (e.gpa) pairs.push([e.gpa, `{{education.${i}.gpa}}`]);
  });

  parsed.experience?.forEach((exp, i) => {
    if (exp.company) pairs.push([exp.company, `{{experience.${i}.company}}`]);
    if (exp.location) pairs.push([exp.location, `{{experience.${i}.location}}`]);
    if (exp.dates) pairs.push([exp.dates, `{{experience.${i}.dates}}`]);
    if (exp.role) pairs.push([exp.role, `{{experience.${i}.role}}`]);
    if (exp.subheader) pairs.push([exp.subheader, `{{experience.${i}.subheader}}`]);
    exp.bullets?.forEach((b, j) => {
      if (b) pairs.push([b, `{{experience.${i}.bullet.${j}}}`]);
    });
  });

  parsed.projects?.forEach((proj, i) => {
    if (proj.title) pairs.push([proj.title, `{{projects.${i}.title}}`]);
    proj.bullets?.forEach((b, j) => {
      if (b) pairs.push([b, `{{projects.${i}.bullet.${j}}}`]);
    });
  });

  const skillsStr = parsed.skills?.join(", ");
  if (skillsStr) pairs.push([skillsStr, "{{skills}}"]);

  return pairs;
}

export function replaceFirst(str: string, from: string, to: string): string {
  const idx = str.indexOf(from);
  if (idx === -1) return str;
  return str.slice(0, idx) + to + str.slice(idx + from.length);
}

export interface BuildTemplateResult {
  buffer: Buffer;
  /** Replacements that changed document.xml */
  applied: number;
  /** Placeholder keys we attempted but literal was not found in XML */
  notFound: string[];
  /** Distinct {{keys}} present in output XML after build */
  placeholdersInDoc: string[];
}

/**
 * Read docx buffer, replace first occurrence of each resume literal with {{key}},
 * return template docx buffer + parse diagnostics.
 */
export async function buildTemplateDocxFromParsed(
  docxBuffer: Buffer,
  parsed: ParsedResume
): Promise<BuildTemplateResult> {
  const zip = await JSZip.loadAsync(docxBuffer);
  const docEntry = zip.file("word/document.xml");
  if (!docEntry) {
    throw new Error("Invalid .docx: word/document.xml missing");
  }
  let docXml = await docEntry.async("string");
  const replacements = buildReplacementsInDocumentOrder(parsed);
  const notFound: string[] = [];
  let applied = 0;

  for (const [from, to] of replacements) {
    if (!from || from.length === 0) continue;
    const before = docXml;
    docXml = replaceFirst(docXml, from, to);
    if (docXml !== before) applied++;
    else notFound.push(to.slice(2, -2));
  }

  zip.file("word/document.xml", docXml);
  const buffer = Buffer.from(await zip.generateAsync({ type: "nodebuffer" }));

  const placeholdersInDoc = new Set<string>();
  const re = /\{\{([a-z0-9_.]+)\}\}/gi;
  let m: RegExpExecArray | null;
  while ((m = re.exec(docXml)) !== null) placeholdersInDoc.add(m[1]);

  return {
    buffer,
    applied,
    notFound,
    placeholdersInDoc: [...placeholdersInDoc].sort(),
  };
}
