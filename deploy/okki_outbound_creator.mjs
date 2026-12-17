/** Managed outbound creation: live association check + durable submission intent. */
import fs from 'node:fs';
import {assertLegacyMode,acquireCreatorFence} from './okki_outbound_mode.mjs';
import {protectedStock,assertNoOriginalAttempt,recordNativeAssociation,nativeStockReader} from './okki_outbound_stock.mjs';
import path from 'node:path';
import {createHash} from 'node:crypto';
import { fileURLToPath } from 'node:url';
import {parseEnv} from 'node:util';

export function assertLegacyTransactions(mode = process.env.TRANSACTION_MODE ?? 'legacy') {
  if (mode !== 'legacy') throw new Error('External outbound writes disabled: TRANSACTION_MODE must be legacy');
  const root = process.env.OUTBOUND_SCRIPT_DIR || path.dirname(fileURLToPath(import.meta.url));
  let contents;
  try { contents = fs.readFileSync(path.join(root, '.ark-outbound.env'), 'utf8'); }
  catch (error) { if (error.code === 'ENOENT') return; throw error; }
  // The protected worker setting is an independent fence: an inherited
  // legacy environment must never override a local cutover configuration.
  const configured = parseEnv(contents).TRANSACTION_MODE;
  if (configured !== undefined && configured !== 'legacy') {
    throw new Error('External outbound writes disabled by .ark-outbound.env');
  }
}

export const now = () => new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 19).replace('T', ' ');

export function assertOrderUnchanged(original, fresh, invoiceNo, invoiceRemark) {
  const before = orderSnapshot(original, invoiceNo, invoiceRemark);
  const after = orderSnapshot(fresh, invoiceNo, invoiceRemark);
  const changed = [];
  const visit = (a, b, field = '') => {
    if (JSON.stringify(a) === JSON.stringify(b)) return;
    if (a && b && typeof a === 'object' && typeof b === 'object') {
      for (const key of [...new Set([...Object.keys(a), ...Object.keys(b)])].sort()) {
        visit(a[key], b[key], field ? field + '.' + key : key);
      }
    } else changed.push(field);
  };
  visit(before, after);
  if (!changed.length) return;
  const digest = value => createHash('sha256').update(JSON.stringify(value)).digest('hex');
  throw Object.assign(new Error('Order changed before outbound submission; no creation attempted'), {
    failure: {code: 'order_changed', changed_fields: changed.slice(0, 20),
      before_digest: digest(before), after_digest: digest(after)},
  });
}

function identifier(value) {
  if (!['number','string'].includes(typeof value) || (typeof value === 'number' && !Number.isSafeInteger(value)) || !/^\d+$/.test(String(value))) {
    throw new Error('Invalid outbound snapshot identifier');
  }
  const result = BigInt(String(value)).toString();
  if (result === '0' || BigInt(result) > BigInt(Number.MAX_SAFE_INTEGER)) throw new Error('Invalid outbound snapshot identifier');
  return result;
}

// Compare decimal text exactly: formatting may differ, monetary precision may not.
function decimal(value) {
  const match = /^([+-]?)(\d+)(?:\.(\d*))?(?:e([+-]?\d+))?$/i.exec(String(value));
  if (!['number','string'].includes(typeof value) || !match || !Number.isFinite(Number(value))) throw new Error('Invalid outbound snapshot number');
  const exponent = Number(match[4] || 0);
  if (Math.abs(exponent) > 100) throw new Error('Invalid outbound snapshot number');
  const digits = match[2] + (match[3] || '');
  const position = match[2].length + exponent;
  const whole = (position > 0 ? digits.slice(0, position).padEnd(position, '0') : '0').replace(/^0+(?=\d)/, '');
  const fraction = (position < 0 ? '0'.repeat(-position) + digits : digits.slice(Math.max(0, position))).replace(/0+$/, '');
  const result = whole + (fraction ? '.' + fraction : '');
  return (match[1] === '-' && result !== '0' ? '-' : '') + result;
}

