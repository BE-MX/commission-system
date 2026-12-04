import {DatabaseSync} from 'node:sqlite';
import {readFileSync} from 'node:fs';
import {stripTypeScriptTypes} from 'node:module';
import vm from 'node:vm';
import {resolve,dirname} from 'node:path';
export async function storeHarness(){
 const sql=new DatabaseSync(':memory:');
 const source=readFileSync('db/runtime.ts','utf8');
 for(const table of ['products','orders','order_items','customer_profiles','sales_people','referrals','promotions','app_metadata']){
  const match=source.match(new RegExp('CREATE TABLE IF NOT EXISTS '+table+' \\([\\s\\S]*?\\n    \\)'));if(!match)throw new Error(table);sql.exec(match[0]);
 }
 sql.exec(readFileSync('drizzle/0010_loving_selene.sql','utf8'));
 const db={prepare(query){const args=[];const p={bind(...values){args.push(...values);return p;},async first(){return sql.prepare(query).get(...args)??null;},async all(){return {results:sql.prepare(query).all(...args)};},_run(){const st=sql.prepare(query);if(st.columns().length){const results=st.all(...args);return {results,meta:{changes:results.length}};}return {meta:{changes:Number(st.run(...args).changes)}};},async run(){return p._run();}};return p;},async batch(statements){sql.exec('BEGIN');try{const result=statements.map(s=>s._run());sql.exec('COMMIT');return result;}catch(e){sql.exec('ROLLBACK');throw e;}}};
 const state={admin:false,phone:'13900000000',level:'a',media:new Map()};
 const context=vm.createContext({crypto,Response,Request,URL,Headers,TextEncoder,Uint8Array,Array,Set,Math,Date,JSON,Number,String,Boolean,Error,fetch});
 const cache=new Map(),loading=new Map(),evaluating=new Map();
 const stub=(values)=>new vm.SyntheticModule(Object.keys(values),function(){for(const [k,v]of Object.entries(values))this.setExport(k,v);},{context});
 const retail=cookie=>cookie?.includes('retail=')?cookie.match(/retail=(\d+)/)?.[1]??null:null;
 const wholesale=cookie=>cookie?.includes('wholesale=')?{id:1,phone:cookie.match(/wholesale=(\d+)/)?.[1],level:state.level,companyName:'测试门店',salesPerson:'销售甲'}:null;
 async function load(path){const filename=resolve(path);if(loading.has(filename))return loading.get(filename);const work=(async()=>{
  const code=readFileSync(filename,'utf8');const mod=new vm.SourceTextModule(filename.endsWith('.ts')?stripTypeScriptTypes(code):code,{context,identifier:filename});cache.set(filename,mod);
  await mod.link(async(spec,parent)=>{
   if(spec.endsWith('db/runtime'))return stub({getD1:()=>db,ensureDatabase:async()=>{}});
   if(spec.endsWith('/admin-auth'))return stub({requireAdminApi:async()=>state.admin?null:Response.json({error:'未登录'},{status:401})});
   if(spec.endsWith('/retail-session'))return stub({getRetailPhone:async c=>retail(c),retailCookie:()=>'',clearRetailCookie:()=>''});
   if(spec.endsWith('/wholesale-session'))return stub({getWholesaleAccount:async c=>wholesale(c),sessionCookie:()=>'',clearSessionCookie:()=>''});
   if(spec==='cloudflare:workers')return stub({env:{MEDIA_KV:{getWithMetadata:async key=>({value:state.media.get(key)??null,metadata:{contentType:'image/jpeg'}})}}});
   return load(resolve(dirname(parent.identifier),spec+(spec.endsWith('.mjs')?'':'.ts')));
  });return mod;})();loading.set(filename,work);return work;
 }
 async function module(path){const key=resolve(path);if(!evaluating.has(key))evaluating.set(key,(async()=>{const mod=await load(key);if(mod.status!=='evaluated')await mod.evaluate();return mod.namespace;})());return evaluating.get(key);}
 await (await module('app/lib/commerce-db.ts')).ensureCommerceTables();
 const settings={phone:'',wechat:'',enterpriseUrl:'',qrUrl:'',aftersalePolicy:'',commissionEnabled:false,commissionRate:0,promotionsEnabled:false};
 const setSettings=patch=>sql.prepare("INSERT INTO store_settings(key,value) VALUES('commerce',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value").run(JSON.stringify({...settings,...patch}));
 function request(path,body,method='POST',cookie=`retail=${state.phone}`){return new Request('https://shop.test'+path,{method,headers:{'Content-Type':'application/json',cookie},...(body===undefined?{}:{body:JSON.stringify(body)})});}
 const route=async(path,method,req,ctx)=>{const m=await module(path);return m[method](req,ctx);};
 return {sql,db,state,module,request,route,setSettings};
}
export const shipping={recipient:'测试收件人',phone:'13900000000',address:'山东省青岛市测试区测试路1号'};
export const line=(key='cap0-20',quantity=1)=>({id:1,variantKey:key,quantity});
export async function seedProduct(h,{stock=10,length='20厘米',level='retail'}={}){
 const options=await import('../../app/lib/product-options.ts');h.sql.prepare("INSERT INTO products(id,name,length,retail_price,price_a,price_b,min_level,stock,created_at,variants) VALUES(1,'测试款',?,9000,7000,6000,?,?,?,?)").run(length,level,stock,'2026-12-03',JSON.stringify(options.initialVariants(length)));
}
export async function quote(h,lines=[line()],extra={},cookie=`retail=${h.state.phone}`){return h.route('app/api/orders/route.ts','POST',h.request('/api/orders',{mode:'retail',lines,shipping,requestId:crypto.randomUUID(),...extra},'POST',cookie));}
export async function action(h,id,body,cookie=`retail=${h.state.phone}`){return h.route('app/api/orders/[id]/actions/route.ts','POST',h.request(`/api/orders/${id}/actions`,body,'POST',cookie),{params:Promise.resolve({id:String(id)})});}
