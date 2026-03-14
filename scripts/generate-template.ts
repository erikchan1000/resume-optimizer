/**
 * Builds public/template.docx from the existing resume file so the template
 * has the exact same styling and layout. Replaces content with {{fieldName}}
 * placeholders in document order so the backend can populate from parsed data.
 *
 * Run: npx tsx scripts/generate-template.ts
 *
 * Uses RESUME_SOURCE_PATH env or "Erik_Chan_resume (1).docx" in project root.
 */
import path from "path";
import fs from "fs/promises";
import { fileURLToPath } from "url";
import { parseResumeFromPath } from "../lib/resume-parser";
import { buildTemplateDocxFromParsed } from "../lib/template-from-resume";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const PROJECT_ROOT = path.join(__dirname, "..");
const RESUME_SOURCE =
  process.env.RESUME_SOURCE_PATH ||
  path.join(PROJECT_ROOT, "Erik_Chan_resume (1).docx");
const OUT_PATH = path.join(PROJECT_ROOT, "public", "template.docx");

async function main() {
  console.log("Parsing resume:", RESUME_SOURCE);
  const parsed = await parseResumeFromPath(RESUME_SOURCE);
  const buf = await fs.readFile(RESUME_SOURCE);
  const built = await buildTemplateDocxFromParsed(buf, parsed);
  console.log("Applied replacements:", built.applied);
  if (built.notFound.length) console.warn("Not found in XML (first occurrence):", built.notFound.slice(0, 20));
  await fs.mkdir(path.dirname(OUT_PATH), { recursive: true });
  await fs.writeFile(OUT_PATH, built.buffer);
  console.log("Wrote", OUT_PATH);
}

main().catch((err) => {
  console.error(err);
  process.exit(1);
});
