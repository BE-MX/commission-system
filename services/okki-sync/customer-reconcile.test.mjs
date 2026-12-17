import test from 'node:test';
import assert from 'node:assert/strict';
import { mirrorRoundTrip } from './test-support/customer-reconcile.mjs';

function fixture() {
  const line = { id: '10', outbound_record_id: '600', outbound_invoice_id: '500',
    order_id: '900', order_record_id: '901', product_id: '700', sku_id: '800',
    sku_code: 'A', product_name: 'Hair', product_cn_name: null, product_model: null,
    product_unit: 'Piece', outbound_count: 2 };
  return {
    previous: { id: 42, outbound_invoice_id: '500', serial_id: 'OUT', warehouse_id: 5,
      update_time: '2026-12-07 09:00:00', remark: 'packing' },
    existing: [line],
    outbound: { outbound_invoice_id: '500', serial_id: 'OUT', invoice_warehouse_info: { id: 6 },
      update_time: '2026-12-08 09:00:00', remark: 'packing', record_list: [{ ...line }] },
    event: { id: 3, action: 'sync_done', result: {} },
    inspection: { id: 2, status: 'submitted', edit_version: 1, submitted_by: 7,
      submitted_at: '2026-12-07 10:00:00.000000', photo_count: 2, remark: '' },
    photos: [{ id: 11, item_id: '10', file_path: 'detail.png', media_type: 'image', sort: 1,
      created_by: 7, created_at: '2026-12-07 09:30:00.000000' },
    { id: 12, item_id: null, file_path: 'whole.png', media_type: 'image', sort: 2,
      created_by: 7, created_at: '2026-12-07 09:30:00.000000' }],
    invoice: { id: 1, inspection_requirement: 'detail', packaging_quantity: 2, remark: '' },
  };
}

for (const replaceIds of [true, false]) {
  test(`warehouse change saves old proof before requiring recheck; replace IDs=${replaceIds}`, async () => {
    const f = fixture();
    if (replaceIds) f.outbound.record_list[0].outbound_record_id = '601';
    const result = await mirrorRoundTrip(f);
    assert.equal(result.inspection.status, 'draft');
    assert.equal(result.previous.warehouse_id, 6);
    assert.equal(result.photos.length, 2);
    const proof = result.audits[0].payload.customer_reconcile_baseline;
    assert.equal(proof.header.warehouse_id, '5');
    assert.equal(proof.record_list[0].outbound_record_id, '600');
    assert.deepEqual(result.event.result.required_recheck_ids.includes('__whole__'), true);
  });
}

for (const missing of [true, false]) {
  test(`baseline keeps missing description distinct from explicit NULL: missing=${missing}`, async () => {
    const f = fixture();
    if (missing) delete f.existing[0].product_model;
    const proof = (await mirrorRoundTrip(f)).audits[0].payload.customer_reconcile_baseline;
    assert.equal(proof.version, 2);
    assert.equal(Object.hasOwn(proof.record_list[0], 'product_model'), !missing);
    if (!missing) assert.equal(proof.record_list[0].product_model, null);
  });
}

for (const warehouse of [5, 6, undefined]) {
  test(`verified warehouse is checked even with same timestamp and lines: warehouse=${warehouse}`, async () => {
    const f = fixture();
    f.event.result.verified = { update_time: f.outbound.update_time, serial_id: 'OUT', remark: 'packing',
      warehouse_id: warehouse, items: [{ item_id: 'okki:600', product_id: '700', sku: 'A',
        product_name: 'Hair', unit: 'Piece', spec: '', qty: 2 }] };
    if (warehouse === undefined) delete f.event.result.verified.warehouse_id;
    const result = await mirrorRoundTrip(f);
    if (warehouse === 6) {
      assert.equal(result.inspection.status, 'submitted');
      assert.equal(result.event.result.verified.warehouse_id, 6);
    } else {
      assert.equal(result.inspection.status, 'draft');
      assert.equal(result.event.result.verified, undefined);
      assert.deepEqual(result.audits[0].payload.previous_verified, f.event.result.verified);
    }
  });
}

test('mirror already newer than original submission cannot create an old baseline', async () => {
  const f = fixture();
  f.previous.update_time = f.inspection.submitted_at.slice(0, 19);
  const result = await mirrorRoundTrip(f);
  assert.equal(result.inspection.status, 'draft');
  assert.equal(result.audits[0].payload.customer_reconcile_baseline, null);
});

function verifiedFixture() {
  const f = fixture();
  f.event.result.verified = {
    update_time: f.previous.update_time, serial_id: 'OUT', remark: 'packing', warehouse_id: '5',
    items: [{ item_id: 'okki:600', product_id: '700', sku_id: '800', order_id: '900',
      order_record_id: '901', product_cn_name: '', product_name: 'Hair', sku: 'A',
      spec: null, unit: 'Piece', qty: 2 }],
  };
  return f;
}

