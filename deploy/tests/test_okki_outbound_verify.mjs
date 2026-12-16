import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import {buildPayload, regenerationDirectory, createOne} from '../okki_outbound_creator.mjs';
import {verifyIdle, retryableTimeout} from '../okki_outbound_poller.js';

const order = {order_id:123, company_id:2, handler:[9], create_time:'2026-12-12 09:00:00',
  product_list:[{product_id:4, sku_id:5, unique_id:6, count:2, unit_price:10}]};
const payload = buildPayload(order,'INV','a b');
const intent = {order_id:'123', started_at:'2026-12-12 09:01:00', payload};
function fixture(t, regen=false) {
  const root = fs.mkdtempSync(path.join(os.tmpdir(),'verify-'));
  t.after(()=>fs.rmSync(root,{recursive:true,force:true}));
  const directory = regen ? regenerationDirectory(root,42) : root;
  const file = path.join(directory,'logs','ark-outbound-intents','123.json');
  fs.mkdirSync(path.dirname(file),{recursive:true});
  fs.writeFileSync(file,JSON.stringify(intent));
  const task = {id:7,invoice_id:8,order_id:'123',attempts:3,reason:'See last_error',last_error:'exit=3',
    sync_id:42,processed_at:'2026-12-12 09:02:00',synced_at:'2026-12-12 09:00:00',invoice_no:'INV',remark:'a b',status:'uncertain'};
  const detail = {outbound_invoice_id:88,serial_id:'INV',company_info:{id:2},invoice_warehouse_info:{id:8193514242746},
    status:1,remark:'a b',record_list:structuredClone(payload.record_list)};
  const calls=[], sqls=[];
  const api=async(route,body)=>{
    calls.push(route);
    assert.equal(body,undefined);
    if(route.includes('/order/info'))return order;
    if(route.includes('/list?'))return {list:[{outbound_invoice_id:88}],count:1};
    return detail;
  };
  const conn={async query(sql,args=[]){
    sqls.push(sql);
    assert.equal(sql.split('?').length-1,args.length);
    if(sql.includes('auth_barriers')||sql.includes('SELECT id,scope'))return [[]];
    if(sql.includes('FROM ark_okki_outbound_tasks t'))return [[{...task}]];
    if(sql.includes('FROM ark_invoices WHERE'))return [[{id:8}]];
    if(sql.includes('UPDATE ark_okki_outbound_tasks')){
      if(sql.includes("SET status='done'"))return [{affectedRows:task.status==='uncertain'?1:0}];
      task.last_error=args[0];
    }
    return [{affectedRows:1}];
  }};
  return {root,directory,file,task,detail,api,calls,sqls,conn};
}
test('idle read verifies legacy regeneration, commits association and completion together',async t=>{
  const f=fixture(t,true);
  assert.equal(await verifyIdle(f.conn,f.root,f.api),true);
  assert.match(f.sqls.join(' '),/START TRANSACTION.*FOR UPDATE.*outbound-stock-native.*COMMIT/s);
  assert.ok(f.calls.every(route=>!route.includes('push')));
});

import {runCreateOutbound} from '../okki_outbound_poller.js';

