import { ensureDatabase, getD1 } from "../../../db/runtime";
import { requireAdminApi } from "../../lib/admin-auth";
import { hashPassword, validPassword } from "../../lib/customer-password";
import { checkOrigin } from "../../lib/password-login";
export const dynamic = "force-dynamic";
export async function GET() {
  const denied = await requireAdminApi(); if (denied) return denied;
  await ensureDatabase();
  const rows = await getD1().prepare("SELECT id,company_name AS companyName,phone,level,sales_person AS salesPerson,note FROM wholesale_accounts WHERE status='active' ORDER BY id DESC").all();
  return Response.json({ accounts: rows.results });
}
export async function POST(request: Request) {
  const denied = await requireAdminApi(); if (denied) return denied;
  if (!checkOrigin(request)) return Response.json({ error: "请求来源无效" }, { status: 403 });
  const body = await request.json().catch(() => null) as Record<string, unknown> | null;
  if (!body || !validPassword(body.password)) return Response.json({ error: "请设置8至64位初始密码" }, { status: 400 });
  const name = String(body.companyName ?? "").trim(), phone = String(body.phone ?? "");
  if (!name || !/^1\d{10}$/.test(phone) || !["a", "b"].includes(String(body.level))) return Response.json({ error: "请填写门店名称、11位手机号和客户等级" }, { status: 400 });
  await ensureDatabase();
  const hash = await hashPassword(body.password), now = new Date().toISOString(), sales = String(body.salesPerson ?? "未分配"), note = String(body.note ?? "");
  try {
    await getD1().batch([
      getD1().prepare("INSERT INTO wholesale_accounts(company_name,phone,level,sales_person,note,status,created_at) VALUES(?,?,?,?,?,'active',?)").bind(name,phone,body.level,sales,note,now),
      getD1().prepare(`INSERT INTO customer_profiles(phone,channel,display_name,store_name,level,sales_person,customer_service,note,referral_code,status,created_at) VALUES(?,'wholesale',?,?,?,?, '小莱客服',?,?,'active',?) ON CONFLICT(phone) DO NOTHING`).bind(phone,name,name,body.level,sales,note,`D-${crypto.randomUUID().slice(0,12)}`,now),
      getD1().prepare("INSERT INTO customer_credentials(phone,channel,password_hash,updated_at) VALUES(?,'wholesale',?,?) ON CONFLICT(phone,channel) DO UPDATE SET password_hash=excluded.password_hash,updated_at=excluded.updated_at").bind(phone,hash,now),
    ]);
    return Response.json({ ok:true }, { status:201 });
  } catch { return Response.json({ error:"该手机号已存在，请在客户管理中设置密码" }, { status:409 }); }
}
