import { NextRequest, NextResponse } from "next/server";
import { execFile } from "node:child_process";
import path from "node:path";
import { promisify } from "node:util";
import { z } from "zod";
import { getDatabaseUrl, getRepoRoot } from "@/lib/db";

const execFileAsync = promisify(execFile);

const AutoDistillBodySchema = z.object({
  seed_title: z.string().trim().max(300).optional(),
  seed_job_text: z.string().trim().max(15000).optional(),
  save: z.boolean().optional().default(false),
});

export async function POST(request: NextRequest) {
  try {
    const body = await request.json().catch(() => ({}));
    const parsed = AutoDistillBodySchema.safeParse(body);
    if (!parsed.success) {
      return NextResponse.json(
        { error: "Invalid auto-distill request." },
        { status: 400 },
      );
    }

    const { seed_title, seed_job_text, save } = parsed.data;
    const repoRoot = getRepoRoot();
    const args = ["-m", "jobswarm", "distill-profile"];

    const combinedSeed = [seed_title, seed_job_text]
      .filter((s): s is string => Boolean(s && s.trim()))
      .join("\n\n");

    if (combinedSeed) {
      args.push("--seed-role", combinedSeed);
    }
    if (save) {
      args.push("--save");
    }

    const { stdout } = await execFileAsync("python3", args, {
      cwd: repoRoot,
      timeout: 20_000,
      maxBuffer: 2 * 1024 * 1024,
      env: {
        ...process.env,
        DATABASE_URL: getDatabaseUrl(),
        PYTHONPATH: path.join(repoRoot, "src"),
      },
    });

    const data = JSON.parse(stdout);
    if (!data || data.ok === false) {
      return NextResponse.json(
        { error: data?.error || "Couldn't distill filters from resume." },
        { status: 500 },
      );
    }

    return NextResponse.json(data);
  } catch (err) {
    let message = "Couldn't distill filters from resume.";
    if (err && typeof err === "object") {
      const execErr = err as { stderr?: string; stdout?: string; message?: string };
      const raw = execErr.stderr?.trim() || execErr.stdout?.trim();
      if (raw) {
        try {
          const parsedErr = JSON.parse(raw);
          if (parsedErr?.error) message = String(parsedErr.error);
        } catch {
          message = raw.split("\n")[0] || message;
        }
      } else if (execErr.message) {
        message = execErr.message;
      }
    }
    return NextResponse.json({ error: message }, { status: 500 });
  }
}