for (const [field,value] of Object.entries({company_info:{id:3},invoice_warehouse_info:{id:9},status:2,
  serial_id:'DIFFERENT',remark:'a  b',record_list:[],removed:1,outbound_invoice_id:90})) {
  test('refuses differing '+field,async t=>{
    const f=fixture(t);
    f.detail[field]=value;
    assert.equal(await verifyIdle(f.conn,f.root,f.api),false);
    assert.ok(!f.sqls.some(sql=>sql.includes('outbound-stock-native')));
  });
}
for (const [field,value] of Object.entries({order_record_id:7,product_id:8,sku_id:9,order_id:7,
  outbound_count:1,sale_price:'10.00000000000000001',remove:1})) {
  test('refuses differing line '+field,async t=>{
    const f=fixture(t);
    f.detail.record_list[0][field]=value;
    assert.equal(await verifyIdle(f.conn,f.root,f.api),false);
  });
}
test('read failure, two active documents, incomplete pagination, changed order and list drift never close',async t=>{
  for (const problem of ['read','multiple','short','order','list','serial']) {
    const f=fixture(t);
    let pages=0;
    const api=async route=>{
      if(problem==='read')throw Error('offline');
      if(route.includes('/list?')){
        pages++;
        if(problem==='multiple')return {count:2,list:[{outbound_invoice_id:88},{outbound_invoice_id:89}]};
        if(problem==='short')return {count:2,list:[]};
        if(problem==='list'&&pages>1)return {count:1,list:[{outbound_invoice_id:89}]};
      }
      if(route.endsWith('=89'))return {...f.detail,outbound_invoice_id:89};
      if(problem==='order'&&pages&&route.includes('order/info'))return {...order,company_id:3};
      if(problem==='serial'&&route.includes('serial_id='))return null;
      return f.api(route);
    };
    assert.equal(await verifyIdle(f.conn,f.root,api),false,problem);
    assert.ok(!f.sqls.includes('COMMIT'));
  }
});
test('no legacy intent remains untouched, invalid or mismatched evidence never triggers remote reads',async t=>{
  for (const problem of ['missing','broken','sync','old','generation','rejected','gap']){
    const f=fixture(t);
    if(problem==='missing')fs.unlinkSync(f.file);
    if(problem==='broken')fs.writeFileSync(f.file,'{');
    if(problem==='sync')fs.writeFileSync(f.file,JSON.stringify({...intent,sync_log_id:'43'}));
    if(problem==='old')f.task.synced_at=intent.started_at;
    if(problem==='generation')f.task.reason='regenerate:41 See last_error';
    if(problem==='rejected')fs.writeFileSync(f.file,JSON.stringify({...intent,outcome:'stock_rejected'}));
    if(problem==='gap')fs.writeFileSync(f.file+'.retry-2',JSON.stringify(intent));
    assert.equal(await verifyIdle(f.conn,f.root,f.api),false,problem);
    assert.equal(f.calls.length,0);
    if(problem==='missing')assert.equal(f.task.last_error,'exit=3');
  }
});
test('current generation retry uses last intent, retains generation and intent hash in audit',async t=>{
  const f=fixture(t,true);
  f.task.reason='regenerate:42 See last_error';
  fs.writeFileSync(f.file,JSON.stringify({...intent,outcome:'stock_rejected'}));
  fs.writeFileSync(f.file+'.retry-1',JSON.stringify({...intent,sync_log_id:'42'}));
  const query=f.conn.query;
  f.conn.query=async(sql,args)=>{
    if(sql.includes("SET status='done'"))assert.match(args[0],/sync=42 outbound=88 check=1 intent_sha256=[a-f0-9]{64}/);
    return query(sql,args);
  };
  assert.equal(await verifyIdle(f.conn,f.root,f.api),true);
});
test('changed ownership, attempt, invoice, evidence or generation during reads abort the transaction',async t=>{
  for (const field of ['status','attempts','remark','sync_id','last_error','file']){
    const f=fixture(t);
    assert.equal(await verifyIdle(f.conn,f.root,async route=>{
      if(field==='file')fs.writeFileSync(f.file,JSON.stringify({...intent,sync_log_id:'42'}));
      else f.task[field]='changed';
      return f.api(route);
    }),false,field);
    assert.equal(f.sqls.at(-1),'ROLLBACK');
    assert.ok(!f.sqls.some(sql=>sql.includes('outbound-stock-native')));
  }
});
test('native fact failure rolls completion back and mode gate rejects even first read',async t=>{
  const f=fixture(t);
  const query=f.conn.query;
  f.conn.query=async(sql,args)=>{
    if(sql.includes('outbound-stock-native'))throw Error('insert failed');
    return query(sql,args);
  };
  await assert.rejects(verifyIdle(f.conn,f.root,f.api),/insert failed/);
  assert.equal(f.sqls.at(-1),'ROLLBACK');
  f.conn.query=async()=>[[{code:'outbound-worker-v1',version:1}]];
  await assert.rejects(verifyIdle(f.conn,f.root,f.api),/legacy/);
});
test('budget is reserved before I/O and survives restart without changing creation attempts',async t=>{
  const f=fixture(t);
  let reads=0;
  for(let attempt=1;attempt<=4;attempt++){
    const {verifyIdle:restarted}=await import('../okki_outbound_poller.js?restart='+attempt);
    await restarted(f.conn,f.root,async()=>{
      reads++;
      assert.equal(JSON.parse(f.task.last_error).auto_checks,attempt);
      throw Error('interrupted');
    });
  }
  assert.equal(reads,3);
  assert.equal(f.task.attempts,3);
  assert.equal(JSON.parse(f.task.last_error).error,'exit=3');
  assert.match(f.sqls.join(' '),/INTERVAL 15 MINUTE/);
});
test('only confirmed preflight before inventory and absence of durable evidence allow timeout retry',async t=>{
  const f=fixture(t);
  fs.unlinkSync(f.file);
  let vacant=false;
  const api=async route=>{
    if(route.includes('order/info'))return order;
    if(route.includes('list?'))return {count:0,list:[]};
    if(route.includes('serial_id='))return null;
    throw Error('unexpected route');
  };
  const result=await createOne('123',{directory:f.root,api,invoiceNo:'INV',onVacant:()=>{vacant=true;},
    reservations:async()=>{assert.equal(vacant,true);throw Error('inventory stalled');}});
  assert.equal(result.outcome,'waiting_stock');
  const proof={vacant,timedOut:true};
  assert.equal(retryableTimeout(f.task,f.root,proof),true);
  assert.equal(retryableTimeout(f.task,f.root,{vacant:false,timedOut:true}),false);
  assert.equal(retryableTimeout(f.task,f.root,{vacant,timedOut:false}),false);
  fs.writeFileSync(path.join(f.root,'logs','created-outbound.jsonl'),JSON.stringify({order_id:'123'}));
  assert.equal(retryableTimeout(f.task,f.root,proof),false);
});
test('occupied serial or existing outbound cannot certify vacancy',async t=>{
  for(const existing of [true,false]){
    const f=fixture(t);
    fs.unlinkSync(f.file);
    let marked=false;
    await createOne('123',{directory:f.root,invoiceNo:'INV',dryRun:true,onVacant:()=>{marked=true;},
      api:async route=>{
        if(existing)return f.api(route);
        if(route.includes('order/info'))return order;
        if(route.includes('list?'))return {count:0,list:[]};
        if(route.includes('%5B'))return null;
        return {...f.detail,record_list:[{order_id:999}]};
      }});
    assert.equal(marked,false);
  }
});
test('SIGKILL either side of durable intent and stale running restart',async t=>{
  for(const submitted of [false,true]){
    const f=fixture(t);
    fs.unlinkSync(f.file);
    fs.writeFileSync(path.join(f.root,'okki_outbound_creator.mjs'),`
      import fs from 'node:fs';
      process.send({vacant:'123'});
      if (${submitted}) fs.writeFileSync(${JSON.stringify(f.file)},${JSON.stringify(JSON.stringify(intent))});
      setInterval(()=>{},1000);`);
    const settings={scriptDir:f.root,timeoutMs:800};
    const killed=await runCreateOutbound(f.task,null,1,settings);
    assert.equal(killed.timedOut,true);
    assert.equal(retryableTimeout(f.task,f.root,killed),!submitted);
    if(submitted){
      const restart=await runCreateOutbound({...f.task,priorStatus:'running'},null,1,settings);
      assert.equal(restart.code,3);
      assert.equal(await verifyIdle(f.conn,f.root,f.api),true);
    }
  }
});

