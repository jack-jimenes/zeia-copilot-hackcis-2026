const backendUrl = (process.env.BACKEND_INTERNAL_URL || "http://127.0.0.1:8001").replace(/\/$/, "");

export async function GET(request: Request, { params }: { params: Promise<{ siteId: string }> }) {
  const { siteId } = await params;
  const headers = new Headers();
  const authorization = request.headers.get("authorization");
  if (authorization) headers.set("authorization", authorization);

  // La primera consulta puede convertir y reanalizar un DWG guardado.
  const deadline = AbortSignal.timeout(90_000);
  try {
    const response = await fetch(`${backendUrl}/api/sites/${encodeURIComponent(siteId)}/circuits`, {
      headers,
      cache: "no-store",
      signal: AbortSignal.any([request.signal, deadline]),
    });
    return new Response(response.body, {
      status: response.status,
      headers: {
        "content-type": response.headers.get("content-type") ?? "application/json",
        "cache-control": "private, no-store",
      },
    });
  } catch {
    return deadline.aborted
      ? Response.json({ detail: "El plano tardó demasiado en cargar." }, { status: 504 })
      : Response.json({ detail: "No pudimos conectar con el servicio del plano." }, { status: 502 });
  }
}
