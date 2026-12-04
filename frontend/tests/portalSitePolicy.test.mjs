import test from 'node:test'
import assert from 'node:assert/strict'
import { normalizeInstagramInput, normalizeWhatsappInput, sitePolicyPayload } from '../src/views/portal/sitePolicy.mjs'
const form = () => ({ name: ' LeShine ', reason: ' Approved ', status: 'enabled', quote_valid_minutes: 15, proposal_hours: '24, 48', payment_terms: [{ code: 'prepaid', display_text: 'Payment before shipment', deposit_percent: '100.00' }], default_payment_term_code: 'prepaid', origin: 'not writable', currency: 'EUR' })
test('payload whitelists policy and preserves decimal strings', () => {
  const result=sitePolicyPayload(form())
  assert.deepEqual(Object.keys(result).sort(), ['name','policy','reason','status'])
  assert.equal(result.name,'LeShine'); assert.equal(result.policy.payment_terms[0].deposit_percent,'100.00')
  assert.deepEqual(result.policy.proposal_valid_hours,[24,48])
})
test('enabled site requires explicit approved terms and default', () => {
  for (const change of [{payment_terms:[],default_payment_term_code:null},{default_payment_term_code:'missing'},{default_payment_term_code:null}]) assert.throws(()=>sitePolicyPayload({...form(),...change}))
  assert.equal(sitePolicyPayload({...form(),status:'disabled',payment_terms:[],default_payment_term_code:null}).policy.payment_terms.length,0)
})
test('invalid duplicate ranges and monetary percentages rejected', () => {
  for (const proposal_hours of ['24,24','0','169','1.5','24,','1,2,3,4,5,6,7,8,9']) assert.throws(()=>sitePolicyPayload({...form(),proposal_hours}))
  for (const deposit_percent of ['100.01','-1.00','1e2','100','01.00']) { const f=form();f.payment_terms[0].deposit_percent=deposit_percent;assert.throws(()=>sitePolicyPayload(f)) }
  const f=form();f.payment_terms.push({...f.payment_terms[0]});assert.throws(()=>sitePolicyPayload(f))
})

test('outward contacts are explicit whitelisted employee approvals', () => {
  const f=form(); f.sales_contacts=[{user_id:'7',display_name:' April ',email:'public@example.com',whatsapp:'',approved:true,private_phone:'never'}]
  const row=sitePolicyPayload(f).policy.sales_contacts[0]
  assert.deepEqual(row,{user_id:'7',display_name:'April',email:'public@example.com',whatsapp:null,approved:true,
    whatsapp_link:null,instagram:null,whatsapp_qr:null,instagram_qr:null})
  f.sales_contacts.push({...f.sales_contacts[0]}); assert.throws(()=>sitePolicyPayload(f))
})

test('normalizes official WhatsApp URLs, preserving case and messages', () => {
  const samples = [
    ['wa.me/8613800000000', '+8613800000000', null],
    ['api.whatsapp.com/send?phone=8613800000000&text=Hi&type=phone_number&app_absent=0',
      '+8613800000000', 'https://wa.me/8613800000000?text=Hi'],
    ['https://api.whatsapp.com/SEND?phone=8613800000000', '+8613800000000', null],
    ['wa.me/message/AbC123xyz?src=qr', null, 'https://wa.me/message/AbC123xyz'],
    ['http://www.wa.me/qr/AbC123xyz/?src=qr', null, 'https://wa.me/qr/AbC123xyz'],
    ['wa.me/8613800000000?text=10% off', '+8613800000000', 'https://wa.me/8613800000000?text=10%25%20off'],
  ]
  for (const [raw, number, link] of samples) {
    const result = normalizeWhatsappInput('', raw)
    assert.equal(result.number, number)
    assert.equal(result.link, link)
    assert.equal(result.href, link || 'https://wa.me/' + number.slice(1))
  }
  assert.equal(normalizeWhatsappInput('wa.me/message/AbC123xyz?src=qr', '').link, 'https://wa.me/message/AbC123xyz')
  assert.equal(normalizeWhatsappInput('wa.me/8613800000000', '').number, '+8613800000000')
  assert.throws(() => normalizeWhatsappInput('wa.me/message/Aa1133', 'wa.me/qr/Bb4455'), /链接框已有内容/)
  assert.throws(() => normalizeWhatsappInput('+8613800000000', 'wa.me/441234567890'), /不一致/)
})

test('normalizes Instagram accounts and official personal profile URLs', () => {
  for (const [raw, expected] of [
    ['instagram.com/Shirley.X?igsh=tracking', 'shirley.x'], ['instagram.com/_u/abc', 'abc'],
    ['m.instagram.com/_U/abc/?x=tracking', 'abc'], ['@Shirley.X', 'shirley.x'], ['instagr.am/Abc', 'abc'],
  ]) assert.equal(normalizeInstagramInput(raw), expected)
})