function orderSnapshot(order, invoiceNo, invoiceRemark) {
  const payload = buildPayload(order, invoiceNo, invoiceRemark);
  const rows = payload.record_list.map((row, index) => {
    const source = order.product_list[index];
    return [identifier(source.unique_id), {...row,
      order_id: identifier(order.order_id), product_id: identifier(source.product_id), sku_id: identifier(source.sku_id),
      order_record_id: identifier(source.unique_id), outbound_count: decimal(source.count),
      sale_price: decimal(source.unit_price ?? 0)}];
  }).sort(([a], [b]) => a.localeCompare(b));
  if (new Set(rows.map(([id]) => id)).size !== rows.length) throw new Error('Duplicate order row ID; no creation attempted');
  // Preserve every transmitted field. Only unrelated API metadata is excluded.
  return {...payload, order_id: identifier(order.order_id), company_id: identifier(order.company_id),
    handler: payload.handler.map(identifier).sort(), exchange_rate: decimal(order.exchange_rate ?? 0),
    exchange_rate_usd: decimal(order.exchange_rate_usd ?? 0),
    order_status: order.status == null ? null : String(order.status),
    removed: order.removed == null ? null : String(order.removed), record_list: Object.fromEntries(rows)};
}

export function buildPayload(order, invoiceNo, invoiceRemark) {
  if (invoiceRemark != null && typeof invoiceRemark !== 'string') throw new Error('Invalid Ark invoice remark');
  if (typeof invoiceNo !== 'string' || !invoiceNo.trim()) throw new Error('Missing Ark invoice number');
  if (!Array.isArray(order.product_list) || !order.product_list.length) throw new Error('Order has no items');
  const handler = (order.handler || []).map(String).filter(Boolean);
  if (!handler.length) throw new Error('Order has no handler');
  const record_list = order.product_list.map(p => {
    if (!p.product_id || !p.sku_id || !p.unique_id || !(Number(p.count) > 0)) throw new Error('Invalid order item; refusing partial outbound');
    return { sku_id: p.sku_id, product_id: p.product_id, order_id: order.order_id,
      order_record_id: Number(p.unique_id), outbound_count: Number(p.count), sale_price: Number(p.unit_price || 0),
      product_unit: p.unit || 'Piece', product_name: p.product_name, product_model: p.product_model,
      product_cn_name: p.product_cn_name || undefined };
  });
  return { serial_id: invoiceNo, remark: invoiceRemark ?? '', status: 1, source_type: 2, currency: order.currency || 'USD',
    exchange_rate: Number(order.exchange_rate || 0), exchange_rate_usd: Number(order.exchange_rate_usd || 0),
    invoice_warehouse_id: 8193514242746, company_id: order.company_id, handler, record_list };
}

// No order_id filter exists on the OKKI list API. Scan all updates since the
// order was created, then inspect the actual record_list associations. An older
// outbound edited to link this order also has an update time inside this window.
export async function findExisting(order, api, knownIds = [], strict = false) {
  for (const id of knownIds) {
    const detail = await api('/v1/invoices/outbound/info?outbound_invoice_id=' + id);
    if (strict) validateAssociation(detail,String(id));
    if (!Array.isArray(detail.record_list)) throw new Error('Outbound detail missing record_list');
    if (detail.record_list.some(r => String(r.order_id) === String(order.order_id))) {
      assertSingleOrder(detail, order);
      return {outbound_invoice_id: id, serial_id: detail.serial_id};
    }
  }
  let ids;
  try { ids = await activeIds(order, api); }
  catch (error) {
    if (!(error instanceof ListChanged)) throw error;
    // Discard every page: a moving boundary may have skipped the target.
    ids = await activeIds(order, api);
  }
  for (const [id,row] of ids) {
    const detail = await api('/v1/invoices/outbound/info?outbound_invoice_id=' + id);
    if (strict) validateAssociation(detail,id);
    if (!Array.isArray(detail.record_list)) throw new Error('Outbound detail missing record_list');
    if (detail.record_list.some(r => String(r.order_id) === String(order.order_id))) {
      assertSingleOrder(detail, order);
      return { outbound_invoice_id: row.outbound_invoice_id, serial_id: row.serial_id };
    }
  }
  return null;
}

class ListChanged extends Error {}
export class VerificationLimit extends Error {}
const MAX_VERIFY_DOCUMENTS = 500;

async function activeIds(order, api, limit=Infinity) {
  if (!/^\d{4}-\d{2}-\d{2}/.test(order.create_time || '')) throw Error('Missing authoritative order creation time');
  const start = order.create_time.slice(0, 10) + ' 00:00:00';
  const ids = new Map();
  let expected;
  for (let page = 1; page <= 500; page++) {
    const qs = new URLSearchParams({count:'100', start_index:String(page), time_type:'1', start_time:start, removed:'0'});
    const data = await api('/v1/invoices/outbound/list?' + qs);
    if (!Array.isArray(data.list) || !/^\d+$/.test(String(data.count))) throw Error('Invalid outbound list response');
    if (Number(data.count) > limit) throw new VerificationLimit(`Active list exceeds ${limit} documents`);
    if (expected !== undefined && expected !== Number(data.count)) throw new ListChanged('Outbound list count changed');
    expected = Number(data.count);
    for (const row of data.list) {
      const id = identifier(row.outbound_invoice_id);
      if (ids.has(id)) throw new ListChanged('Outbound pagination repeated');
      ids.set(id,row);
    }
    if (ids.size === expected) return ids;
    if (!data.list.length || ids.size > expected) break;
  }
  throw Error('Incomplete outbound pagination');
}

