import { NextResponse } from "next/server";

export const dynamic = "force-dynamic";
export const runtime = "nodejs";

/**
 * Evaluation copy only (the Windows installer of Krov Document Control): the launcher passes
 * the people of the ready-made evaluation workspace in KDC_EVALUATION, so the sign-in page can
 * offer "choose who you are" instead of asking for an account. The server listens on
 * 127.0.0.1 only. Without KDC_EVALUATION (every hosted deployment) this route does not exist.
 */
export function GET() {
  const raw = process.env.KDC_EVALUATION;
  if (!raw) return NextResponse.json({ detail: "Not found" }, { status: 404 });
  try {
    return NextResponse.json(JSON.parse(raw), { headers: { "cache-control": "no-store" } });
  } catch {
    return NextResponse.json({ detail: "Not found" }, { status: 404 });
  }
}
