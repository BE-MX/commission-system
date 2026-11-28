import { ensureDatabase, getD1 } from "../../../db/runtime";
import { getRetailPhone, clearRetailCookie } from "../../lib/retail-session";
import { getWholesaleAccount, clearSessionCookie } from "../../lib/wholesale-session";
import { validPassword, verifyPassword } from "../../lib/customer-password";
import { checkOrigin, limitPasswordAction, replacePassword } from "../../lib/password-login";

export async function POST(request: Request) {
  if (!checkOrigin(request)) return Response.json({ error: "请求来源无效" }, { status: 403 });
  const body = await request.json().catch(() => null) as { mode?: string; currentPassword?: string; password?: string } | null;
  if (!body || !validPassword(body.password)) return Response.json({ error: "新密码请设置为8至64位" }, { status: 400 });
  const mode = body.mode === "wholesale" ? "wholesale" : "retail";
  const phone = mode === "retail" ? await getRetailPhone(request.headers.get("cookie")) : (await getWholesaleAccount(request.headers.get("cookie")))?.phone;
  if (!phone) return Response.json({ error: "请先登录" }, { status: 401 });
  await ensureDatabase();
  const limited = await limitPasswordAction(request, phone, mode); if (limited) return limited;
  const credential = await getD1().prepare("SELECT password_hash AS hash FROM customer_credentials WHERE phone=? AND channel=?").bind(phone, mode).first<{ hash: string }>();
  if (!credential || !await verifyPassword(body.currentPassword, credential.hash)) return Response.json({ error: "原密码不正确" }, { status: 401 });
  if (!await replacePassword(phone, mode, body.password, credential.hash)) return Response.json({ error: "密码已变化，请重新登录" }, { status: 409 });
  return Response.json({ ok: true }, { headers: { "Set-Cookie": (mode === "retail" ? clearRetailCookie : clearSessionCookie)(new URL(request.url).protocol === "https:") } });
}