function validateAssociation(detail,id) {
  if (String(detail?.outbound_invoice_id) !== id || !Array.isArray(detail.record_list) ||
      detail.record_list.some(row => {
        const id = row?.order_id;
        // Manual documents can have no order. Missing fields and invalid
        // values still cannot establish absence.
        return id !== null && id !== '' &&
          (!['number','string'].includes(typeof id) || !/^\d+$/.test(String(id)));
      })) {
    throw Error('Incomplete outbound association');
  }
}

function verifySnapshot(detail, payload, orderId) {
  assertSingleOrder(detail,{order_id:orderId});
  if (payload.status !== 1 || String(detail.status) !== '1' ||
      identifier(payload.invoice_warehouse_id) !== '8193514242746' ||
      identifier(detail.invoice_warehouse_info?.id) !== String(payload.invoice_warehouse_id) ||
      identifier(detail.company_info?.id) !== identifier(payload.company_id) ||
      detail.serial_id !== payload.serial_id || !remarksMatch(detail.remark,payload.remark) ||
      (detail.removed != null && Number(detail.removed) !== 0)) throw Error('Outbound header differs');
  verifyLines(detail.record_list,payload.record_list,orderId);
}

function verifyLines(actual,expected,orderId) {
  const signatures = rows => {
    const seen = new Set();
    return rows.map(row => {
      const id = identifier(row.order_record_id);
      if ((row.remove != null && Number(row.remove)!==0) || seen.has(id) || identifier(row.order_id) !== orderId ||
          !(Number(row.outbound_count)>0)) throw Error('Invalid outbound line');
      seen.add(id);
      return [id,identifier(row.product_id),identifier(row.sku_id),decimal(row.outbound_count),decimal(row.sale_price)];
    }).sort(([a],[b])=>a.localeCompare(b));
  };
  if (JSON.stringify(signatures(actual)) !== JSON.stringify(signatures(expected)))
    throw Error('Outbound lines differ');
}

function orderDigest(order,payload) {
  const snapshot = orderSnapshot(order,payload.serial_id,payload.remark);
  return createHash('sha256').update(JSON.stringify(snapshot)).digest('hex');
}

// Never call createOne here. A missing document is not permission to submit.
export async function verifySubmitted(api, orderId, payload, expectedOrderDigest) {
  const serialRoute = '/v1/invoices/outbound/info?' + new URLSearchParams({serial_id:payload.serial_id});
  const candidate = await api(serialRoute);
  if (!candidate) throw Error('Submitted serial not found');
  const candidateId = identifier(candidate.outbound_invoice_id);
  validateAssociation(candidate,candidateId);
  verifySnapshot(candidate,payload,orderId);
  const order = await api('/v1/invoices/order/info?order_id=' + orderId);
  if (identifier(order.order_id) !== orderId || (order.removed != null && Number(order.removed)!==0))
    throw Error('Order identity changed');
  if (expectedOrderDigest !== undefined && orderDigest(order,payload)!==expectedOrderDigest)
    throw Error('Submitted order changed');
  const current = buildPayload(order,payload.serial_id,payload.remark);
  if (identifier(current.company_id)!==identifier(payload.company_id)) throw Error('Order customer changed');
  verifyLines(current.record_list,payload.record_list,orderId);
  const ids = [...(await activeIds(order,api,MAX_VERIFY_DOCUMENTS)).keys()];
  if (!ids.includes(candidateId)) throw Error('Submitted serial is not active');
  let match;
  for (let i=0;i<ids.length;i+=4) {
    const batch = ids.slice(i,i+4);
    const details = await Promise.all(batch.map(id=>api('/v1/invoices/outbound/info?outbound_invoice_id='+id)));
    for (const [index,detail] of details.entries()) {
      validateAssociation(detail,batch[index]);
      if (!detail.record_list.some(row=>String(row.order_id)===orderId)) continue;
      if (match) throw Error('Multiple active outbounds');
      verifySnapshot(detail,payload,orderId);
      match = detail;
    }
  }
  if (!match || String(match.outbound_invoice_id)!==candidateId) throw Error('No matching active outbound');
  const finalIds = await activeIds(order,api,MAX_VERIFY_DOCUMENTS);
  if (finalIds.size !== ids.length || ids.some(id=>!finalIds.has(id))) throw Error('Active outbounds changed');
  const detail = await api(serialRoute);
  validateAssociation(detail,String(match.outbound_invoice_id));
  verifySnapshot(detail,payload,orderId);
  const fresh = await api('/v1/invoices/order/info?order_id=' + orderId);
  assertOrderUnchanged(order,fresh,payload.serial_id,payload.remark);
  return detail;
}

