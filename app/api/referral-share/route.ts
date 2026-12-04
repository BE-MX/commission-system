import {ensureDatabase,getD1} from '../../../db/runtime';
import {storeCustomer} from '../../lib/store-customer';
import {paidOrderSql} from '../../lib/operating-checks';
import qrcode from '../../vendor/qrcode-generator/qrcode.mjs';
export async function GET(request:Request){const c=await storeCustomer(request);if(!c)return Response.json({error:'请先登录'},{status:401});await ensureDatabase();const params=new URL(request.url).searchParams;const kind=params.get('kind')??'mine';let code='';
 const p=await getD1().prepare('SELECT referral_code AS code,sales_person AS salesPerson FROM customer_profiles WHERE phone=?').bind(c.phone).first<{code:string;salesPerson:string}>();
 if(kind==='mine'){const eligible=await getD1().prepare(`SELECT id FROM orders WHERE customer_phone=? AND ${paidOrderSql()} LIMIT 1`).bind(c.phone).first();if(!eligible)return Response.json({error:'完成首笔线下购买后开通个人推广'},{status:403});code=p?.code??'';}
 else if(kind==='sales'||kind==='store'){const sales=await getD1().prepare("SELECT promo_code AS promo,store_code AS store FROM sales_people WHERE name=? AND status='active'").bind(p?.salesPerson??'').first<{promo:string;store:string}>();code=(kind==='sales'?sales?.promo:sales?.store)??'';}
 if(!code)return Response.json({error:'尚未配置对应推广身份'},{status:404});
 const url=new URL(`/retail/login?ref=${encodeURIComponent(code.toUpperCase())}`,request.url).href;
 if(params.get('format')==='svg'){const qr=qrcode(0,'M');qr.addData(url);qr.make();return new Response(qr.createSvgTag({cellSize:5,margin:20,scalable:true}),{headers:{'Content-Type':'image/svg+xml','Cache-Control':'private, no-store','Content-Disposition':'inline; filename="leshine-share.svg"'}});}
 return Response.json({code,url},{headers:{'Cache-Control':'no-store'}});
}
