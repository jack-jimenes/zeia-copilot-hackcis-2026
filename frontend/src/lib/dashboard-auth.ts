import { createHash, timingSafeEqual } from "node:crypto";

export function dashboardAccess(request: Request): Response | undefined {
  const password = process.env.DASHBOARD_PASSWORD;
  if (process.env.NODE_ENV === "production" && (!password || password.length < 16)) {
    return new Response("Servicio sin configurar.", { status: 503 });
  }
  if (!password) return;
  const expected = `Basic ${Buffer.from(`zeia:${password}`).toString("base64")}`;
  const digest = (value: string) => createHash("sha256").update(value).digest();
  if (!timingSafeEqual(digest(request.headers.get("authorization") ?? ""), digest(expected))) {
    return new Response("Ingresa las credenciales de Zeia.", {
      status: 401,
      headers: { "WWW-Authenticate": 'Basic realm="Zeia", charset="UTF-8"', "Cache-Control": "no-store" },
    });
  }
}