// OKKI push upserts by serial_id even when outbound_invoice_id is omitted.
// Probe the global serial namespace, including documents older than this order.
function assertSingleOrder(detail, order) {
  if (!Array.isArray(detail.record_list) || !detail.record_list.length ||
      detail.record_list.some(r => String(r.order_id) !== String(order.order_id))) {
    throw Object.assign(new Error('Outbound contains unrelated order lines; manual reconciliation required'), {uncertain: true});
  }
}

export async function selectSerial(order, invoiceNo, api, {regeneration = false} = {}) {
  for (const serial of [invoiceNo, `${invoiceNo} [${order.order_id}]`]) {
    const detail = await api('/v1/invoices/outbound/info?' + new URLSearchParams({serial_id: serial}));
    if (detail === null) return {serial};
    if (!detail?.outbound_invoice_id || detail.serial_id !== serial || !Array.isArray(detail.record_list)) throw new Error('Invalid serial lookup response');
    if (detail.record_list.some(r => String(r.order_id) === String(order.order_id))) {
      assertSingleOrder(detail, order);
      if (!regeneration) return {existing: {outbound_invoice_id: detail.outbound_invoice_id, serial_id: serial}};
      // A soft-deleted detail can still resolve by serial even though the
      // active list has proved that it is no longer an outbound.
      continue;
    }
  }
  throw new Error('Outbound serial collision; no submission attempted');
}

// OKKI trims the edges of remarks on save. Preserve the submitted text and
// compare only edge-normalized strings; internal spacing and lines are meaningful.
function remarksMatch(actual, expected) {
  actual ??= '';
  expected ??= '';
  return typeof actual === 'string' && typeof expected === 'string' && actual.trim() === expected.trim();
}

export function verifyCreated(detail, result, payload) {
  if (String(detail.outbound_invoice_id) !== String(result.outbound_invoice_id) ||
      detail.serial_id !== payload.serial_id || Number(detail.status) !== 1 ||
      String(detail.company_info?.id) !== String(payload.company_id)) throw new Error('Created outbound identity/customer/status differs');
  const signature = row => JSON.stringify([String(row.order_id), String(row.order_record_id),
    String(row.product_id), String(row.sku_id), Number(row.outbound_count), Number(row.sale_price)]);
  const actual = (detail.record_list || []).map(signature).sort();
  const expected = payload.record_list.map(signature).sort();
  if (JSON.stringify(actual) !== JSON.stringify(expected)) throw new Error('Created outbound items differ from requested order');
}

// Inventory is checked against the exact destination warehouse, not order enable_count.
export async function stockShortages(payload, api, reserved = new Map()) {
  const needs = new Map();
  for (const row of payload.record_list) needs.set(String(row.sku_id), (needs.get(String(row.sku_id)) || 0) + row.outbound_count);
  const shortages = [];
  for (const [sku, required] of needs) {
    const data = await api('/v1/product/inventory-list?' + new URLSearchParams({sku_id: sku, count: '100', start_index: '1'}));
    // Fail closed if a complete warehouse listing cannot be proved.
    if (!Array.isArray(data.list) || !Number.isInteger(Number(data.count)) || Number(data.count) !== data.list.length) throw new Error('Incomplete inventory response');
    const rows = data.list.filter(r => String(r.sku_id) === sku && String(r.warehouse_id) === String(payload.invoice_warehouse_id));
    if (rows.length > 1) throw new Error('Duplicate warehouse inventory rows');
    let available = 0;
    if (rows.length) {
      const row = rows[0];
      if (row.enable_count == null || String(row.enable_count).trim() === '' || !Number.isFinite(Number(row.enable_count)) || ![0, 1].includes(Number(row.disable_flag)) || row.disable_flag == null) throw new Error('Invalid warehouse inventory');
      available = Number(row.disable_flag) === 0 ? Number(row.enable_count) : 0;
    }
    const product = payload.record_list.find(row => String(row.sku_id) === sku).product_id;
    available = Math.max(0, available - (reserved.get(`${product}:${sku}`) || 0));
    if (available < required) shortages.push({sku_id: sku, required, available});
  }
  return shortages;
}

