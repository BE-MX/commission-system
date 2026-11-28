import { ensureDatabase, getD1 } from "../../../../db/runtime";
import { requireAdminApi } from "../../../lib/admin-auth";
import { checkOrigin, replacePassword } from "../../../lib/password-login";
import { validPassword } from "../../../lib/customer-password";

export async function POST(request: Request) {
  const denied = await requireAdminApi(); if (denied) return denied;
  if (!checkOrigin(request)) return Response.json({ error: "请求来源无效" }, { status: 403 });
  const body = await request.json().catch(() => null) as { phone?: string; mode?: string; password?: string } | null;
  if (!body || typeof body.phone !== "string" || !/^1\d{10}$/.test(body.phone) || !validPassword(body.password) || !["retail", "wholesale"].includes(body.mode ?? "")) return Response.json({ error: "请填写客户手机号、商城身份和8至64位新密码" }, { status: 400 });
  await ensureDatabase();
  const exists = body.mode === "wholesale"
    ? await getD1().prepare("SELECT id FROM wholesale_accounts WHERE phone=?").bind(body.phone).first()
    : await getD1().prepare("SELECT id FROM customer_profiles WHERE phone=? UNION ALL SELECT id FROM orders WHERE customer_phone=? AND channel='retail' LIMIT 1").bind(body.phone, body.phone).first();
  if (!exists) return Response.json({ error: "客户不存在，请先建立客户账户" }, { status: 404 });
  await replacePassword(body.phone!, body.mode as "retail" | "wholesale", body.password!);
  return Response.json({ ok: true });
}
