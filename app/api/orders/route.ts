import { referralOwner } from "../../lib/referral-owner";
import { readStoreSettings } from "../../lib/store-settings";
import { paidOrderSql } from "../../lib/operating-checks";
import { validateShipping, addressKey } from "../../lib/shipping-address";
import { checkOrigin } from "../../lib/password-login";
import { ensureDatabase, getD1 } from "../../../db/runtime";
import { requireAdminApi } from "../../lib/admin-auth";
import { getRetailPhone } from "../../lib/retail-session";
import { getWholesaleAccount } from "../../lib/wholesale-session";
import { normalizeCart, quoteCart, type OptionProduct } from "../../lib/product-options";
import { withOrderItems } from "../../lib/order-items";
export const dynamic = "force-dynamic";
export async function GET() {
  const denied = await requireAdminApi(); if (denied) return denied;
  await ensureDatabase();
  const rows = await getD1().prepare(`SELECT id,order_no AS orderNo,channel,customer_phone AS customerPhone,customer_name AS customerName,level,sales_person AS salesPerson,status,payment_status AS paymentStatus,logistics_company AS logisticsCompany,tracking_no AS trackingNo,logistics_status AS logisticsStatus,item_count AS itemCount,amount,commission_amount AS commissionAmount,created_at AS createdAt,shipped_at AS shippedAt,shipping_json AS shippingJson,has_unpriced AS hasUnpriced,stock_reserved AS stockReserved FROM orders ORDER BY created_at DESC LIMIT 200`).all<{id:number}>();
  return Response.json({ orders: await withOrderItems(rows.results) });
}
export async function POST(request: Request) {
  if (!checkOrigin(request)) return Response.json({error:"请求来源无效"},{status:403});
  const body = await request.json().catch(() => null) as { mode?:string;lines?:unknown;promoCode?:string;requestId?:string;shipping?:unknown;promotionClaimId?:string } | null;
  if (!body) return Response.json({error:"订单数据无效"},{status:400});
  const mode = body.mode === "wholesale" ? "wholesale" : "retail";
  const account = mode === "wholesale" ? await getWholesaleAccount(request.headers.get("cookie")) : null;
  const phone = mode === "retail" ? await getRetailPhone(request.headers.get("cookie")) : account?.phone;
  if (!phone) return Response.json({error:"请重新登录后下单"},{status:401});
  if (!/^[0-9a-f-]{36}$/i.test(body.requestId ?? "")) return Response.json({error:"请刷新购物车后重试"},{status:400});
  let lines;
  try { lines=normalizeCart(body.lines); } catch(error) { return Response.json({error:(error as Error).message},{status:400}); }
  if (!lines.length) return Response.json({error:"请选择商品规格后再下单"},{status:400});
  let shipping;
  try { shipping=mode==="wholesale"&&!body.shipping?null:validateShipping(body.shipping); } catch(error) { return Response.json({error:(error as Error).message},{status:400}); }
  await ensureDatabase(); const db=getD1();
  const promo=String(body.promoCode ?? "").trim().toUpperCase().slice(0,64);
  const signature=JSON.stringify({lines:[...lines].sort((a,b)=>`${a.id}:${a.variantKey}`.localeCompare(`${b.id}:${b.variantKey}`)),promo,shipping,coupon:body.promotionClaimId??""});
  const hash=[...new Uint8Array(await crypto.subtle.digest("SHA-256",new TextEncoder().encode(signature)))].map((byte)=>byte.toString(16).padStart(2,"0")).join("");
  const key=`${mode}:${phone}:${body.requestId}`;
  const existing=()=>db.prepare("SELECT order_no AS orderNo,amount,status,checkout_hash AS hash FROM orders WHERE checkout_key=?").bind(key).first<{orderNo:string;amount:number;status:string;hash:string}>();
  const replay=await existing();
  if(replay) return replay.hash===hash ? Response.json({ok:true,orderNo:replay.orderNo,amount:replay.amount,status:replay.status}) : Response.json({error:"购物车已变化，请重新提交"},{status:409});
  const ids=[...new Set(lines.map((line)=>line.id))];
  const result=await db.prepare(`SELECT id,name,length,variants,stock,status,min_level AS minLevel FROM products WHERE id IN (${ids.map(()=>"?").join(",")})`).bind(...ids).all<OptionProduct>();
  let priced;
  try {priced=quoteCart(result.results,lines,account?.level ?? "retail");} catch(error) {return Response.json({error:(error as Error).message},{status:409});}
  const subtotal=Math.round(priced.reduce((sum,line)=>sum+line.price*line.quantity,0)*100)/100;
  const settings=await readStoreSettings();
  let discount=0;
  const claimId=String(body.promotionClaimId??'');
  if(claimId){
    const claim=await db.prepare(`SELECT p.benefit_value AS value,r.min_amount AS minimum FROM promotion_claims c JOIN promotions p ON p.id=c.promotion_id JOIN promotion_rules r ON r.promotion_id=p.id WHERE c.id=? AND c.owner_phone=? AND c.channel=? AND c.status='unused' AND p.status='active' AND p.ends_at>? AND r.channel=?`).bind(claimId,phone,mode,new Date().toISOString(),mode).first<{value:number;minimum:number}>();
    const paid=await db.prepare(`SELECT id FROM orders WHERE customer_phone=? AND ${paidOrderSql()} LIMIT 1`).bind(phone).first();
    if(priced.some(line=>line.unpriced)||!settings.promotionsEnabled||!claim||paid||subtotal<claim.minimum||claim.value>=subtotal)return Response.json({error:'优惠券不符合使用条件，请重新选择'},{status:409});
    discount=claim.value;
  }
  const amount=Math.round((subtotal-discount)*100)/100;
  const count=lines.reduce((sum,line)=>sum+line.quantity,0);
  const profile=await db.prepare("SELECT display_name AS name,store_name AS storeName,sales_person AS salesPerson FROM customer_profiles WHERE phone=?").bind(phone).first<{name:string;storeName:string;salesPerson:string}>();
  const owner=promo?await referralOwner(promo,phone):null;
  if(promo&&!owner)return Response.json({error:'推广码不存在或不可用于本人'},{status:400});
  const now=new Date().toISOString(),orderNo=`LS${Date.now()}${crypto.randomUUID().slice(0,8)}`,commission=settings.commissionEnabled?Math.round(amount*settings.commissionRate)/100:0;
  const commands=[db.prepare(`INSERT INTO orders
    (order_no,channel,customer_phone,customer_name,level,sales_person,status,payment_status,logistics_company,tracking_no,logistics_status,item_count,amount,commission_amount,created_at,checkout_key,checkout_hash,shipping_json,subtotal,discount,promotion_claim_id,stock_reserved,has_unpriced)
    VALUES (?,?,?,?,?,?,'待联系','待线下沟通','','','等待客服或专属销售跟进',?,?,?,?,?,?,?,?,?,?,0,?)`)
    .bind(orderNo,mode,phone,account?.companyName ?? profile?.storeName ?? profile?.name ?? "莱莎会员",account?.level ?? "retail",owner?.salesPerson ?? account?.salesPerson ?? profile?.salesPerson ?? "未分配",count,amount,commission,now,key,hash,JSON.stringify(shipping??{}),subtotal,discount,claimId,priced.some(line=>line.unpriced)?1:0),
    ...priced.map((line)=>db.prepare(`INSERT INTO order_items(order_id,product_id,product_name,unit_price,quantity,variant_key,variant_label)
      VALUES((SELECT id FROM orders WHERE order_no=?),?,?,?,?,?,?)`).bind(orderNo,line.id,line.product.name,line.price,line.quantity,line.variantKey,line.label))];
  if(claimId) commands.push(db.prepare("UPDATE promotion_claims SET status='used',order_id=(SELECT id FROM orders WHERE order_no=?) WHERE id=? AND status='unused'").bind(orderNo,claimId));
  if(promo && settings.commissionEnabled) {
    commands.push(db.prepare("INSERT INTO referrals(code,owner_name,visitor_phone,order_no,amount,commission,status,created_at) VALUES(?,?,?,?,?,?,'待结算',?)").bind(promo,owner!.name,phone,orderNo,amount,commission,now));
  }
  if(shipping)commands.push(db.prepare('INSERT INTO customer_addresses(id,owner_phone,channel,recipient,phone,address,content_key,updated_at) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(owner_phone,channel,content_key) DO UPDATE SET updated_at=excluded.updated_at').bind(crypto.randomUUID(),phone,mode,shipping.recipient,shipping.phone,shipping.address,await addressKey(shipping),now));
  commands.push(db.prepare('DELETE FROM customer_addresses WHERE owner_phone=? AND channel=? AND id NOT IN(SELECT id FROM customer_addresses WHERE owner_phone=? AND channel=? ORDER BY updated_at DESC LIMIT 20)').bind(phone,mode,phone,mode));
  try { await db.batch(commands); }
  catch { const concurrent=await existing(); if(concurrent?.hash===hash) return Response.json({ok:true,orderNo:concurrent.orderNo,amount:concurrent.amount,status:concurrent.status});return Response.json({error:"库存或订单信息已变化，请刷新后重试"},{status:409}); }
  return Response.json({ok:true,orderNo,amount,status:"待联系"},{status:201});
}