function nextSubmissionIntent(baseIntent, orderId) {
  let intent = baseIntent, retry = 0;
  while (fs.existsSync(intent)) {
    let previous;
    try { previous = JSON.parse(fs.readFileSync(intent, 'utf8')); }
    catch { throw Object.assign(new Error('Unreadable submission intent; manual review required'), {uncertain: true}); }
    if (previous.order_id !== orderId || previous.outcome !== 'stock_rejected') throw Object.assign(new Error('Prior submission intent exists; no automatic resubmission'), {uncertain: true});
    intent = baseIntent + '.retry-' + (++retry);
  }
  return {intent, retry};
}

async function recoverExisting(existing, order, {api, directory, invoiceNo, invoiceRemark}) {
  const intent = path.join(directory, 'logs', 'ark-outbound-intents', String(order.order_id) + '.json');
  // A previously submitted document cannot bypass strict verification on recovery.
  // Manual partial outbounds without our intent continue to prevent duplicate creation.
  if (fs.existsSync(intent)) {
    try {
      const detail = await api('/v1/invoices/outbound/info?outbound_invoice_id=' + existing.outbound_invoice_id);
      let latest = intent;
      for (let retry = 1; fs.existsSync(intent + '.retry-' + retry); retry++) latest = intent + '.retry-' + retry;
      const saved = JSON.parse(fs.readFileSync(latest, 'utf8'));
      if (saved.order_id !== String(order.order_id)) throw new Error('Submission intent order mismatch');
      const expected = saved.payload || {...buildPayload(order, invoiceNo, invoiceRemark), serial_id: existing.serial_id};
      verifyCreated(detail, existing, expected);
      if (!remarksMatch(detail.remark, expected.remark)) throw new Error('Recovered outbound remark differs');
    } catch (error) { error.uncertain = true; throw error; }
  }
  return {outcome: 'existing', order_id: String(order.order_id), ...existing};
}

export async function createOne(orderId, options) {
  assertLegacyTransactions();
  try { return await createOneAttempt(orderId, options); }
  catch (error) {
    if (!error.uncertain && /^\d+$/.test(orderId)) {
      const base = path.join(options.directory, 'logs', 'ark-outbound-intents', orderId + '.json');
      // After worker recovery the queue may have lost its prior waiting state.
      // Only durable rejection evidence with no newer active intent permits waiting.
      try {
        if (nextSubmissionIntent(base, orderId).retry > 0) {
          console.warn('[outbound] stock retry deferred: ' + error.message);
          return {outcome: 'waiting_stock', order_id: orderId, reason: 'Stock retry deferred: ' + error.message, failure: error.failure};
        }
      } catch { error.uncertain = true; }
    }
    throw error;
  }
}

