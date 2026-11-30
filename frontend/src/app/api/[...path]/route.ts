import { dashboardAccess } from "@/lib/dashboard-auth";

const MAX_BODY_BYTES = 4 * 1024 * 1024 + 16 * 1024;

async function forward(request: Request, context: RouteContext<"/api/[...path]">) {
  const hosted = process.env.NODE_ENV === "production";
  const backend = process.env.BACKEND_INTERNAL_URL;
  const token = process.env.BACKEND_API_TOKEN;
  const denied = dashboardAccess(request);
  if (denied) return denied;
  if (hosted && (!backend?.startsWith("https://") || !token || token.length < 32)) {
    return Response.json({ detail: "Servicio sin configurar." }, { status: 503 });
  }

  const { path } = await context.params;
  if (path.some((part) => !/^[a-z0-9_-]+$/i.test(part))) {
    return new Response(null, { status: 404 });
  }
  const incoming = new URL(request.url);
  const upstream = new URL(`/api/${path.join("/")}`, backend ?? "http://127.0.0.1:8001");
  upstream.search = incoming.search;

  const headers = new Headers();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  let body: Uint8Array<ArrayBuffer> | undefined;
  if (request.method === "POST") {
    const origin = request.headers.get("origin");
    if ((origin && origin !== incoming.origin) || request.headers.get("sec-fetch-site") === "cross-site") {
      return Response.json({ detail: "Origen no permitido." }, { status: 403 });
    }
    if (Number(request.headers.get("content-length")) > MAX_BODY_BYTES) {
      return Response.json({ detail: "La carga supera el límite de 4 MiB." }, { status: 413 });
    }
    const contentType = request.headers.get("content-type");
    if (contentType) headers.set("Content-Type", contentType);
    const reader = request.body?.getReader();
    if (reader) {
      const chunks: Uint8Array[] = [];
      let length = 0;
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        length += value.length;
        if (length > MAX_BODY_BYTES) {
          await reader.cancel();
          return Response.json({ detail: "La carga supera el límite de 4 MiB." }, { status: 413 });
        }
        chunks.push(value);
      }
      body = new Uint8Array(length);
      let offset = 0;
      for (const chunk of chunks) {
        body.set(chunk, offset);
        offset += chunk.length;
      }
    }
  }

  try {
    const response = await fetch(upstream, {
      method: request.method, headers, body, cache: "no-store", redirect: "error", signal: request.signal,
    });
    const output = new Headers({ "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff" });
    for (const name of ["content-type", "content-disposition", "retry-after"]) {
      const value = response.headers.get(name);
      if (value) output.set(name, value);
    }
    return new Response(response.body, { status: response.status, headers: output });
  } catch {
    return Response.json({ detail: "El servicio de análisis no está disponible." }, { status: 502 });
  }
}

export { forward as GET, forward as POST };
