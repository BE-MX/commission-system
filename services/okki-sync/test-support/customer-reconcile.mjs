// Synthetic SQL adapter for the actual mirror transaction; no network or credentials.
import { saveOutboundSnapshot } from '../outbound-store.mjs';

const fields = ['outbound_record_id', 'outbound_invoice_id', 'sku_id', 'product_id', 'sku_code', 'product_no', 'product_name', 'product_cn_name', 'product_model', 'product_unit', 'outbound_count', 'sale_count', 'sale_price', 'product_amount', 'cost_unit_price_rmb', 'moment_enable_count', 'order_id', 'order_no', 'order_record_id', 'product_type', 'product_disable_flag'];

export async function mirrorRoundTrip(fixture) {
  const state = structuredClone(fixture);
  state.audits = [];
  let snapshot;
  let nextId = Math.max(999, ...state.existing.map(row => Number(row.id) || 0)) + 1;
  const conn = {
    async beginTransaction() { snapshot = structuredClone(state); },
    async commit() {},
    async rollback() { Object.assign(state, snapshot); },
    release() {},
    async query(sql, args = []) {
      const q = sql.replace(/\s+/g, ' ').trim();
      if (q.startsWith('SET time_zone')) return [[]];
      if (q.startsWith('SELECT')) {
        if (q.includes('.ark_shipping_operation_events')) return [[structuredClone(state.event)]];
        if (q.includes('.ark_shipping_inspections')) return [[structuredClone(state.inspection)]];
        if (q.includes('.ark_shipping_inspection_photos')) return [structuredClone(state.photos)];
        if (q.includes('.ark_invoices')) return [[structuredClone(state.invoice)]];
        if (q.includes('FROM okki_outbound_records')) return [[structuredClone(state.previous)]];
        if (q.includes('FROM okki_outbound_record_items')) return [structuredClone(state.existing)];
      }
      if (q.startsWith('INSERT INTO okki_outbound_records')) {
        state.previous = { id: state.previous.id, outbound_invoice_id: args[0], serial_id: args[1],
          warehouse_id: args[4], company_id: args[6], remark: args[8], update_time: args[22] };
        return [{ affectedRows: 1 }];
      }
      if (q.startsWith('UPDATE okki_outbound_record_items')) {
        const row = state.existing.find(row => String(row.id) === String(args.at(-2)));
        if (!row) throw new Error('Unknown mirror row');
        fields.forEach((key, i) => { row[key] = args[i]; });
        return [{ affectedRows: 1 }];
      }
      if (q.startsWith('INSERT INTO okki_outbound_record_items')) {
        const row = Object.fromEntries(fields.map((key, i) => [key, args[i]]));
        row.id = String(nextId++); state.existing.push(row);
        return [{ insertId: row.id }];
      }
      if (q.startsWith('DELETE FROM okki_outbound_record_items')) {
        state.existing = state.existing.filter(row => !args[1].map(String).includes(String(row.id)));
        return [{ affectedRows: args[1].length }];
      }
      if (q.startsWith('UPDATE') && q.includes('.ark_shipping_inspections')) {
        Object.assign(state.inspection, { status: 'draft', edit_version: state.inspection.edit_version + 1,
          recalled_by: 0, updated_by: 0 });
        return [{ affectedRows: 1 }];
      }
      if (q.startsWith('UPDATE') && q.includes('.ark_shipping_inspection_photos')) {
        state.photos.find(row => row.id === args[1]).item_id = args[0];
        return [{ affectedRows: 1 }];
      }
      if (q.startsWith('UPDATE') && q.includes('.ark_shipping_operation_events')) {
        state.event = { ...state.event, action: 'sync_done', result: JSON.parse(args[0]) };
        return [{ affectedRows: 1 }];
      }
      if (q.startsWith('INSERT') && q.includes('.ark_shipping_operation_events')) {
        state.audits.push({ action: q.includes("'mirror_recheck'") ? 'mirror_recheck' : 'mirror_link', payload: JSON.parse(args[3]), result: JSON.parse(args[4]), edit_version: args[2] });
        return [{ affectedRows: 1 }];
      }
      throw new Error('Unexpected SQL: ' + q);
    },
  };
  await saveOutboundSnapshot({ getConnection: async () => conn }, state.outbound, state.outbound,
    { parseTs: value => value || null, num: value => value == null ? null : Number(value), inspectionSchema: 'synthetic' });
  return state;
}
