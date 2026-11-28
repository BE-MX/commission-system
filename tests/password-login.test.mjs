import test from 'node:test';
import assert from 'node:assert/strict';
import { DatabaseSync } from 'node:sqlite';
import { readFileSync } from 'node:fs';
import { stripTypeScriptTypes } from 'node:module';
import vm from 'node:vm';
import { resolve, dirname } from 'node:path';
import * as passwords from '../app/lib/customer-password.ts';

async function setup(denied=false) {
 const sql=new DatabaseSync(':memory:');
 const runtime=readFileSync(new URL('../db/runtime.ts',import.meta.url),'utf8');
 for(const name of ['customer_credentials','password_attempts','customer_profiles','retail_sessions','wholesale_sessions','retail_access_logs','wholesale_access_logs','wholesale_accounts']) {
  const m=runtime.match(new RegExp('CREATE TABLE IF NOT EXISTS '+name+' \\([\\s\\S]*?\\n    \\)'));
  assert.ok(m,name);sql.exec(m[0]);
 }
 sql.exec('CREATE TABLE orders(id INTEGER PRIMARY KEY,customer_phone TEXT,channel TEXT)');
 const db={prepare(query){const args=[];const p={bind(...values){args.push(...values);return p;},async first(){return sql.prepare(query).get(...args)??null;},async all(){return {results:sql.prepare(query).all(...args)};},_run(){const st=sql.prepare(query);const results=st.columns().length?st.all(...args):undefined;const meta=results?{changes:results.length}: {changes:Number(st.run(...args).changes)};return {meta,results};},async run(){return p._run();}};return p;},async batch(statements){sql.exec('BEGIN');try{const rows=statements.map(s=>s._run());sql.exec('COMMIT');return rows;}catch(e){sql.exec('ROLLBACK');throw e;}}};
 const context=vm.createContext({crypto,TextEncoder,Uint8Array,Response,Request,URL,Date,JSON,Number,String,Boolean,Array,Math,Set});
 const cache=new Map();
 const root=resolve('app');
 function stub(values){return new vm.SyntheticModule(Object.keys(values),function(){for(const [k,v] of Object.entries(values))this.setExport(k,v);},{context});}
 async function load(path){
  const filename=resolve(path);if(cache.has(filename))return cache.get(filename);
  const mod=new vm.SourceTextModule(stripTypeScriptTypes(readFileSync(filename,'utf8')),{context,identifier:filename});cache.set(filename,mod);
  await mod.link(async(spec,ref)=>{
   if(spec.endsWith('db/runtime'))return stub({getD1:()=>db,ensureDatabase:async()=>{}});
   if(spec.endsWith('lib/admin-auth'))return stub({requireAdminApi:async()=>denied?new Response('',{status:401}):null});
   return load(resolve(dirname(ref.identifier),spec+'.ts'));
  });return mod;
 }
 async function module(path){const mod=await load(resolve(root,path));if(mod.status!=='evaluated')await mod.evaluate();return mod.namespace;}
 const service=await module('lib/password-login.ts');
 const request=(body,cookie='',url='https://shop.test/api/retail-auth')=>new Request(url,{method:'POST',headers:{'Content-Type':'application/json',...(cookie?{cookie}:{}),'cf-connecting-ip':'127.0.0.1'},body:JSON.stringify(body)});
 const login=(phone,password,action='login',channel='retail')=>service.passwordLogin(request({phone,password,action}),channel);
 return {sql,service,module,request,login};
}
const phone='13912340001', pass='Testpass123';
test('password hashes use random salts, retain case and reject old demo code',async()=>{
 const a=await passwords.hashPassword(pass),b=await passwords.hashPassword(pass);
 assert.notEqual(a,b);assert.equal(a.includes(pass),false);
 assert.equal(await passwords.verifyPassword(pass,a),true);
 assert.equal(await passwords.verifyPassword(pass.toLowerCase(),a),false);
 assert.equal(await passwords.verifyPassword('6688',a),false);
});
test('new retail registration creates credentials and session, duplicate registration cannot replace password',async()=>{
 const s=await setup();const r=await s.login(phone,pass,'register');assert.equal(r.status,200);
 assert.match(r.headers.get('set-cookie'),/HttpOnly/);
 assert.equal(s.sql.prepare('SELECT COUNT(*) n FROM customer_profiles').get().n,1);
 assert.equal((await s.login(phone,'Otherpass123','register')).status,409);
 assert.equal((await s.login(phone,pass)).status,200);
 assert.equal((await s.login(phone,pass.toLowerCase())).status,401);
});
test('historical customer and order phones cannot be claimed through registration',async()=>{
 const s=await setup();s.sql.exec(`INSERT INTO orders VALUES(1,'${phone}','retail')`);
 assert.equal((await s.login(phone,pass,'register')).status,409);
 assert.equal(s.sql.prepare('SELECT COUNT(*) n FROM customer_credentials').get().n,0);
});
test('demo verification code cannot create a password session',async()=>{
 const s=await setup();const r=await s.service.passwordLogin(s.request({phone,code:'6688'}),'retail');assert.equal(r.status,400);
 assert.equal(s.sql.prepare('SELECT COUNT(*) n FROM retail_sessions').get().n,0);
});
test('rate limits cap requests atomically and reject cross-site requests',async()=>{
 const s=await setup();for(let i=0;i<10;i++)assert.equal((await s.login(phone,pass)).status,401);
 assert.equal((await s.login(phone,pass)).status,429);
 const r=new Request('https://shop.test/api/retail-auth',{method:'POST',headers:{origin:'https://other.test'},body:'{}'});
 assert.equal((await s.service.passwordLogin(r,'retail')).status,403);
});
test('self password change verifies current password and invalidates all retail sessions',async()=>{
 const s=await setup();const r=await s.login(phone,pass,'register');const cookie=r.headers.get('set-cookie').split(';')[0];
 const change=await s.module('api/customer-password/route.ts');
 assert.equal((await change.POST(s.request({mode:'retail',currentPassword:'Wrongpass1',password:'Newpass123'},cookie))).status,401);
 assert.equal((await change.POST(s.request({mode:'retail',currentPassword:pass,password:'Newpass123'},cookie))).status,200);
 assert.equal(s.sql.prepare('SELECT COUNT(*) n FROM retail_sessions').get().n,0);
 assert.equal((await s.login(phone,pass)).status,401);
 assert.equal((await s.login(phone,'Newpass123')).status,200);
});
test('admin password reset requires admin and removes sessions without overwriting customer data',async()=>{
 const s=await setup();await s.login(phone,pass,'register');
 const reset=await s.module('api/customer-password/admin/route.ts');
 assert.equal((await reset.POST(s.request({phone,mode:'retail',password:'Resetpass123'}))).status,200);
 assert.equal(s.sql.prepare('SELECT COUNT(*) n FROM customer_profiles').get().n,1);
 assert.equal(s.sql.prepare('SELECT COUNT(*) n FROM retail_sessions').get().n,0);
 assert.equal((await s.login(phone,'Resetpass123')).status,200);
 const locked=await setup(true);const denied=await locked.module('api/customer-password/admin/route.ts');assert.equal((await denied.POST(locked.request({phone,mode:'retail',password:pass}))).status,401);
});
test('wholesale creation sets manual level and password atomically; self registration is forbidden',async()=>{
 const s=await setup();const route=await s.module('api/wholesale-accounts/route.ts');
 assert.equal((await route.POST(s.request({phone,companyName:'门店',level:'b',password:pass}))).status,201);
 assert.equal((await s.login(phone,pass,'login','wholesale')).status,200);
 const account=await (await s.login(phone,pass,'login','wholesale')).json();assert.equal(account.account.level,'b');assert.equal(account.account.hash,undefined);
 assert.equal((await s.login(phone,pass,'register','wholesale')).status,403);
 assert.equal((await s.login(phone,pass)).status,401);
 s.sql.exec("UPDATE wholesale_accounts SET status='disabled'");assert.equal((await s.login(phone,pass,'login','wholesale')).status,401);
});
test('disabled retail customer cannot log in or use an existing session',async()=>{
 const s=await setup();const r=await s.login(phone,pass,'register');const cookie=r.headers.get('set-cookie').split(';')[0];
 s.sql.exec("UPDATE customer_profiles SET status='disabled'");
 assert.equal((await s.login(phone,pass)).status,401);
 assert.equal(await (await s.module('lib/retail-session.ts')).getRetailPhone(cookie),null);
});

