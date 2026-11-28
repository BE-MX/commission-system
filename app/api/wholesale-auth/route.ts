import { passwordLogin } from "../../lib/password-login";
import { ensureDatabase, getD1 } from "../../../db/runtime";
import { clearSessionCookie, getWholesaleAccount, readSessionToken } from "../../lib/wholesale-session";


export const dynamic = "force-dynamic";

export async function GET(request: Request) {
  const account = await getWholesaleAccount(request.headers.get("cookie"));
  return account ? Response.json({ authenticated: true, account }) : Response.json({ authenticated: false }, { status: 401 });
}

export async function POST(request: Request) {
  return passwordLogin(request, "wholesale");
}

export async function DELETE(request: Request) {
  await ensureDatabase();
  const token = readSessionToken(request.headers.get("cookie"));
  if (token) await getD1().prepare("DELETE FROM wholesale_sessions WHERE token = ?").bind(token).run();
  const secure = new URL(request.url).protocol === "https:";
  return Response.json({ ok: true }, { headers: { "Set-Cookie": clearSessionCookie(secure) } });
}
