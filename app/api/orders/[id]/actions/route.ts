import {validateShipping} from "../../../../lib/shipping-address";
import {readStoreSettings} from "../../../../lib/store-settings";
import {ensureDatabase,getD1} from '../../../../../db/runtime';
import {storeCustomer} from '../../../../lib/store-customer';
import {checkOrigin} from '../../../../lib/password-login';
import {requireAdminApi} from '../../../../lib/admin-auth';
export async function POST(request:Request,context:{params:Promise<{id:string}>}){
 if(!checkOrigin(request))return Response.json({error:'请求来源无效'},{status:403});
 const c=await storeCustomer(request),admin=!(await requireAdminApi());
 if(!c&&!admin)return Response.json({error:'请先登录'},{status:401});
 await ensureDatabase();const {id}=await context.params;
 const row=await getD1().prepare('SELECT id,customer_phone AS phone,channel,status,payment_status AS payment,tracking_no AS tracking FROM orders WHERE id=?').bind(Number(id)).first<{id:number;phone:string;channel:string;status:string;payment:string;tracking:string}>();
 if(!row||(!admin&&(row.phone!==c?.phone||row.channel!==c?.mode)))return Response.json({error:'订单不存在'},{status:404});
 const body=await request.json().catch(()=>null) as {action?:string;amount?:number;shipping?:unknown;received?:boolean;reference?:string}|null;
 if(body?.action==='record_refund'){
  if(!admin)return Response.json({error:'仅工作人员可登记'},{status:403});
  if(!body.reference?.trim()||body.reference.length>200)return Response.json({error:'请填写已实际完成的线下全额退款凭据编号'},{status:400});
  try{const results=await getD1().batch([
   getD1().prepare("INSERT INTO order_refunds(order_id,reference,amount,created_at) SELECT o.id,?,o.amount,? FROM orders o WHERE o.id=? AND o.payment_status IN ('已支付','已线下收款') AND EXISTS(SELECT 1 FROM aftersales a WHERE a.order_id=o.id AND a.status='已完成' AND a.kind IN ('退货','取消已付款订单'))").bind(body.reference.trim(),new Date().toISOString(),row.id),
   getD1().prepare("UPDATE orders SET payment_status='已线下退款',status='已退款',inventory_released=CASE WHEN tracking_no='' THEN 1 ELSE inventory_released END WHERE id=? AND EXISTS(SELECT 1 FROM order_refunds WHERE order_id=orders.id)").bind(row.id),
   getD1().prepare("UPDATE referrals SET status=CASE WHEN status='已结算' THEN '退款佣金待追回' ELSE '已取消' END WHERE order_no=(SELECT order_no FROM orders WHERE id=? AND payment_status='已线下退款')").bind(row.id)
  ]);return results[0].meta.changes?Response.json({ok:true,note:'已登记实际线下全额退款，不执行转账'}):Response.json({error:'请先完成整单退货售后并核实实际退款'},{status:409});}catch{return Response.json({error:'退款记录已存在或资料已变化，请核对'},{status:409});}
 }
 if(body?.action==='record_receipt'){
  if(!admin)return Response.json({error:'仅工作人员可登记'},{status:403});
  if(!body.reference?.trim()||body.reference.length>200)return Response.json({error:'请填写实际线下到账凭据编号'},{status:400});
  try{const results=await getD1().batch([
    getD1().prepare("INSERT INTO order_receipts(order_id,reference,amount,created_at) SELECT id,?,amount,? FROM orders WHERE id=? AND stock_reserved=1 AND payment_status='待线下结算' AND status NOT IN ('已取消','已关闭','已退款')").bind(body.reference.trim(),new Date().toISOString(),row.id),
    getD1().prepare("UPDATE orders SET payment_status='已线下收款' WHERE id=? AND EXISTS(SELECT 1 FROM order_receipts WHERE order_id=orders.id)").bind(row.id)
  ]);return results[0].meta.changes?Response.json({ok:true}):Response.json({error:'订单状态不支持登记或已登记'},{status:409});}catch{return Response.json({error:'到账记录已存在，请核对'},{status:409});}
 }
 if(body?.action==='confirm'){
  if(!admin)return Response.json({error:'仅工作人员可确认线下成交'},{status:403});
  if(body.received&&(!body.reference?.trim()||body.reference.length>200))return Response.json({error:'勾选已到账时，请填写线下到账凭据编号'},{status:400});
  if(!Number.isFinite(body.amount)||body.amount!<=0||Math.abs(Math.round(body.amount!*100)-body.amount!*100)>0.000001)return Response.json({error:'请填写双方线下确认的成交金额，最多两位小数'},{status:400});
  let shipping;try{shipping=validateShipping(body.shipping);}catch(e){return Response.json({error:(e as Error).message},{status:400});}
  const settings=await readStoreSettings();
  try{const changes=[getD1().prepare("UPDATE orders SET stock_reserved=1,status='待发货',payment_status=?,amount=?,commission_amount=?,has_unpriced=0,shipping_json=?,logistics_status='线下成交已确认，等待仓库发货' WHERE id=? AND status='待联系' AND stock_reserved=0 AND inventory_released=0").bind(body.received?'已线下收款':'待线下结算',body.amount,settings.commissionEnabled?Math.round(body.amount!*settings.commissionRate)/100:0,JSON.stringify(shipping),row.id),
   getD1().prepare("UPDATE referrals SET amount=(SELECT amount FROM orders WHERE id=?),commission=(SELECT commission_amount FROM orders WHERE id=?) WHERE order_no=(SELECT order_no FROM orders WHERE id=? AND status='待发货') AND status='待结算'").bind(row.id,row.id,row.id)];
   if(body.received)changes.push(getD1().prepare("INSERT OR IGNORE INTO order_receipts(order_id,reference,amount,created_at) SELECT id,?,amount,? FROM orders WHERE id=? AND payment_status='已线下收款'").bind(body.reference!.trim(),new Date().toISOString(),row.id));
   const result=await getD1().batch(changes);return result[0].meta.changes?Response.json({ok:true}):Response.json({error:'选款单状态已改变，请刷新'},{status:409});}catch{return Response.json({error:'订单状态或实际库存已改变，请先与客户核对选款'},{status:409});}

 }
 if(body?.action!=='cancel')return Response.json({error:'操作无效'},{status:400});
 if(row.status==='已取消')return Response.json({ok:true});
 const result=await getD1().batch([
  getD1().prepare(`UPDATE orders SET status='已取消',inventory_released=1,logistics_status='订单已取消' WHERE id=? AND status IN ('待联系','待发货') AND tracking_no='' AND payment_status IN ('待线下沟通','待线下结算','待确认付款','待付款','未付款') AND inventory_released=0`).bind(row.id),
  getD1().prepare(`UPDATE promotion_claims SET status='unused',order_id=NULL WHERE order_id=? AND EXISTS(SELECT 1 FROM orders WHERE id=? AND status='已取消')`).bind(row.id,row.id),
  getD1().prepare(`UPDATE referrals SET status='已取消' WHERE order_no=(SELECT order_no FROM orders WHERE id=? AND status='已取消')`).bind(row.id),
 ]);
 return result[0].meta.changes?Response.json({ok:true}):Response.json({error:'订单已付款或已发货，请联系客服申请售后'},{status:409});
}
