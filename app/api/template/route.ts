import { NextResponse } from "next/server";
import path from "path";
import fs from "fs/promises";
import { getResume, saveTemplatePath, init, getTemplatesDir } from "@/lib/db";
import { buildTemplateDocxFromParsed } from "@/lib/template-from-resume";

/**
 * POST multipart: file (.docx) + resumeId
 * Builds a placeholder template from the uploaded docx using the stored parsed resume,
 * saves to data/templates/{resumeId}.docx, and links it for export.
 */
export async function POST(request: Request) {
  try {
    const formData = await request.formData();
    const file = formData.get("file") as File | null;
    const resumeId = (formData.get("resumeId") as string) || "default";
    if (!file || file.size === 0) {
      return NextResponse.json({ error: "No file provided" }, { status: 400 });
    }
    const name = file.name?.toLowerCase() ?? "";
    if (!name.endsWith(".docx")) {
      return NextResponse.json({ error: "File must be a .docx document" }, { status: 400 });
    }
    await init();
    const data = await getResume(resumeId);
    if (!data) {
      return NextResponse.json(
        { error: "Resume not found. Upload your resume first so we can map text to placeholders." },
        { status: 404 }
      );
    }
    const buffer = Buffer.from(await file.arrayBuffer());
    const built = await buildTemplateDocxFromParsed(buffer, data.parsed);
    const templatesDir = getTemplatesDir();
    await fs.mkdir(templatesDir, { recursive: true });
    const outPath = path.join(templatesDir, `${resumeId}.docx`);
    await fs.writeFile(outPath, built.buffer);
    await saveTemplatePath(resumeId, outPath);

    return NextResponse.json({
      success: true,
      resumeId,
      applied: built.applied,
      notFound: built.notFound,
      placeholdersInDoc: built.placeholdersInDoc,
      message:
        built.applied === 0 ?
          "No resume text matched the .docx XML. Use the same document you uploaded as resume (or regenerate after Save)."
        : `Template ready: ${built.applied} fields linked; export will use this layout.`,
    });
  } catch (err) {
    console.error("Template upload error:", err);
    return NextResponse.json(
      { error: err instanceof Error ? err.message : "Template upload failed" },
      { status: 500 }
    );
  }
}
