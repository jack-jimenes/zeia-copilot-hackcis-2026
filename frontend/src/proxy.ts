import { NextRequest, NextResponse } from "next/server";
import { dashboardAccess } from "@/lib/dashboard-auth";

export function proxy(request: NextRequest) {
  if (request.nextUrl.pathname === "/unifilar_salaverry.png") {
    return new Response(null, { status: 404 });
  }
  return dashboardAccess(request) ?? NextResponse.next();
}

export const config = { matcher: ["/", "/unifilar_salaverry.png"] };
