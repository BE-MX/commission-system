import { ensureDatabase,getD1 } from '../../../db/runtime';
import { storeCustomer } from '../../lib/store-customer';
import { checkOrigin } from '../../lib/password-login';
import { validateShipping,addressKey } from '../../lib/shipping-address';
export async function GET(request:Request){
 const c=await storeCustomer(request);if(!c)return Response.json({error:'请先登录'},{status:401});await ensureDatabase();
 const rows=await getD1().prepare('SELECT id,recipient,phone,address FROM customer_addresses WHERE owner_phone=? AND channel=? ORDER BY updated_at DESC LIMIT 20').bind(c.phone,c.mode).all();
 return Response.json({addresses:rows.results},{headers:{'Cache-Control':'no-store'}});
}
export async function POST(request:Request){
 if(!checkOrigin(request))return Response.json({error:'请求来源无效'},{status:403});
 const c=await storeCustomer(request);if(!c)return Response.json({error:'请先登录'},{status:401});await ensureDatabase();
 let shipping;try{shipping=validateShipping(await request.json());}catch(e){return Response.json({error:(e as Error).message},{status:400});}
 const id=crypto.randomUUID(),key=await addressKey(shipping);
 const count=await getD1().prepare('SELECT COUNT(*) AS n FROM customer_addresses WHERE owner_phone=? AND channel=?').bind(c.phone,c.mode).first<{n:number}>();
 const existing=await getD1().prepare('SELECT id FROM customer_addresses WHERE owner_phone=? AND channel=? AND content_key=?').bind(c.phone,c.mode,key).first();
 if((count?.n??0)>=20&&!existing)return Response.json({error:'最多保存20个地址，请先删除不用的地址'},{status:409});
 await getD1().prepare('INSERT INTO customer_addresses(id,owner_phone,channel,recipient,phone,address,content_key,updated_at) VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(owner_phone,channel,content_key) DO UPDATE SET updated_at=excluded.updated_at').bind(id,c.phone,c.mode,shipping.recipient,shipping.phone,shipping.address,key,new Date().toISOString()).run();
 return Response.json({ok:true});
}
export async function DELETE(request:Request){
 if(!checkOrigin(request))return Response.json({error:'请求来源无效'},{status:403});const c=await storeCustomer(request);if(!c)return Response.json({error:'请先登录'},{status:401});await ensureDatabase();
 const id=new URL(request.url).searchParams.get('id')??'';
 await getD1().prepare('DELETE FROM customer_addresses WHERE id=? AND owner_phone=? AND channel=?').bind(id,c.phone,c.mode).run();return Response.json({ok:true});
}