test('normal work takes priority over verification for the entire round',async t=>{
  const f=fixture(t);
  fs.writeFileSync(path.join(f.root,'okki_outbound_creator.mjs'),
    "console.log('ARK_OUTBOUND_RESULT='+JSON.stringify({outcome:'waiting_stock',order_id:'123',reason:'stock'}))");
  const before=process.env.OUTBOUND_SCRIPT_DIR;
  process.env.OUTBOUND_SCRIPT_DIR=f.root;
  let runOnce;
  try { ({runOnce}=await import('../okki_outbound_poller.js?priority')); }
  finally {
    if(before===undefined)delete process.env.OUTBOUND_SCRIPT_DIR;
    else process.env.OUTBOUND_SCRIPT_DIR=before;
  }
  let claimed=false, finished=false;
  const conn={async query(sql,args){
    if(sql.includes('FROM ark_okki_outbound_tasks t'))assert.fail('must not start idle scan');
    if(sql.includes('SELECT id, invoice_id, order_id')){
      if(claimed)return [[]];
      claimed=true;
      return [[{...f.task,status:'pending'}]];
    }
    if(sql.includes('FROM ark_invoices WHERE id=? FOR UPDATE'))return [[{sync_status:'synced',status:'open'}]];
    if(sql.includes('SELECT MAX(id) AS id')||sql.includes('CONNECTION_ID'))return [[{id:42}]];
    if(sql.includes('SET status=?, reason=?'))finished=args[0]==='waiting_stock';
    if(sql.includes('UPDATE'))return [{affectedRows:1}];
    return [[]];
  }};
  assert.deepEqual(await runOnce(conn),{ok:1,failed:0});
  assert.ok(finished);
});
test('oversized active list is deferred before loading details',async t=>{
  const f=fixture(t);
  let reads=0;
  assert.equal(await verifyIdle(f.conn,f.root,async route=>{
    reads++;
    if(route.includes('/list?'))return {count:121,list:[{outbound_invoice_id:88}]};
    return f.api(route);
  }),false);
  assert.equal(reads,2);
});
test('managed intent pins the sync and business snapshot across restart',async t=>{
  const f=fixture(t);
  fs.unlinkSync(f.file);
  await assert.rejects(createOne('123',{directory:f.root,invoiceNo:'INV',invoiceRemark:'a b',syncLogId:'42',
    api:async route=>{
      if(route.includes('order/info'))return order;
      if(route.includes('/list?'))return {count:0,list:[]};
      if(route.includes('serial_id='))return null;
      throw Error('POST response lost');
    }}),/response lost/);
  const saved=JSON.parse(fs.readFileSync(f.file));
  assert.equal(saved.sync_log_id,'42');
  assert.match(saved.order_digest,/^[a-f0-9]{64}$/);
  f.task.processed_at=saved.started_at;
  assert.equal(await verifyIdle(f.conn,f.root,async route=>route.includes('order/info')?
    {...order,currency:'EUR'}:f.api(route)),false);
  assert.equal(await verifyIdle(f.conn,f.root,f.api),true);
});
