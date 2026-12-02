const backendUrl = (process.env.BACKEND_INTERNAL_URL || "http://127.0.0.1:8001").replace(/\/$/, "");
export const runtime = "nodejs";

export async function POST(request: Request, { params }: { params: Promise<{ siteId: string }> }) {
  const { siteId } = await params;
  const headers = new Headers();
  for (const name of ["authorization", "content-type", "content-length"]) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  const options: RequestInit & { duplex: "half" } = {
    method: "POST",
    headers,
    body: request.body,
    duplex: "half",
    signal: request.signal,
  };
  try {
    const response = await fetch(`${backendUrl}/api/sites/${encodeURIComponent(siteId)}/ingest-history`, options);
    return new Response(response.body, {
      status: response.status,
      headers: { "content-type": response.headers.get("content-type") ?? "application/json" },
    });
  } catch {
    return Response.json({ detail: "No pudimos conectar con el servicio de históricos." }, { status: 502 });
  }
}