async function createOneAttempt(orderId, {api, directory, invoiceNo, invoiceRemark, dryRun = false, knownIds = [], beforeSubmit, regeneration = false, reservations, onVacant, syncLogId}) {
  if (!/^\d+$/.test(orderId)) throw new Error('Invalid order ID');
  const order = await api('/v1/invoices/order/info?order_id=' + orderId);
  if (String(order.order_id) !== orderId) throw new Error('Order ID mismatch');
  const existing = await findExisting(order, api, knownIds, Boolean(onVacant));
  if (existing) return recoverExisting(existing, order, {api, directory, invoiceNo, invoiceRemark});
  const ledger = path.join(directory, 'logs', 'created-outbound.jsonl');
  if (fs.existsSync(ledger)) {
    const records = fs.readFileSync(ledger, 'utf8').trim().split('\n').filter(Boolean).map(line => JSON.parse(line));
    if (records.some(r => String(r.order_id) === orderId)) throw Object.assign(new Error('Local ledger exists but no live association; manual review required'), {uncertain: true});
  }
  const payload = buildPayload(order, invoiceNo, invoiceRemark);
  const selection = await selectSerial(order, invoiceNo, api, {regeneration});
  if (selection.existing) return recoverExisting(selection.existing, order, {api, directory, invoiceNo, invoiceRemark});
  payload.serial_id = selection.serial;
  const intents = path.join(directory, 'logs', 'ark-outbound-intents');
  const baseIntent = path.join(intents, orderId + '.json');
  const {intent, retry} = nextSubmissionIntent(baseIntent, orderId);
  if (onVacant && !retry && selection.serial === invoiceNo) onVacant();
  if (retry || reservations) {
    let shortages;
    try { shortages = await stockShortages(payload, api, reservations ? await reservations(payload) : new Map()); }
    catch (error) {
      console.warn('[outbound] inventory check failed: ' + error.message);
      return {outcome: 'waiting_stock', order_id: orderId, reason: 'Inventory check failed: ' + error.message};
    }
    if (shortages.length) return {outcome: 'waiting_stock', order_id: orderId, reason: 'Insufficient warehouse stock', shortages};
  }
  if (dryRun) return { outcome: 'dry_run', order_id: orderId, serial_id: payload.serial_id, items: payload.record_list.length, quantity: payload.record_list.reduce((n, r) => n + r.outbound_count, 0) };
  const releaseFence = beforeSubmit && await beforeSubmit(order);
  try {
    fs.mkdirSync(intents, {recursive: true, mode: 0o700});
    let fd;
    try { fd = fs.openSync(intent, 'wx', 0o600); }
    catch (error) { if (error.code === 'EEXIST') error.uncertain = true; throw error; }
    try { fs.writeFileSync(fd, JSON.stringify({order_id: orderId, started_at: now(), sync_log_id: syncLogId,
      order_digest: syncLogId ? orderDigest(order,payload) : undefined, payload})); fs.fsyncSync(fd); }
    finally { fs.closeSync(fd); }
    // Once intent is durable, every ambiguous failure is quarantined, never retried.
    try {
      const result = await api('/v1/invoices/outbound/push', payload);
      if (!result.outbound_invoice_id || !result.serial_id) throw new Error('Creation response missing outbound ID/number');
      if (result.serial_id !== payload.serial_id) throw new Error('Created outbound number differs from Ark invoice');
      const detail = await api('/v1/invoices/outbound/info?outbound_invoice_id=' + result.outbound_invoice_id);
      if (!Array.isArray(detail.record_list) || !detail.record_list.some(r => String(r.order_id) === orderId)) throw new Error('Created outbound association not verified');
      verifyCreated(detail, result, payload);
      if (!remarksMatch(detail.remark, payload.remark)) throw new Error('Created outbound remark differs from Ark invoice');
      const row = {order_id: orderId, outbound_invoice_id: result.outbound_invoice_id, serial_id: result.serial_id, at: now()};
      fs.appendFileSync(ledger, JSON.stringify(row) + '\n', {mode: 0o600});
      return {outcome: 'created', ...row};
    } catch (error) {
      if (error.stockRejected === true) {
        // Preserve rejection evidence. A crash during this write fails closed on next read.
        const fd = fs.openSync(intent, 'w', 0o600);
        try { fs.writeFileSync(fd, JSON.stringify({order_id: orderId, outcome: 'stock_rejected', rejected_at: now(), error: error.message, payload})); fs.fsyncSync(fd); }
        finally { fs.closeSync(fd); }
        return {outcome: 'waiting_stock', order_id: orderId, reason: error.message};
      }
      error.uncertain = true; throw error;
    }
  } finally {
    if (releaseFence) await releaseFence();
  }
}

export async function requestOkki(auth, base, route, payload, fetchImpl = fetch, signal) {
  assertLegacyTransactions();
  // Read failures may be transient. Never retry a POST whose acceptance is unknown.
  for (let attempt = 0; attempt < (payload ? 1 : 2); attempt++) {
    try {
      signal?.throwIfAborted();
      const token = await auth.getAccessToken();
      signal?.throwIfAborted();
      const response = await fetchImpl(base + route, {method: payload ? 'POST' : 'GET',
        headers: {Authorization: token, ...(payload ? {'Content-Type': 'application/json'} : {})},
        body: payload ? JSON.stringify(payload) : undefined, signal: signal ? AbortSignal.any([signal,AbortSignal.timeout(20000)]) : AbortSignal.timeout(20000)});
      if (response.status === 401 && !payload && attempt === 0) {
        auth.accessToken = null;
        continue;
      }
      const data = await response.json();
      if (!payload && route.startsWith('/v1/invoices/outbound/info?serial_id=') &&
          response.status === 200 && data.code === 404 && data.message === 'Not Found Resource' && !data.data) return null;
      if (!response.ok || data.code !== 200 || !data.data) {
        const message = typeof data.message === 'string' ? data.message.trim() : '';
        const error = new Error('OKKI ' + route.split('?')[0] + ' HTTP=' + response.status + ' code=' + data.code + ' ' + message.slice(0, 500));
        // Narrow, observed business rejection only; unrelated 404s remain uncertain.
        error.stockRejected = !!payload && route === '/v1/invoices/outbound/push' && response.status === 200 && data.code === 404
          && /^Operation Failed\. 序号为\[\d+\]可用库存数量不足$/.test(message) && !data.data?.outbound_invoice_id;
        throw error;
      }
      return data.data;
    } catch (error) {
      if (payload || attempt === 1 || signal?.aborted) throw error;
    }
  }
  throw new Error('OKKI read retry exhausted');
}

