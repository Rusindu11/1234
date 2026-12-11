import { NextResponse, type NextRequest } from "next/server";
import { checkAccess, unauthorizedHeaders } from "@/lib/security/access";

/**
 * Runs before every page and API route. See src/lib/security/access.ts for the
 * rules. Keep this file thin: the decision logic lives in the security module.
 */
export function proxy(req: NextRequest) {
  const decision = checkAccess(req.headers.get("authorization"), process.env);
  if (decision.ok) return NextResponse.next();
  return new NextResponse(decision.message, {
    status: decision.status,
    headers: {
      "Content-Type": "text/plain; charset=utf-8",
      "Cache-Control": "no-store",
      ...(decision.status === 401 ? unauthorizedHeaders() : {}),
    },
  });
}

export const config = {
  // Everything except hashed build assets, which contain no user data.
  matcher: ["/((?!_next/static|_next/image).*)"],
};
