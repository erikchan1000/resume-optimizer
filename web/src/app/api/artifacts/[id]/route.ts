import { NextRequest, NextResponse } from "next/server";
import fs from "node:fs/promises";
import path from "node:path";
import { getRepoRoot, queryOne } from "@/lib/db";

const MIME_BY_EXT: Record<string, string> = {
  ".png": "image/png",
  ".jpg": "image/jpeg",
  ".jpeg": "image/jpeg",
  ".webp": "image/webp",
  ".pdf": "application/pdf",
  ".json": "application/json; charset=utf-8",
  ".txt": "text/plain; charset=utf-8",
  ".html": "text/html; charset=utf-8",
};

export async function GET(
  _request: NextRequest,
  context: { params: Promise<{ id: string }> },
) {
  try {
    const { id: rawId } = await context.params;
    const id = Number(rawId);
    if (!Number.isInteger(id) || id <= 0) {
      return NextResponse.json({ error: "Invalid artifact ID." }, { status: 400 });
    }

    const row = await queryOne<{ path: string; kind: string }>(
      `SELECT path, kind FROM artifacts WHERE id = $1`,
      [id],
    );
    if (!row) {
      return NextResponse.json(
        { error: `Artifact #${id} was not found.` },
        { status: 404 },
      );
    }

    const repoRoot = path.resolve(getRepoRoot());
    const runsRoot = path.resolve(repoRoot, "runs");
    const candidate = path.isAbsolute(row.path)
      ? path.resolve(row.path)
      : path.resolve(repoRoot, row.path);

    if (
      candidate !== runsRoot &&
      !candidate.startsWith(`${runsRoot}${path.sep}`)
    ) {
      return NextResponse.json(
        { error: "Artifact path is outside the runs directory." },
        { status: 403 },
      );
    }

    const data = await fs.readFile(candidate).catch(() => null);
    if (!data) {
      return NextResponse.json(
        { error: "Artifact file is missing on disk." },
        { status: 404 },
      );
    }

    const ext = path.extname(candidate).toLowerCase();
    const contentType = MIME_BY_EXT[ext] ?? "application/octet-stream";

    return new NextResponse(new Uint8Array(data), {
      status: 200,
      headers: {
        "Content-Type": contentType,
        "Cache-Control": "private, max-age=60",
      },
    });
  } catch (err) {
    const message =
      err instanceof Error ? err.message : "Couldn't stream artifact.";
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
