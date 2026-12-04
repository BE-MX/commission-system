import {ensureDatabase,getD1} from '../../../db/runtime';
import {storeCustomer} from '../../lib/store-customer';
import {requireAdminApi} from '../../lib/admin-auth';
import {checkOrigin} from '../../lib/password-login';
export async function GET(request:Request){await ensureDatabase();const admin=new URL(request.url).searchParams.get('admin')==='1'&&!(await requireAdminApi());const c=admin?null:await storeCustomer(request);if(!admin&&!c)return Response.json({error:'请先登录'},{status:401});const q=getD1().prepare(`SELECT a.*,o.order_no AS orderNo FROM aftersales a JOIN orders o ON o.id=a.order_id ${admin?'':'WHERE a.owner_phone=? AND a.channel=?'} ORDER BY a.created_at DESC LIMIT 200`);return Response.json({requests:(await (admin?q:q.bind(c!.phone,c!.mode)).all()).results});}
export async function POST(request:Request){
 if(!checkOrigin(request))return Response.json({error:'请求来源无效'},{status:403});const c=await storeCustomer(request);if(!c)return Response.json({error:'请先登录'},{status:401});await ensureDatabase();
 const b=await request.json().catch(()=>null) as {orderId?:number;kind?:string;reason?:string}|null;
 if(!b||!Number.isSafeInteger(b.orderId)||!['退货','换货','取消已付款订单'].includes(b.kind??'')||typeof b.reason!=='string'||b.reason.trim().length<5||b.reason.length>1000)return Response.json({error:'请选择售后类型并填写5至1000字原因'},{status:400});
 const o=await getD1().prepare('SELECT id,status FROM orders WHERE id=? AND customer_phone=? AND channel=?').bind(b.orderId,c.phone,c.mode).first<{id:number;status:string}>();if(!o)return Response.json({error:'订单不存在'},{status:404});if(['已取消','已退款','已关闭'].includes(o.status))return Response.json({error:'该订单已关闭'},{status:409});
 const now=new Date().toISOString();try{await getD1().prepare("INSERT INTO aftersales(id,order_id,owner_phone,channel,kind,reason,status,created_at,updated_at) VALUES(?,?,?,?,?,?,'待处理',?,?)").bind(crypto.randomUUID(),o.id,c.phone,c.mode,b.kind,b.reason.trim(),now,now).run();}catch{return Response.json({error:'该订单已有待处理售后，请勿重复申请'},{status:409});}return Response.json({ok:true},{status:201});
}
export async function PUT(request:Request){
 if(!checkOrigin(request))return Response.json({error:'请求来源无效'},{status:403});await ensureDatabase();const b=await request.json().catch(()=>null) as {id?:string;status?:string;reply?:string;tracking?:string;restock?:boolean}|null;if(!b)return Response.json({error:'请求无效'},{status:400});
 const admin=!(await requireAdminApi());const c=admin?null:await storeCustomer(request);if(!admin&&!c)return Response.json({error:'请先登录'},{status:401});
 const row=await getD1().prepare('SELECT * FROM aftersales WHERE id=?').bind(b.id??'').first<{order_id:number;owner_phone:string;channel:string;status:string;kind:string}>();if(!row||(!admin&&(row.owner_phone!==c?.phone||row.channel!==c?.mode)))return Response.json({error:'售后不存在'},{status:404});
 if(!admin){if(row.status!=='待寄回'||!/^SF\d{10,20}$/.test(b.tracking??''))return Response.json({error:'请在同意退换后填写顺丰退回单号'},{status:400});await getD1().prepare("UPDATE aftersales SET return_tracking=?,status='待收货',updated_at=? WHERE id=? AND status='待寄回'").bind(b.tracking,new Date().toISOString(),b.id).run();return Response.json({ok:true});}
 const transitions:Record<string,string[]>={'待处理':['待寄回','已拒绝','处理中'],'待寄回':['待收货','已关闭'],'待收货':['处理中','已完成'],'处理中':['待寄回','已完成','已关闭']};
 if(!(transitions[row.status]??[]).includes(b.status??'')||!b.reply?.trim()||b.reply.length>1000)return Response.json({error:'请选择有效处理状态并填写处理说明'},{status:400});
 if(b.restock&&(b.status!=='已完成'||row.status!=='待收货'||row.kind!=='退货'))return Response.json({error:'仅退货已收回并完成处理时可恢复库存'},{status:400});
 const updates=[getD1().prepare('UPDATE aftersales SET status=?,reply=?,updated_at=? WHERE id=? AND status=?').bind(b.status,b.reply.trim(),new Date().toISOString(),b.id,row.status)];
 if(b.restock)updates.push(getD1().prepare("UPDATE orders SET inventory_released=1 WHERE id=? AND inventory_released=0 AND EXISTS(SELECT 1 FROM aftersales WHERE id=? AND status='已完成')").bind(row.order_id,b.id));
 await getD1().batch(updates);return Response.json({ok:true,note:'已记录售后处理，不表示支付平台已退款'});
}
