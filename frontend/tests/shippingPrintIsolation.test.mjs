import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import * as Vue from 'vue'
const deferred = () => { let resolve, reject; const promise = new Promise((done, fail) => { resolve = done; reject = fail }); return { promise, resolve, reject } }
const flush = async () => { for(let n=0;n<6;n++) { await Vue.nextTick(); await Promise.resolve() } }
function harness(t) {
 const props = Vue.reactive({visible:true,recordId:17,mode:'outbound'}), auth = Vue.reactive({user:{id:1,permissions:['shipping_inspection:read']}}), calls=[], emits=[]
 const source=readFileSync(new URL('../src/views/shipping/print/ShippingPrintDialog.vue',import.meta.url),'utf8').match(/<script setup>([\s\S]*?)<\/script>/)[1].replace(/^import .*\r?\n/gm,'')
 const scope=Vue.effectScope();t.after(()=>scope.stop())
 const names=['computed','ref','watch','onDeactivated','onUnmounted','useAuthStore','defineProps','defineEmits','getOutboundPrintData']
 const api=scope.run(()=>new Function(...names,`${source}; return {payload,frameRef,loading,loadError,doPrint,close}`)(Vue.computed,Vue.ref,Vue.watch,()=>{},()=>{},()=>auth,()=>props,()=> (...args)=>emits.push(args),(id,config)=>{const request=deferred();calls.push({id,config,...request});return request.promise}))
 return {api,props,auth,calls,emits}
}
const snapshot = label => ({data:{record:{label},items:[]}})

test('late print-data response after object switch cannot replace the new source snapshot',async t=>{
 const h=harness(t)
 h.props.recordId=18;await flush()
 assert.equal(h.calls[0].config.signal.aborted,true)
 h.calls[1].resolve(snapshot('new-local'));await flush()
 h.calls[0].resolve(snapshot('old-legacy'));await flush()
 assert.equal(h.api.payload.value.record.label,'new-local')
})

test('closing or live permission revocation invalidates a pending print and clears private payload',async t=>{
 const h=harness(t);let prints=0
 h.api.frameRef.value={contentWindow:{focus(){},print(){prints++}}}
 h.calls[0].resolve(snapshot('current'));await flush()
 const printing=h.api.doPrint();assert.equal(h.calls.length,2)
 h.auth.user.permissions=[];await flush()
 h.calls[1].resolve(snapshot('current'));await printing
 assert.equal(prints,0)
 assert.equal(h.api.payload.value,null)
 assert.deepEqual(h.emits.at(-1),['update:visible',false])
})

const detail = '订单同步结果待核对，请有订单同步权限的业务员核对原任务。'
const printConflict = () => ({ response: { status: 409, data: { detail } } })

test('opening a blocked outbound preview keeps the server reason visible', async t => {
  const h = harness(t)
  h.calls[0].reject(printConflict())
  await flush()
  assert.equal(h.api.loadError.value, detail)
  assert.equal(h.api.payload.value, null)
  assert.equal(h.calls[0].config.suppressToast, true)
})

test('a 409 on the final preview re-read blocks printing and keeps the actionable reason', async t => {
  const h = harness(t)
  h.api.frameRef.value = { contentWindow: { print: () => assert.fail('outdated outbound printed') } }
  h.calls[0].resolve(snapshot('verified earlier'))
  await flush()
  const printing = h.api.doPrint()
  h.calls[1].reject(printConflict())
  await printing
  assert.equal(h.api.loadError.value, detail)
  assert.equal(h.calls[1].config.suppressToast, true)
})
