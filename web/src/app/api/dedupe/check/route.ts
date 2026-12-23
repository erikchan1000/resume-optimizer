import { NextRequest, NextResponse } from "next/server";
import { z } from "zod";
import { runDedupeCheck } from "@/lib/dedupe-query";

const DedupeCheckBodySchema = z.object({
  url: z.string().trim().optional(),
  provider: z.string().trim().optional(),
  external_id: z.string().trim().optional(),
  company: z.string().trim().optional(),
  title: z.string().trim().optional(),
});

export async function POST(request: NextRequest) {
  try {
    const body = await request.json().catch(() => null);
    const parsed = DedupeCheckBodySchema.safeParse(body);
    if (!parsed.success) {
      return NextResponse.json(
        { error: "Invalid dedupe check payload." },
        { status: 400 },
      );
    }

    const { url, provider, external_id, company, title } = parsed.data;
    if (!url && !(provider && external_id) && !(company && title)) {
      return NextResponse.json(
        { error: "Provide a URL, provider + external_id, or company + title." },
        { status: 400 },
      );
    }

    const result = await runDedupeCheck({
      url,
      provider,
      external_id,
      company,
      title,
    });
    return NextResponse.json(result);
  } catch (err) {
    const message =
      err instanceof Error ? err.message : "Couldn't check duplicate status.";
    return NextResponse.json({ error: message }, { status: 400 });
  }
}
