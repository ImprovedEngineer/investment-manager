import { NextRequest, NextResponse } from "next/server";

export const dynamic = "force-dynamic";
const ROOTS = new Set([
  "portfolio",
  "backtests",
  "baseline",
  "accounts",
  "statements",
  "runs",
  "watchlist",
  "transactions",
  "reconciliations",
  "issues",
  "positions",
  "legacy",
  "imports",
  "securities",
  "research",
  "screen",
  "evidence-checks",
  "recommendations",
  "orders",
  "jobs",
  "settings",
  "activity",
  "system",
]);

async function proxy(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> },
) {
  const { path } = await context.params;
  const origins = (
    process.env.APP_ORIGINS || "http://localhost:3000,http://127.0.0.1:3000"
  ).split(",");
  const hosts = origins.map((x) => new URL(x).host);
  if (
    !hosts.includes(request.headers.get("host") || "") ||
    !ROOTS.has(path[0]) ||
    path.some((p) => !p || p === ".." || p.includes("/"))
  ) {
    return NextResponse.json(
      { detail: "Local application access only" },
      { status: 403 },
    );
  }
  const mutation = request.method !== "GET";
  if (
    mutation &&
    (!origins.includes(request.headers.get("origin") || "") ||
      request.headers.get("content-type")?.split(";")[0] !==
        "application/json" ||
      request.headers.get("sec-fetch-site") === "cross-site")
  ) {
    return NextResponse.json(
      { detail: "Same-origin JSON request required" },
      { status: 403 },
    );
  }
  if (Number(request.headers.get("content-length") || 0) > 2_100_000)
    return NextResponse.json({ detail: "Request too large" }, { status: 413 });
  try {
    let body: string | undefined;
    if (mutation) {
      const reader = request.body?.getReader();
      const parts: Uint8Array[] = [];
      let length = 0;
      if (reader) {
        while (true) {
          const { done, value } = await reader.read();
          if (done) break;
          length += value.length;
          if (length > 2_100_000) {
            await reader.cancel();
            return NextResponse.json(
              { detail: "Request too large" },
              { status: 413 },
            );
          }
          parts.push(value);
        }
      }
      body = Buffer.concat(parts).toString("utf8");
    }
    const response = await fetch(
      `${process.env.API_URL || "http://api:8000"}/${path.map(encodeURIComponent).join("/")}${request.nextUrl.search}`,
      {
        method: request.method,
        headers: {
          "Content-Type": "application/json",
          "X-Internal-Token": process.env.INTERNAL_API_TOKEN || "",
        },
        body,
        cache: "no-store",
        signal: AbortSignal.timeout(100_000),
      },
    );
    return new NextResponse(await response.text(), {
      status: response.status,
      headers: {
        "Content-Type":
          response.ok && path[0] === "backtests" && path[2] === "report"
            ? "text/html; charset=utf-8"
            : "application/json",
        ...(path[0] === "backtests" && path[2] === "report"
          ? {
              "Content-Security-Policy":
                "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; base-uri 'none'; frame-ancestors 'self'",
            }
          : {}),
        "Cache-Control": "no-store",
        "X-Content-Type-Options": "nosniff",
      },
    });
  } catch {
    return NextResponse.json(
      { detail: "Backend unavailable. Check the API service in Docker logs." },
      { status: 503 },
    );
  }
}
export const GET = proxy;
export const POST = proxy;