export async function loadInvoiceForOrder(conn, orderId) {
  const [invoices] = await conn.query('SELECT i.invoice_no, i.remark FROM ark_invoices i JOIN ark_okki_outbound_tasks t ON t.invoice_id=i.id WHERE t.order_id=?', [orderId]);
  if (invoices.length !== 1) throw new Error('Expected one Ark invoice for outbound task');
  return {invoiceNo: invoices[0].invoice_no, invoiceRemark: invoices[0].remark};
}

export function regenerationDirectory(root, generation) {
  if (!/^[1-9]\d*$/.test(String(generation))) throw new Error('Invalid regeneration sync log ID');
  return path.join(root, 'logs', 'ark-outbound-regenerations', 'sync-' + generation);
}

export function assertRegenerationTask(task, generation) {
  if (!/^[1-9]\d*$/.test(String(generation)) || task?.status !== 'running' ||
      String(task.reason || '').split(' ', 1)[0] !== 'regenerate:' + generation ||
      !/^regenerate:[1-9]\d*(?:\s|$)/.test(String(task.reason || '')) ||
      String(task.latest_sync_log_id) !== String(generation) || task.sync_status !== 'synced' ||
      task.linked_sync_id) throw new Error('Regeneration task or successful sync changed; no creation attempted');
}

export function assertClaimedTask(task, syncLogId, attempt, generation = null) {
  if (!/^[1-9]\d*$/.test(String(syncLogId)) || !/^[1-9]\d*$/.test(String(attempt)) ||
      task?.status !== 'running' || String(task.attempts) !== String(attempt) ||
      String(task.latest_sync_log_id) !== String(syncLogId) || task.sync_status !== 'synced' ||
      task.linked_sync_id || task.order_type === 'presale' ||
      ['cancel_pending', 'cancelled'].includes(task.invoice_status) ||
      (!generation && String(task.reason || '').startsWith('regenerate:'))) {
    throw new Error('Claimed outbound task or successful sync changed; no creation attempted');
  }
  if (generation) assertRegenerationTask(task, generation);
}