for (const unit of [null, '', '件', 'Piece']) {
  test(`matched verified snapshot saves evidence without waiving a mirror recheck (unit=${unit})`, async () => {
    const f = verifiedFixture();
    f.existing[0].product_unit = unit;
    f.existing[0].outbound_count = '2.0000';
    f.outbound.record_list[0].outbound_record_id = '602';
    const result = await mirrorRoundTrip(f);
    const { payload, action } = result.audits[0];
    assert.equal(action, 'mirror_recheck');
    assert.equal(result.inspection.status, 'draft');
    assert.deepEqual(result.event.result.required_recheck_ids, ['okki:602', '__whole__']);
    assert.deepEqual(payload.previous_verified, f.event.result.verified);
    assert.equal(payload.customer_reconcile_baseline.version, 2);
    assert.equal(payload.customer_reconcile_baseline.record_list[0].product_unit, unit);
  });
}

for (const [reason, change] of Object.entries({
  'different time': (f, v) => { v.update_time = '2026-12-07 09:00:01'; },
  'same second as submission': (f, v) => { f.previous.update_time = v.update_time = f.inspection.submitted_at.slice(0, 19); },
  'different serial': (f, v) => { v.serial_id = 'other'; },
  'different remark': (f, v) => { v.remark = 'new'; },
  'different warehouse': (f, v) => { v.warehouse_id = 8; },
  'missing item': (f, v) => { v.items = []; },
  'missing old spec': f => { delete f.existing[0].product_model; },
  'pending recheck': f => { f.event.result.required_recheck_ids = ['__whole__']; },
  'stale media': f => { f.event.result.stale_media_ids = [11]; },
  'different quantity': f => { f.existing[0].outbound_count = '2.0000000000000001'; },
  'different model': f => { f.existing[0].product_model = '20'; },
  'different order line': f => { f.existing[0].order_record_id = '902'; },
  'different unit': f => { f.existing[0].product_unit = 'pack'; },
  ...Object.fromEntries(Object.keys(verifiedFixture().event.result.verified.items[0])
    .filter(key => key !== 'item_id').map(key => [`missing verified ${key}`, (f, v) => { delete v.items[0][key]; }])),
})) {
  test(`verified snapshot cannot establish proof with ${reason}`, async () => {
    const f = verifiedFixture();
    change(f, f.event.result.verified);
    const result = await mirrorRoundTrip(f);
    assert.equal(result.inspection.status, 'draft');
    assert.equal(result.audits[0].payload.customer_reconcile_baseline, null);
  });
}

for (const duplicate of ['none', 'local', 'remote', 'order']) {
  test(`all verified rows must match once, independent of order (duplicate=${duplicate})`, async () => {
    const f = verifiedFixture();
    const items = f.event.result.verified.items;
    const order_record_id = duplicate === 'order' ? '901' : '902';
    f.existing.push({ ...f.existing[0], id: duplicate === 'local' ? '10' : '11', outbound_record_id: '601', order_record_id });
    items.unshift({ ...items[0], item_id: duplicate === 'remote' ? 'okki:600' : 'okki:601', order_record_id });
    const result = await mirrorRoundTrip(f);
    const proof = result.audits[0].payload.customer_reconcile_baseline;
    if (duplicate === 'none') assert.equal(proof.record_list.length, 2);
    else assert.equal(proof, null);
  });
}

for (const verified of [false, true]) {
  test(`customer change without item changes keeps original submission and proof (verified=${verified})`, async () => {
    const f = verified ? verifiedFixture() : fixture();
    f.previous.company_id = 111;
    f.outbound.company_info = { id: '222' };
    f.outbound.invoice_warehouse_info.id = 5;
    const result = await mirrorRoundTrip(f);
    assert.deepEqual(result.inspection, f.inspection);
    assert.deepEqual(result.photos, f.photos);
    if (!verified) assert.deepEqual(result.event, f.event);
    else assert.equal(result.event.result.verified.update_time, f.outbound.update_time);
    assert.equal(result.previous.company_id, '222');
    const [{ action, payload, edit_version }] = result.audits;
    assert.equal(action, 'mirror_link');
    assert.equal(edit_version, f.inspection.edit_version);
    assert.equal(payload.previous_company_id, '111');
    assert.equal(payload.company_id, '222');
    assert.equal(payload.customer_reconcile_baseline.version, 2);
    assert.equal(payload.customer_reconcile_baseline.header.update_time, f.previous.update_time);
    const repeat = await mirrorRoundTrip(result);
    assert.deepEqual(repeat.audits, []);
  });
}

for (const previous of [null, '0', '222']) {
  test(`no new mirror audit for unknown or unchanged customer ${previous}`, async () => {
    const f = fixture();
    f.previous.company_id = previous;
    f.outbound.company_info = { id: 222 };
    f.outbound.invoice_warehouse_info.id = 5;
    assert.deepEqual((await mirrorRoundTrip(f)).audits, []);
  });
}