test('rejects lookalike hosts, ambiguous URLs, reserved handles and oversized messages', () => {
  for (const raw of [
    'https://evil.example/wa.me/8613800000000', 'https://wa.me.evil.com/message/AbC123xyz',
    'https://user@wa.me/8613800000000', 'https://wa.me:8443/8613800000000', 'https://wa.me:443/8613800000000',
    'https://wa.me:/8613800000000', 'https://wa.me\\evil.test/8613800000000', 'https://wa.me/\t8613800000000',
    'javascript:alert(1)', 'api.whatsapp.com/send/foo?phone=8613800000000', 'wa.me/other/../8613800000000',
    'wa.me/8613800000000?text=%0Ahello', 'wa.me/8613800000000?text=' + 'x'.repeat(101),
    'wa.me/8613800000000?text=' + '好'.repeat(31),
  ]) assert.throws(() => normalizeWhatsappInput('', raw), Error, raw)
  for (const raw of [
    'instagram.com/p/xxx', 'instagram.com/share/', 'instagram.com/abc/p/123', '.abc', 'abc.', 'a..b',
    'https://instagram.com:443/abc', 'https://instagram.com/x/../abc',
  ]) assert.throws(() => normalizeInstagramInput(raw), Error, raw)
})

test('saving without blur normalizes all social fields and checks uploaded image channels', () => {
  const f = form()
  const row = { user_id: '7', display_name: 'April', approved: true, email: '', whatsapp: 'wa.me/message/AbC123xyz?src=qr',
    whatsapp_link: '', instagram: 'instagram.com/_U/Shirley.X?igsh=tracking',
    whatsapp_qr: '1f9fc8fc-0905-4d31-bfcc-927c689c0bf3', instagram_qr: '3f9fc8fc-0905-4d31-bfcc-927c689c0bf3' }
  f.sales_contacts = [row]
  assert.deepEqual(sitePolicyPayload(f).policy.sales_contacts[0], {
    ...row, email: null, whatsapp: null, whatsapp_link: 'https://wa.me/message/AbC123xyz', instagram: 'shirley.x',
  })
  row.instagram = ''
  assert.throws(() => sitePolicyPayload(f), /上传了二维码，请同时填写对应的号码、链接或账号/)
  row.instagram_qr = null
  assert.equal(sitePolicyPayload(f).policy.sales_contacts[0].whatsapp_link, 'https://wa.me/message/AbC123xyz')
  row.whatsapp = ''
  assert.throws(() => sitePolicyPayload(f), /请为获准名片至少填写一个联系渠道/)
})

test('auto fees carry payment surcharge per term and strictly increasing tiers', async () => {
  const { parseTiers, formatTiers } = await import('../src/views/portal/sitePolicy.mjs')
  const f = form()
  f.payment_terms = [{ code: 'bank', display_text: 'Bank transfer', deposit_percent: '100.00', method_label: ' Bank transfer ', surcharge_percent: '0.00' },
    { code: 'paypal', display_text: 'PayPal', deposit_percent: '100.00', method_label: 'PayPal', surcharge_percent: '5.00' }]
  f.default_payment_term_code = 'bank'
  f.auto_fees_enabled = true
  f.shipping_tiers = '300=40.00, 600=48.00，2000=96.00'
  const policy = sitePolicyPayload(f).policy
  assert.equal(policy.payment_terms[0].method_label, 'Bank transfer')
  assert.equal(policy.payment_terms[1].surcharge_percent, '5.00')
  assert.deepEqual(policy.auto_fees, { enabled: true, shipping_tiers: [{ max_grams: 300, fee: '40.00' }, { max_grams: 600, fee: '48.00' }, { max_grams: 2000, fee: '96.00' }] })
  assert.equal(formatTiers(policy.auto_fees.shipping_tiers), '300=40.00, 600=48.00, 2000=96.00')
  for (const tiers of ['600=48.00, 300=40.00', '300=40', '0=1.00', '', '300=40.00,300=41.00']) assert.throws(() => parseTiers(tiers))
  for (const surcharge_percent of ['100.00', '5', '-1.00']) { const g = structuredClone(f); g.payment_terms[1].surcharge_percent = surcharge_percent; assert.throws(() => sitePolicyPayload(g)) }
  assert.throws(() => sitePolicyPayload({ ...f, shipping_tiers: '' }))
  assert.deepEqual(sitePolicyPayload({ ...form() }).policy.auto_fees, { enabled: false })
})