async function main() {
  assertLegacyTransactions();
  const root = process.env.OUTBOUND_SCRIPT_DIR || path.dirname(fileURLToPath(import.meta.url));
  const {OkkiAuth, OKKI_CONFIG} = await import('./auth.js');
  const auth = new OkkiAuth();
  const api = (route, payload) => requestOkki(auth, OKKI_CONFIG.baseUrl, route, payload);
  const mysql = await import('mysql2/promise');
  const conn = await mysql.createConnection({host: process.env.ARK_DB_HOST, port: Number(process.env.ARK_DB_PORT || 3306),
    user: process.env.ARK_DB_USER, password: process.env.ARK_DB_PASSWORD, database: process.env.ARK_DB_NAME});
  const parentOwner = process.argv.find(value => value.startsWith('--poller-lock-owner='))?.split('=')[1];
  let releaseExecutor;
  try {
  releaseExecutor = await acquireCreatorFence(conn, parentOwner);
  await assertLegacyMode(conn);
  let knownIds, invoice, generation, invoiceId;
  const claimedSyncLogId = process.argv.find(value => value.startsWith('--claimed-sync-log='))?.split('=')[1];
  const claimedAttempt = process.argv.find(value => value.startsWith('--claimed-attempt='))?.split('=')[1];
  const managedClaim = claimedSyncLogId !== undefined || claimedAttempt !== undefined;
  if (managedClaim && (!claimedSyncLogId || !claimedAttempt)) throw new Error('Incomplete outbound claim; no creation attempted');
  try {
    const schema = process.env.ARK_BUSINESS_DB_NAME;
    if (!/^[A-Za-z0-9_]+$/.test(schema || '')) throw new Error('Invalid business schema');
    const [rows] = await conn.query(`SELECT DISTINCT outbound_invoice_id FROM \`${schema}\`.okki_outbound_record_items WHERE order_id=?`, [process.argv[2]]);
    knownIds = rows.map(row => String(row.outbound_invoice_id));
    invoice = await loadInvoiceForOrder(conn, process.argv[2]);
    const [[task]] = await conn.query(
      `SELECT t.invoice_id, t.status, t.reason, t.attempts, i.sync_status, i.linked_sync_id, i.order_type, i.status AS invoice_status,
              (SELECT MAX(id) FROM ark_invoice_sync_logs WHERE invoice_id=i.id AND success=1 AND action IN ('create','update')) AS latest_sync_log_id
         FROM ark_okki_outbound_tasks t JOIN ark_invoices i ON i.id=t.invoice_id WHERE t.order_id=?`,
      [process.argv[2]]);
    invoiceId = task?.invoice_id;
    if (invoiceId) await assertNoOriginalAttempt(conn, invoiceId);
    const argument = process.argv.find(value => value.startsWith('--regeneration-sync-log='));
    if (argument) {
      generation = argument.slice('--regeneration-sync-log='.length);
      assertRegenerationTask(task, generation);
      // Mirror details of a soft-deleted document remain readable by ID.
      // Only the complete active list can prove whether an outbound exists.
      knownIds = [];
    } else if (String(task?.reason || '').startsWith('regenerate:')) {
      throw new Error('Regeneration generation missing; no creation attempted');
    }
    if (managedClaim) assertClaimedTask(task, claimedSyncLogId, claimedAttempt, generation);
  } finally { /* Keep the advisory executor fence until the creator exits. */ }
  const directory = generation ? regenerationDirectory(root, generation) : root;
  if (generation) fs.mkdirSync(path.join(directory, 'logs'), {recursive: true, mode: 0o700});
  const beforeSubmit = (generation || managedClaim) ? async original => {
    const check = await mysql.createConnection({host: process.env.ARK_DB_HOST, port: Number(process.env.ARK_DB_PORT || 3306),
      user: process.env.ARK_DB_USER, password: process.env.ARK_DB_PASSWORD, database: process.env.ARK_DB_NAME});
    try {
      await assertLegacyMode(check);
      await check.query('START TRANSACTION');
      const [[lockedInvoice]] = await check.query(
        'SELECT id FROM ark_invoices WHERE id=? FOR UPDATE', [invoiceId]);
      if (!lockedInvoice) throw new Error('Claimed invoice missing; no creation attempted');
      const [[current]] = await check.query(
        `SELECT t.status, t.reason, t.attempts, i.sync_status, i.linked_sync_id, i.order_type, i.status AS invoice_status,
                (SELECT MAX(id) FROM ark_invoice_sync_logs WHERE invoice_id=i.id AND success=1 AND action IN ('create','update')) AS latest_sync_log_id
           FROM ark_okki_outbound_tasks t JOIN ark_invoices i ON i.id=t.invoice_id WHERE t.order_id=? FOR UPDATE`,
        [process.argv[2]]);
      if (managedClaim) assertClaimedTask(current, claimedSyncLogId, claimedAttempt, generation);
      else assertRegenerationTask(current, generation);
      const fresh = await api('/v1/invoices/order/info?order_id=' + process.argv[2]);
      assertOrderUnchanged(original, fresh, invoice.invoiceNo, invoice.invoiceRemark);
      return async () => {
        try { await check.query('ROLLBACK'); }
        catch (error) { error.uncertain = true; throw error; }
        finally { await check.end(); }
      };
    } catch (error) {
      try { await check.query('ROLLBACK'); } finally { await check.end(); }
      throw error;
    }
  } : undefined;
  const result = await createOne(process.argv[2], {api, directory, ...invoice, knownIds,
    dryRun: !process.argv.includes('--run'), beforeSubmit, regeneration: Boolean(generation),
    syncLogId: claimedSyncLogId,
    onVacant: process.send ? () => process.send({vacant:process.argv[2]}) : undefined,
    reservations: payload => protectedStock(conn, process.argv[2], {
      nativeReader:nativeStockReader(conn, api, process.env.ARK_BUSINESS_DB_NAME),
      keys:new Set(payload.record_list.map(row=>`${row.product_id}:${row.sku_id}`))})});
  if (['existing','created'].includes(result.outcome) && invoiceId) {
    try {
      const detail=await api('/v1/invoices/outbound/info?outbound_invoice_id='+result.outbound_invoice_id);
      await recordNativeAssociation(conn,invoiceId,process.argv[2],detail,now());
    } catch (error) { error.uncertain = true; throw error; }
  }
  console.log('ARK_OUTBOUND_RESULT=' + JSON.stringify(result));
  } finally { try { if (releaseExecutor) await releaseExecutor(); } finally { await conn.end(); } }
}
if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) {
  main().catch(error => {
    console.error(error.message);
    if (error.failure && !error.uncertain) console.error('ARK_OUTBOUND_FAILURE=' + JSON.stringify(error.failure));
    process.exitCode = error.uncertain ? 3 : 1;
  });
}
