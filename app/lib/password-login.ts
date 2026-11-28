import { ensureDatabase, getD1 } from "../../db/runtime";
import { hashPassword, validPassword, verifyPassword } from "./customer-password";
import { retailCookie } from "./retail-session";
import { sessionCookie } from "./wholesale-session";
import type { WholesaleAccount } from "./types";

export function checkOrigin(request: Request) {
  const origin = request.headers.get("origin");
  return !origin || origin === new URL(request.url).origin;
}
export async function limitPasswordAction(request: Request, phone: string, channel: string) {
  const db = getD1(), bucket = Math.floor(Date.now() / 900000);
  const ip = request.headers.get("cf-connecting-ip") ?? "unknown";
  const digest = [...new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(ip)))].map((n) => n.toString(16).padStart(2, "0")).join("");
  for (const [key, limit] of [[`phone:${channel}:${phone}`, 10], [`ip:${digest}`, 50]] as const) {
    const row = await db.prepare(`INSERT INTO password_attempts(key,bucket,attempts) VALUES(?,?,1)
      ON CONFLICT(key) DO UPDATE SET bucket=excluded.bucket,attempts=CASE WHEN password_attempts.bucket=excluded.bucket THEN password_attempts.attempts+1 ELSE 1 END
      WHERE password_attempts.bucket<>excluded.bucket OR password_attempts.attempts<? RETURNING attempts`).bind(key, bucket, limit).first();
    if (!row) return Response.json({ error: "尝试次数较多，请15分钟后再试" }, { status: 429, headers: { "Retry-After": "900" } });
  }
  await db.prepare("DELETE FROM password_attempts WHERE bucket<?").bind(bucket - 96).run();
  return null;
}

export async function passwordLogin(request: Request, channel: "retail" | "wholesale") {
  if (!checkOrigin(request)) return Response.json({ error: "请求来源无效" }, { status: 403 });
  const body = await request.json().catch(() => null) as { phone?: unknown; password?: unknown; action?: string } | null;
  const phone = typeof body?.phone === "string" ? body.phone : "";
  if (!/^1\d{10}$/.test(phone) || !validPassword(body?.password)) return Response.json({ error: "请填写11位手机号和8至64位密码，英文区分大小写" }, { status: 400 });
  if (body?.action && body.action !== "register" && body.action !== "login") return Response.json({ error: "操作无效" }, { status: 400 });
  if (channel === "wholesale" && body?.action === "register") return Response.json({ error: "批发账户需后台开通" }, { status: 403 });
  await ensureDatabase();
  const limited = await limitPasswordAction(request, phone, channel); if (limited) return limited;
  const db = getD1(), now = new Date().toISOString();
  const credential = await db.prepare("SELECT password_hash AS hash FROM customer_credentials WHERE phone=? AND channel=?").bind(phone, channel).first<{ hash: string }>();
  const profile = await db.prepare("SELECT status FROM customer_profiles WHERE phone=?").bind(phone).first<{ status: string }>();
  const account = channel === "wholesale" ? await db.prepare(`SELECT id,company_name AS companyName,phone,level,sales_person AS salesPerson,note FROM wholesale_accounts WHERE phone=? AND status='active'`).bind(phone).first<WholesaleAccount>() : null;
  let hash = credential?.hash;
  if (channel === "retail" && body?.action === "register") {
    const history = await db.prepare("SELECT id FROM orders WHERE customer_phone=? LIMIT 1").bind(phone).first();
    const wholesale = await db.prepare("SELECT id FROM wholesale_accounts WHERE phone=? LIMIT 1").bind(phone).first();
    if (credential || profile || history || wholesale) return Response.json({ error: "该号码已有客户资料，请登录；尚未设置密码或忘记密码请联系客服" }, { status: 409 });
    hash = await hashPassword(body.password);
    try {
      await db.batch([
        db.prepare("INSERT INTO customer_profiles(phone,channel,display_name,store_name,level,sales_person,customer_service,note,referral_code,status,created_at) VALUES(?,'retail','莱莎会员','','retail','未分配','','',?,'active',?)").bind(phone, `D-${crypto.randomUUID().slice(0, 12)}`, now),
        db.prepare("INSERT INTO customer_credentials(phone,channel,password_hash,updated_at) VALUES(?,'retail',?,?)").bind(phone, hash, now),
      ]);
    } catch { return Response.json({ error: "该号码已登记，请登录或联系客服" }, { status: 409 }); }
  } else if (profile?.status === "disabled" || (channel === "wholesale" && !account) || !await verifyPassword(body?.password, hash)) {
    const query = channel === "retail" ? "INSERT INTO retail_access_logs(phone,result,access_at) VALUES(?,'failed',?)" : "INSERT INTO wholesale_access_logs(phone,result,access_at) VALUES(?,'failed',?)";
    await db.prepare(query).bind(phone, now).run();
    return Response.json({ error: "手机号或密码不正确，未开通或忘记密码请联系客服" }, { status: 401 });
  }
  const token = crypto.randomUUID(), expiry = new Date(Date.now() + 604800000).toISOString();
  // A password reset racing with login must prevent the stale password creating a new session.
  const insert = channel === "retail"
    ? db.prepare("INSERT INTO retail_sessions(token,phone,expires_at,created_at) SELECT ?,?,?,? WHERE EXISTS(SELECT 1 FROM customer_credentials WHERE phone=? AND channel='retail' AND password_hash=?)").bind(token, phone, expiry, now, phone, hash)
    : db.prepare("INSERT INTO wholesale_sessions(token,account_id,expires_at,created_at) SELECT ?,?,?,? WHERE EXISTS(SELECT 1 FROM customer_credentials WHERE phone=? AND channel='wholesale' AND password_hash=?)").bind(token, account!.id, expiry, now, phone, hash);
  const inserted = await insert.run();
  if (!inserted.meta.changes) return Response.json({ error: "密码已更新，请重新登录" }, { status: 409 });
  const query = channel === "retail" ? "INSERT INTO retail_access_logs(phone,result,access_at) VALUES(?,'success',?)" : "INSERT INTO wholesale_access_logs(phone,result,access_at) VALUES(?,'success',?)";
  await db.prepare(query).bind(phone, now).run();
  return Response.json({ authenticated: true, phone, ...(account ? { account } : {}) }, { headers: { "Set-Cookie": (channel === "retail" ? retailCookie : sessionCookie)(token, new URL(request.url).protocol === "https:") } });
}

export async function replacePassword(phone: string, channel: "retail" | "wholesale", password: string, expectedHash?: string) {
  const db = getD1(), hash = await hashPassword(password), now = new Date().toISOString();
  const statement = expectedHash
    ? db.prepare("UPDATE customer_credentials SET password_hash=?,updated_at=? WHERE phone=? AND channel=? AND password_hash=? RETURNING phone").bind(hash, now, phone, channel, expectedHash)
    : db.prepare("INSERT INTO customer_credentials(phone,channel,password_hash,updated_at) VALUES(?,?,?,?) ON CONFLICT(phone,channel) DO UPDATE SET password_hash=excluded.password_hash,updated_at=excluded.updated_at RETURNING phone").bind(phone, channel, hash, now);
  // Both run atomically; a concurrent change may invalidate extra sessions but cannot restore an old password.
  const results = await db.batch([statement, channel === "retail" ? db.prepare("DELETE FROM retail_sessions WHERE phone=?").bind(phone) : db.prepare("DELETE FROM wholesale_sessions WHERE account_id IN(SELECT id FROM wholesale_accounts WHERE phone=?)").bind(phone)]);
  return Boolean(results[0].meta.changes);
}
