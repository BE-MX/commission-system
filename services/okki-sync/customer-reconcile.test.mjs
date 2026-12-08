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
