import { passwordLogin } from "../../lib/password-login";
import { ensureDatabase, getD1 } from "../../../db/runtime";
import { clearRetailCookie, getRetailPhone, readRetailToken } from "../../lib/retail-session";

export const dynamic = "force-dynamic";

export async function GET(request: Request) {
  const phone = await getRetailPhone(request.headers.get("cookie"));
  return phone ? Response.json({ authenticated: true, phone }) : Response.json({ authenticated: false }, { status: 401 });
}

export async function POST(request: Request) {
  return passwordLogin(request, "retail");
}

export async function DELETE(request: Request) {
  await ensureDatabase();
  const token = readRetailToken(request.headers.get("cookie"));
  if (token) await getD1().prepare("DELETE FROM retail_sessions WHERE token = ?").bind(token).run();
  const secure = new URL(request.url).protocol === "https:";
  return Response.json({ ok: true }, { headers: { "Set-Cookie": clearRetailCookie(secure) } });
}
