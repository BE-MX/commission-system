import {ensureDatabase,getD1} from '../../../db/runtime';
import {storeCustomer} from '../../lib/store-customer';
import {requireAdminApi} from '../../lib/admin-auth';
import {checkOrigin} from '../../lib/password-login';
import {canReadMaterial,catalogMaterials,type Material} from '../../lib/material-access';
export async function GET(request:Request){
 await ensureDatabase();const params=new URL(request.url).searchParams,admin=params.get('admin')==='1'&&!(await requireAdminApi()),c=await storeCustomer(request);
 if(!c&&!admin)return Response.json({error:'请先登录'},{status:401});
 const id=params.get('download');if(id){const a=id.startsWith('catalog-')?(await catalogMaterials()).find(a=>a.id===id):await getD1().prepare('SELECT * FROM material_assets WHERE id=?').bind(id).first<Material>();if(!a||(!admin&&!await canReadMaterial(a,c)))return Response.json({error:'素材不存在或当前账号无下载权限'},{status:404});
  if(a.kind==='话术')return new Response(a.content,{headers:{'Content-Type':'text/plain; charset=utf-8','Content-Disposition':`attachment; filename*=UTF-8''${encodeURIComponent(a.title+'.txt')}`,'Cache-Control':'private, no-store'}});
  if(!a.url.startsWith('/api/media/')&&!a.url.startsWith('/products/'))return Response.json({error:'素材文件无效'},{status:400});
  const response=await fetch(new URL(a.url,request.url),{headers:{cookie:request.headers.get('cookie')??''}});if(!response.ok)return Response.json({error:'素材文件暂时无法读取'},{status:502});const headers=new Headers(response.headers);headers.set('Cache-Control','private, no-store');headers.set('Content-Disposition',`attachment; filename*=UTF-8''${encodeURIComponent(a.title+(a.url.match(/\.[a-z0-9]+$/i)?.[0]??''))}`);return new Response(response.body,{headers});
 }
 const rows=await getD1().prepare(`SELECT * FROM material_assets ${admin?'':"WHERE status='active'"} ORDER BY created_at DESC`).all<Material>();
 if(!admin)rows.results.push(...await catalogMaterials());
 const visible:Material[]=[];for(const a of rows.results){if(admin||!a.product_id||await canReadMaterial({...a,access:"members"},c))visible.push(a);}
 const assets=await Promise.all(visible.map(async (a:Material)=>admin?{...a,allowed:true}:{id:a.id,product_id:a.product_id,kind:a.kind,title:a.title,allowed:await canReadMaterial(a,c),min_level:a.min_level,access:a.access}));
 return Response.json({assets},{headers:{'Cache-Control':'no-store'}});
}
export async function POST(request:Request){const denied=await requireAdminApi();if(denied)return denied;if(!checkOrigin(request))return Response.json({error:'请求来源无效'},{status:403});await ensureDatabase();const b=await request.json().catch(()=>null) as Partial<Material>|null;
 if(!b||!b.title?.trim()||b.title.length>100||!['实拍','海报','视频','话术'].includes(b.kind??'')||!['retail','a','b'].includes(b.min_level??'')||!['public','members','purchased'].includes(b.access??''))return Response.json({error:'请填写标题、类型和访问范围'},{status:400});
 if(b.kind==='话术'?(!b.content?.trim()||b.content.length>20000):!/^\/(api\/media|products)\/[a-zA-Z0-9/_.-]+$/.test(b.url??''))return Response.json({error:'请上传素材文件或填写话术'},{status:400});
 if(b.access==='purchased'&&!b.product_id)return Response.json({error:'购买后解锁的素材必须关联产品'},{status:400});
 if(b.product_id&&!await getD1().prepare('SELECT id FROM products WHERE id=?').bind(b.product_id).first())return Response.json({error:'关联产品不存在'},{status:400});
 await getD1().prepare("INSERT INTO material_assets(id,product_id,kind,title,url,content,min_level,access,status,created_at) VALUES(?,?,?,?,?,?,?,?,'active',?)").bind(crypto.randomUUID(),b.product_id??null,b.kind,b.title.trim(),b.url??'',b.content??'',b.min_level,b.access,new Date().toISOString()).run();return Response.json({ok:true},{status:201});
}
export async function PUT(request:Request){const denied=await requireAdminApi();if(denied)return denied;if(!checkOrigin(request))return Response.json({error:'请求来源无效'},{status:403});await ensureDatabase();const b=await request.json().catch(()=>null) as {id?:string;active?:boolean}|null;if(!b||typeof b.id!=='string'||typeof b.active!=='boolean')return Response.json({error:'请求无效'},{status:400});await getD1().prepare('UPDATE material_assets SET status=? WHERE id=?').bind(b.active?'active':'draft',b.id).run();return Response.json({ok:true});}