test('password login rejects a different origin and throttles repeated password attempts',async()=>{
 const s=await setup();
 const cross=new Request('https://shop.test/api/retail-auth',{method:'POST',headers:{origin:'https://other.test','Content-Type':'application/json'},body:JSON.stringify({phone,password:pass,action:'register'})});
 assert.equal((await s.service.passwordLogin(cross,'retail')).status,403);
 for(let i=0;i<10;i++)assert.equal((await s.login(phone,pass)).status,401);
 assert.equal((await s.login(phone,pass)).status,429);
 assert.equal(s.sql.prepare('SELECT COUNT(*) n FROM retail_sessions').get().n,0);
});
test('concurrent registration creates one identity and cannot reset the winning password',async()=>{
 const s=await setup();
 const responses=await Promise.all([s.login(phone,pass,'register'),s.login(phone,'Otherpass123','register')]);
 assert.deepEqual(responses.map(r=>r.status).sort(),[200,409]);
 assert.equal(s.sql.prepare('SELECT COUNT(*) n FROM customer_credentials').get().n,1);
 assert.equal(s.sql.prepare('SELECT COUNT(*) n FROM customer_profiles').get().n,1);
 const winner=responses[0].status===200?pass:'Otherpass123';
 assert.equal((await s.login(phone,winner)).status,200);
});
test('migration expires demo sessions once and preserves customer records and new sessions on rerun',()=>{
 const sql=new DatabaseSync(':memory:');
 sql.exec("CREATE TABLE app_metadata(key TEXT PRIMARY KEY,value TEXT); CREATE TABLE retail_sessions(token TEXT); CREATE TABLE wholesale_sessions(token TEXT); CREATE TABLE customer_profiles(id INTEGER); INSERT INTO retail_sessions VALUES('demo'); INSERT INTO wholesale_sessions VALUES('demo'); INSERT INTO customer_profiles VALUES(1)");
 const migration=readFileSync(new URL('../drizzle/0011_sad_tenebrous.sql',import.meta.url),'utf8');sql.exec(migration);
 assert.equal(sql.prepare('SELECT COUNT(*) n FROM retail_sessions').get().n,0);
 assert.equal(sql.prepare('SELECT COUNT(*) n FROM wholesale_sessions').get().n,0);
 assert.equal(sql.prepare('SELECT COUNT(*) n FROM customer_profiles').get().n,1);
 sql.exec("INSERT INTO retail_sessions VALUES('new-password-session')");sql.exec(migration);
 assert.equal(sql.prepare('SELECT COUNT(*) n FROM retail_sessions').get().n,1);
});
