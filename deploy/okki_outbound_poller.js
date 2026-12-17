#!/usr/bin/env node
/**
 * Consume Ark outbound tasks on Singapore; run the managed creator with --run.
 * pending / waiting_stock -> running -> done / skipped / waiting_stock / failed / uncertain.
 * A confirmed existing live outbound (including partial/manual) is skipped.
 * Pre-submit failures retry with backoff, up to five attempts. Ambiguous writes,
 * unproven kills and invalid success envelopes get read-only verification.
 * A MySQL named lock serializes pollers; each task is claimed just before use,
 * and final writes require the same running attempt version.
 * Configuration: .ark-outbound.env (mode 600), ARK_DB_* / ARK_BUSINESS_DB_NAME,
 * OUTBOUND_SCRIPT_DIR, OUTBOUND_BATCH (5), OUTBOUND_MAX_ATTEMPTS (5),
 * OUTBOUND_TIMEOUT_MS (120000), OUTBOUND_LOOP (0), OUTBOUND_INTERVAL_MS (30000).
 * SQL timestamps are Beijing wall time. systemd triggers once per minute.
 */
import { spawn } from 'node:child_process';
import {assertLegacyMode} from './okki_outbound_mode.mjs';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import {createHash} from 'node:crypto';
import {assertNoOriginalAttempt,recordNativeAssociation} from './okki_outbound_stock.mjs';
import {assertLegacyTransactions,regenerationDirectory,requestOkki,verifySubmitted,VerificationLimit} from './okki_outbound_creator.mjs';

const SCRIPT_DIR = path.dirname(fileURLToPath(import.meta.url));

// 轻量 .env 兜底（不覆盖已有进程环境变量），避免强依赖 dotenv
function loadDotenv(file) {
  try {
    const text = fs.readFileSync(file, 'utf8');
    for (const rawLine of text.split(/\r?\n/)) {
      const line = rawLine.trim();
      if (!line || line.startsWith('#')) continue;
      const eq = line.indexOf('=');
      if (eq <= 0) continue;
      const key = line.slice(0, eq).trim();
      let value = line.slice(eq + 1).trim();
      if ((value.startsWith('"') && value.endsWith('"')) || (value.startsWith("'") && value.endsWith("'"))) {
        value = value.slice(1, -1);
      }
      if (!(key in process.env)) process.env[key] = value;
    }
  } catch { /* .env 不存在时全靠进程环境 */ }
}
loadDotenv(path.join(SCRIPT_DIR, '.env'));
loadDotenv(path.join(SCRIPT_DIR, '.ark-outbound.env'));

function num(value, fallback) {
  const n = Math.floor(Number(value));
  return Number.isFinite(n) && n > 0 ? n : fallback;
}

const config = {
  db: {
    host: process.env.ARK_DB_HOST || '127.0.0.1',
    port: num(process.env.ARK_DB_PORT, 3306),
    user: process.env.ARK_DB_USER || '',
    password: process.env.ARK_DB_PASSWORD || '',
    database: process.env.ARK_DB_NAME || '',
    // 与后端一致：北京时间 naive 字符串，禁用驱动侧的时区换算
    dateStrings: true,
  },
  scriptDir: process.env.OUTBOUND_SCRIPT_DIR || SCRIPT_DIR,
  batch: num(process.env.OUTBOUND_BATCH, 5),
  maxAttempts: num(process.env.OUTBOUND_MAX_ATTEMPTS, 5),
  timeoutMs: num(process.env.OUTBOUND_TIMEOUT_MS, 120000),
  loop: process.env.OUTBOUND_LOOP === '1',
  intervalMs: num(process.env.OUTBOUND_INTERVAL_MS, 30000),
};
// running 卡死回收阈值：单订单脚本超时时长 + 5 分钟缓冲
const STALE_RUNNING_MINUTES = Math.ceil(config.timeoutMs / 60000) + 5;

function beijingNow() {
  // 北京墙钟（UTC+8），与后端 beijing_now() 的 naive 落库口径一致
  const d = new Date(Date.now() + 8 * 3600 * 1000);
  return d.toISOString().slice(0, 19).replace('T', ' ');
}

function log(message, extra) {
  const line = `[outbound-poller] ${beijingNow()} ${message}`;
  if (extra !== undefined) {
    console.log(line, typeof extra === 'string' ? extra : JSON.stringify(extra));
  } else {
    console.log(line);
  }
}

// 可认领口径（SELECT 与 UPDATE 共用同一谓词，多实例/回收场景下 UPDATE 复核防绕过）：
//   待执行 / 等待库存满15分钟（不限次数） / 失败未超限且退避到期 / running 卡死（由持久意图保护提交）
export const CLAIMABLE = `(
     status = 'pending'
  OR (status = 'waiting_stock' AND updated_at <= DATE_SUB(?, INTERVAL 15 MINUTE))
  OR (status = 'failed' AND attempts < ? AND updated_at <= DATE_SUB(?, INTERVAL (attempts + 1) * 5 MINUTE))
  OR (status = 'running' AND updated_at <= DATE_SUB(?, INTERVAL ? MINUTE))
)`;

// A Python manual attempt may have lost its ACK before updating task status.
// It is owned by the original fact protocol; legacy must never resend it.
export const NO_ORIGINAL_ATTEMPT = `NOT EXISTS (
  SELECT 1 FROM ark_shipping_operation_events original
  WHERE original.scope='outbound-create-attempt'
    AND original.outbound_record_id=CONCAT('create:',ark_okki_outbound_tasks.invoice_id)
    AND (NOT EXISTS (SELECT 1 FROM ark_shipping_operation_events finish
      WHERE finish.scope='outbound-create-finish'
        AND finish.outbound_record_id=original.outbound_record_id
        AND JSON_UNQUOTE(JSON_EXTRACT(finish.payload,'$.nonce'))=original.request_id)
      OR EXISTS (SELECT 1 FROM ark_shipping_operation_events fact
        WHERE fact.scope='outbound-create-fact'
          AND fact.outbound_record_id=original.outbound_record_id
          AND JSON_UNQUOTE(JSON_EXTRACT(fact.payload,'$.nonce'))=original.request_id
          AND fact.id>(SELECT COALESCE(MAX(finish.id),0) FROM ark_shipping_operation_events finish
            WHERE finish.scope='outbound-create-finish'
              AND finish.outbound_record_id=original.outbound_record_id
              AND JSON_UNQUOTE(JSON_EXTRACT(finish.payload,'$.nonce'))=original.request_id)))
)`;

export async function claimBatch(conn) {
  assertLegacyTransactions();
  const now = beijingNow();
  const [rows] = await conn.query(
    `SELECT id, invoice_id, order_id, attempts, status, reason
       FROM ark_okki_outbound_tasks
      WHERE ${CLAIMABLE} AND ${NO_ORIGINAL_ATTEMPT}
        AND invoice_id IN (SELECT id FROM ark_invoices WHERE linked_sync_id IS NULL AND sync_status='synced' AND status NOT IN ('cancel_pending','cancelled'))
      ORDER BY updated_at, id
      LIMIT ?`,
    [now, config.maxAttempts, now, now, STALE_RUNNING_MINUTES, 1],
  );
  const claimed = [];
  for (const row of rows) {
    // The invoice lock serializes claims against linked-change saves. Recheck
    // the task predicate under that lock before starting an external writer.
    await conn.query('START TRANSACTION');
    try {
      const [[invoice]] = await conn.query(
        "SELECT linked_sync_id, sync_status, status FROM ark_invoices WHERE id=? FOR UPDATE", [row.invoice_id]);
      if (!invoice || invoice.linked_sync_id || invoice.sync_status !== 'synced' || ['cancel_pending','cancelled'].includes(invoice.status)) {
        await conn.query('ROLLBACK');
        continue;
      }
    // 乐观认领：谓词完整复核，只有一处能把行翻成 running（attempts 记认领次数）
    const [result] = await conn.query(
      `UPDATE ark_okki_outbound_tasks
          SET status = 'running', attempts = attempts + 1, updated_at = ?
        WHERE id = ? AND reason <=> ? AND ${CLAIMABLE} AND ${NO_ORIGINAL_ATTEMPT}`,
      [now, row.id, row.reason ?? null, now, config.maxAttempts, now, now, STALE_RUNNING_MINUTES],
    );
    if (result.affectedRows === 1) {
      const [[latest]] = await conn.query(
        "SELECT MAX(id) AS id FROM ark_invoice_sync_logs WHERE invoice_id=? AND success=1 AND action IN ('create','update')", [row.invoice_id]);
      claimed.push({...row, priorStatus: row.status, attempts: Number(row.attempts) + 1,
        claimedSyncLogId: latest?.id ?? null});
    }
      await conn.query('COMMIT');
    } catch (error) {
      await conn.query('ROLLBACK');
      throw error;
    }
  }
  return claimed;
}

export function generationFromReason(reason) {
  return /^regenerate:([1-9]\d*)(?:\s|$)/.exec(reason || '')?.[1] || null;
}

export async function runCreateOutbound(task, generationSyncLogId, lockOwner, settings=config) {
  // A stale running lease can outlive the parent. Never use the normal
  // first-match recovery path for a possibly accepted managed submission.
  if (task.priorStatus === 'running') {
    try {
      const dir = generationSyncLogId ? regenerationDirectory(settings.scriptDir,generationSyncLogId) : settings.scriptDir;
      for (const file of intentFiles(dir,task.order_id)) {
        const saved = JSON.parse(fs.readFileSync(file,'utf8'));
        if (saved.order_id!==task.order_id || saved.outcome!=='stock_rejected') throw Error('Pending intent');
      }
      if (ledgerRows(dir,task.order_id).length) throw Error('Prior success');
    } catch {
      return {code:3,output:'Interrupted submission requires verification'};
    }
  }
  return new Promise((resolve) => {
    const child = spawn(
      process.execPath,
      [path.join(settings.scriptDir, 'okki_outbound_creator.mjs'), String(task.order_id), '--run',
        '--claimed-sync-log=' + String(task.claimedSyncLogId ?? ''),
        '--claimed-attempt=' + String(task.attempts),
        '--poller-lock-owner=' + String(lockOwner),
        ...(generationSyncLogId ? ['--regeneration-sync-log=' + generationSyncLogId] : [])],
      { cwd: settings.scriptDir, env: process.env, stdio:['ignore','pipe','pipe','ipc'] },
    );
    let output = '', timedOut = false, vacant = false;
    child.on('message', message=>{ if (message?.vacant===String(task.order_id)) vacant=true; });
    const onData = (chunk) => {
      output += chunk.toString();
      if (output.length > 64000) output = output.slice(-64000); // 只留尾部，防内存膨胀
    };
    child.stdout.on('data', onData);
    child.stderr.on('data', onData);
    const timer = setTimeout(() => {
      timedOut = child.kill('SIGKILL');
      // Wait for close: never release claim while the killed child might still run.
      output += '\n[outbound-poller] timeout';
    }, settings.timeoutMs);
    child.on('error', (err) => {
      clearTimeout(timer);
      resolve({ code: -1, output: `${output}\n[outbound-poller] spawn error: ${err.message}` });
    });
    child.on('close', (code) => {
      clearTimeout(timer);
      resolve({ code, output, timedOut, vacant });
    });
  });
}

export function resultFromOutput(code, output, orderId) {
  if (code !== 0) return null;
  const lines = output.split(/\r?\n/).filter(line => line.startsWith('ARK_OUTBOUND_RESULT='));
  if (lines.length !== 1) return null;
  try {
    const result = JSON.parse(lines[0].slice('ARK_OUTBOUND_RESULT='.length));
    if (result.outcome === 'waiting_stock') return String(result.order_id) === String(orderId) && typeof result.reason === 'string' && result.reason.length > 0 && !result.outbound_invoice_id ? result : null;
    return ['created', 'existing'].includes(result.outcome) && String(result.order_id) === String(orderId)
      && result.outbound_invoice_id ? result : null;
  } catch { return null; }
}

export async function finishTask(conn, task, status, reason, error = null) {
  const [result] = await conn.query(
    `UPDATE ark_okki_outbound_tasks SET status=?, reason=?, last_error=?, processed_at=?, updated_at=?
     WHERE id=? AND status='running' AND attempts=?`,
    [status, reason, error, beijingNow(), beijingNow(), task.id, task.attempts]);
  if (result.affectedRows !== 1) throw new Error('Task ownership changed: ' + task.id);
}

function changeEvidence(error) {
  const lines = error.split(/\r?\n/).filter(line => line.startsWith('ARK_OUTBOUND_FAILURE='));
  if (lines.length !== 1) return undefined;
  let value;
  try { value = JSON.parse(lines[0].slice('ARK_OUTBOUND_FAILURE='.length)); } catch { return undefined; }
  if (value?.code !== 'order_changed' || !/^[a-f0-9]{64}$/.test(value.before_digest || '') ||
      !/^[a-f0-9]{64}$/.test(value.after_digest || '') || !Array.isArray(value.changed_fields) ||
      !value.changed_fields.length || value.changed_fields.length > 20 ||
      value.changed_fields.some(field => typeof field !== 'string' ||
        !/^(order_id|company_id|currency|exchange_rate|exchange_rate_usd|order_status|removed|handler(?:\.\d+)?|record_list\.\d+(?:\.(order_id|order_record_id|product_id|sku_id|outbound_count|sale_price|product_unit|product_name|product_model|product_cn_name))?)$/.test(field))) return undefined;
  return {code: value.code, changed_fields: value.changed_fields,
    before_digest: value.before_digest, after_digest: value.after_digest};
}

export function failureEvidence(task, error, maxAttempts = config.maxAttempts, previous = null) {
  const failure = changeEvidence(previous ? 'ARK_OUTBOUND_FAILURE=' + JSON.stringify(previous) : error);
  return JSON.stringify({outcome: 'pre_submit_failed', attempts: Number(task.attempts),
    max_attempts: maxAttempts, retry_delay_minutes: (Number(task.attempts) + 1) * 5,
    failure, error: error.slice(-1500)});
}

export async function refreshFailedRetryPolicy(conn, maxAttempts = config.maxAttempts) {
  const [rows] = await conn.query("SELECT id, attempts, last_error FROM ark_okki_outbound_tasks WHERE status='failed'");
  for (const task of rows) {
    let previous;
    try { previous = JSON.parse(task.last_error || ''); } catch { /* Historical plain-text failure. */ }
    if (previous?.outcome === 'pre_submit_failed' && previous.attempts === Number(task.attempts)
        && previous.max_attempts === maxAttempts && previous.retry_delay_minutes === (Number(task.attempts) + 1) * 5) continue;
    const error = previous?.outcome === 'pre_submit_failed' && typeof previous.error === 'string'
      ? previous.error : task.last_error || '';
    // Preserve the backoff clock and never overwrite a concurrent claim/recovery.
    await conn.query(
      `UPDATE ark_okki_outbound_tasks SET last_error=?, updated_at=updated_at
       WHERE id=? AND status='failed' AND attempts=? AND last_error <=> ?`,
      [failureEvidence(task, error, maxAttempts, previous?.failure), task.id, task.attempts, task.last_error]);
  }
}

export async function advanceGeneration(conn, task, generation, status, reason) {
  if (status !== 'waiting_stock' && !(generation && status === 'failed')) return;
  const baseline = generation || task.claimedSyncLogId;
  if (!baseline) return;
  const [[latest]] = await conn.query(
    `SELECT i.sync_status,
            (SELECT MAX(l.id) FROM ark_invoice_sync_logs l WHERE l.invoice_id=i.id AND l.success=1 AND l.action IN ('create','update')) AS id
       FROM ark_invoices i WHERE i.id=?`, [task.invoice_id]);
  if (latest?.sync_status !== 'synced' || !latest.id || BigInt(latest.id) <= BigInt(baseline)) return;
  const [[custom]] = await conn.query(
    `SELECT COUNT(*) AS count FROM ark_invoice_items item
       LEFT JOIN ark_custom_products product ON product.id=item.custom_product_id
      WHERE item.invoice_id=? AND item.item_type='custom'
        AND (product.okki_product_id IS NULL OR product.okki_sku_id IS NULL)`, [task.invoice_id]);
  const skipped = Number(custom?.count || 0) > 0;
  const nextStatus = skipped ? 'skipped' : 'pending';
  const nextReason = skipped ? '含未建品非标行（合并通用产品推送），不自动生成出库单'
    : generation ? `regenerate:${latest.id}` : null;
  await conn.query(
    `UPDATE ark_okki_outbound_tasks SET status=?, reason=?, attempts=0, last_error=NULL, updated_at=?
      WHERE id=? AND status=? AND attempts=? AND reason=?`,
    [nextStatus, nextReason, beijingNow(), task.id, status, task.attempts, reason.slice(0, 255)]);
}

function intentFiles(directory, orderId) {
  if (!/^[1-9]\d*$/.test(orderId)) throw Error('Invalid order identity');
  const folder = path.join(directory,'logs','ark-outbound-intents');
  const base = orderId + '.json';
  let names;
  try { names = fs.readdirSync(folder); }
  catch (error) { if (error.code === 'ENOENT') return []; throw error; }
  const files = names.filter(name=>name===base || name.startsWith(base+'.retry-'));
  return files.map((_,index)=>{
    const name = index ? base+'.retry-'+index : base;
    if (!files.includes(name)) throw Error('Incomplete submission history');
    return path.join(folder,name);
  });
}

function ledgerRows(directory, orderId) {
  let raw;
  try { raw = fs.readFileSync(path.join(directory,'logs','created-outbound.jsonl'),'utf8'); }
  catch (error) { if (error.code === 'ENOENT') return []; throw error; }
  return raw.split('\n').filter(Boolean).map(line=>JSON.parse(line)).filter(row=>{
    if (!/^[1-9]\d*$/.test(String(row.order_id))) throw Error('Invalid ledger');
    return String(row.order_id)===orderId;
  });
}

// The child's preflight message proves live absence and serial vacancy. Only
// inspect durable evidence after close, when the child can no longer submit.
export function retryableTimeout(task, root, {timedOut,vacant}) {
  if (!timedOut || !vacant) return false;
  try {
    const generation = generationFromReason(task.reason);
    const dir = generation ? regenerationDirectory(root,generation) : root;
    return !intentFiles(dir,task.order_id).length && !ledgerRows(dir,task.order_id).length;
  } catch { return false; }
}

function readEvidence(root, task) {
  const generation = generationFromReason(task.reason);
  const sync = String(task.sync_id);
  if (generation && generation !== sync) throw Error('Generation changed');
  // Older pollers discarded the regeneration prefix on uncertain exits.
  const regenerated = regenerationDirectory(root,sync);
  const scoped = intentFiles(regenerated,task.order_id);
  const dir = generation || scoped.length ? regenerated : root;
  const files = dir === root ? intentFiles(root,task.order_id) : scoped;
  if (!files.length) throw Error('No submission intent');
  let saved, digest;
  for (const file of files) {
    const raw = fs.readFileSync(file,'utf8');
    saved = JSON.parse(raw);
    if (saved.order_id !== task.order_id ||
        (file !== files.at(-1) ? saved.outcome !== 'stock_rejected' : saved.outcome !== undefined))
      throw Error('Invalid submission history');
    digest = createHash('sha256').update(raw).digest('hex');
  }
  const payload = saved.payload;
  if (!/^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d$/.test(saved.started_at) ||
      !task.processed_at || saved.started_at > task.processed_at ||
      (saved.sync_log_id !== undefined ? String(saved.sync_log_id)!==sync :
        dir === root && !(saved.started_at > task.synced_at)) ||
      !task.invoice_no || ![task.invoice_no,task.invoice_no+' ['+task.order_id+']'].includes(payload.serial_id) ||
      payload.remark !== (task.remark ?? '')) throw Error('Intent and invoice differ');
  return {payload,digest,orderDigest:saved.order_digest,ledger:ledgerRows(dir,task.order_id)};
}

const VERIFY_TASK = `SELECT t.id,t.invoice_id,t.order_id,t.attempts,t.reason,t.last_error,
    t.processed_at,i.invoice_no,i.remark,l.id AS sync_id,l.created_at AS synced_at
  FROM ark_okki_outbound_tasks t
  JOIN ark_invoices i ON i.id=t.invoice_id AND i.xiaoman_order_id=t.order_id
  JOIN ark_invoice_sync_logs l ON l.id=(SELECT MAX(s.id) FROM ark_invoice_sync_logs s
    WHERE s.invoice_id=i.id AND s.success=1 AND s.action IN ('create','update'))
  WHERE t.status='uncertain' AND i.sync_status='synced' AND i.linked_sync_id IS NULL
    AND i.order_type<>'presale' AND i.status NOT IN ('cancel_pending','cancelled')
    AND (t.reason='See last_error' OR t.reason REGEXP '^regenerate:[1-9][0-9]* See last_error$')`;

async function liveReader(signal) {
  const {OkkiAuth,OKKI_CONFIG} = await import('./auth.js');
  const auth = new OkkiAuth();
  return route=>requestOkki(auth,OKKI_CONFIG.baseUrl,route,undefined,fetch,signal);
}

export async function verifyIdle(conn, root=config.scriptDir, reader) {
  assertLegacyTransactions();
  await assertLegacyMode(conn);
  const now = beijingNow();
  const [candidates] = await conn.query(VERIFY_TASK + `
    AND t.updated_at <= DATE_SUB(?, INTERVAL 15 MINUTE)
    AND COALESCE(JSON_EXTRACT(IF(JSON_VALID(t.last_error),t.last_error,'{}'),'$.auto_checks'),0) < 3
    AND COALESCE(JSON_UNQUOTE(JSON_EXTRACT(IF(JSON_VALID(t.last_error),t.last_error,'{}'),'$.auto_stopped')),'false') <> 'true'
    ORDER BY t.updated_at,t.id`,[now]);
  // Old timeouts without intent stay untouched, even their audit timestamps.
  const task = candidates.find(row=>{
    try {
      const scoped = regenerationDirectory(root,row.sync_id);
      return intentFiles(scoped,row.order_id).length ||
        (!generationFromReason(row.reason) && intentFiles(root,row.order_id).length);
    } catch { return false; }
  });
  if (!task) return false;
  let previous;
  try { previous = JSON.parse(task.last_error); } catch { /* Original creator stderr. */ }
  const count = previous?.auto_checks ?? 0;
  if (previous?.auto_stopped || !Number.isInteger(count) || count<0 || count>=3) return false;
  const checkpoint = JSON.stringify({auto_checks:count+1,checked_at:now,
    error:count ? previous.error : task.last_error});
  // Commit the budget before the first GET, including interrupted checks.
  const [claim] = await conn.query(`UPDATE ark_okki_outbound_tasks SET last_error=?,updated_at=?
    WHERE id=? AND status='uncertain' AND attempts=? AND reason=? AND last_error <=> ?`,
    [checkpoint,now,task.id,task.attempts,task.reason,task.last_error]);
  if (claim.affectedRows !== 1) return false;
  task.last_error = checkpoint;
  const recordFailure = async (reason,stopped=false) => {
    // Never copy supplier bodies, headers or driver exceptions to diagnostics.
    const failure = JSON.stringify({...JSON.parse(checkpoint),check_reason:reason,auto_stopped:stopped});
    const [saved] = await conn.query(`UPDATE ark_okki_outbound_tasks SET last_error=?,updated_at=updated_at
      WHERE id=? AND status='uncertain' AND attempts=? AND reason=? AND last_error=?`,
      [failure,task.id,task.attempts,task.reason,checkpoint]);
    const state = saved.affectedRows===1 ? 'remains uncertain' : 'changed, skipped failure write';
    log(`task#${task.id} ${state} after check ${count+1}: ${reason}`);
    return false;
  };
  const cancel = new AbortController();
  let detail, evidence, deadline;
  let stage = 'Original outbound attempt not cleared';
  try {
    await assertNoOriginalAttempt(conn,task.invoice_id);
    stage = 'Invalid or changed submission evidence';
    evidence = readEvidence(root,task);
    stage = 'Reader initialization failed';
    deadline = AbortSignal.timeout(120000);
    const expired = new Promise((_,reject)=>deadline.addEventListener('abort',()=>reject(deadline.reason),{once:true}));
    const signal = AbortSignal.any([deadline,cancel.signal]);
    const read = reader || await Promise.race([expired,liveReader(signal)]);
    let requests = 0;
    detail = await Promise.race([expired,verifySubmitted(async route=>{
      deadline.throwIfAborted();
      if (++requests>520) throw Error('Verification budget exhausted');
      const target = route.includes('serial_id=') ? 'Serial' : route.includes('/order/') ? 'Order'
        : route.includes('/list?') ? 'Active list' : 'Outbound detail';
      stage = target+' read failed';
      const data = await read(route);
      stage = target+' missing or inconsistent';
      return data;
    },task.order_id,evidence.payload,evidence.orderDigest)]);
    deadline.throwIfAborted();
    stage = 'Ledger differs';
    if (evidence.ledger.some(row=>String(row.outbound_invoice_id)!==String(detail.outbound_invoice_id) ||
        row.serial_id!==detail.serial_id)) throw Error('Ledger differs');
  } catch (error) {
    if (error instanceof VerificationLimit) return recordFailure(error.message,true);
    if (deadline?.aborted) return recordFailure('Verification deadline exceeded');
    const known = ['Submitted serial not found','Submitted serial is not active','No matching active outbound',
      'Multiple active outbounds','Outbound header differs','Outbound lines differ','Active outbounds changed',
      'Submitted order changed','Order customer changed','Verification budget exhausted','Incomplete outbound association',
      'Outbound list count changed','Outbound pagination repeated','Incomplete outbound pagination'];
    return recordFailure(known.includes(error?.message) ? error.message : stage);
  } finally {
    // A failed detail read must also stop its siblings and any pending retries.
    cancel.abort();
  }
  assertLegacyTransactions();
  await assertLegacyMode(conn);
  await conn.query('START TRANSACTION');
  try {
    await conn.query('SELECT id FROM ark_invoices WHERE id=? FOR UPDATE',[task.invoice_id]);
    const [[current]] = await conn.query(VERIFY_TASK+' AND t.id=? FOR UPDATE',[task.id]);
    if (!current || Object.keys(task).some(key=>current[key]!==task[key]) ||
        JSON.stringify(readEvidence(root,current))!==JSON.stringify(evidence)) {
      log(`task#${task.id} verification discarded: task, invoice or evidence changed`);
      await conn.query('ROLLBACK');
      return false;
    }
    await assertNoOriginalAttempt(conn,task.invoice_id);
    const at = beijingNow();
    const reason = `auto-verified sync=${task.sync_id} outbound=${detail.outbound_invoice_id} check=${count+1} intent_sha256=${evidence.digest}`;
    const [result] = await conn.query(`UPDATE ark_okki_outbound_tasks SET status='done',reason=?,last_error=NULL,processed_at=?,updated_at=?
      WHERE id=? AND status='uncertain' AND attempts=? AND reason=? AND last_error=?`,
      [reason,at,at,task.id,task.attempts,task.reason,checkpoint]);
    if (result.affectedRows !== 1) {
      await conn.query('ROLLBACK');
      return false;
    }
    await recordNativeAssociation(conn,task.invoice_id,task.order_id,detail,at);
    await conn.query('COMMIT');
    log(`task#${task.id} ${reason}`);
    return true;
  } catch (error) {
    await conn.query('ROLLBACK');
    throw error;
  }
}

export async function runOnce(conn) {
  await refreshFailedRetryPolicy(conn);
  let ok = 0, failed = 0;
  for (let n = 0; n < config.batch; n++) {
    // Claim immediately before execution; never lease a waiting batch.
    await assertLegacyMode(conn);
    const [[owner]] = await conn.query('SELECT CONNECTION_ID() AS id');
    const [task] = await claimBatch(conn);
    if (!task) break;
    log(`start task#${task.id} order=${task.order_id} attempt=${task.attempts}`);
    const generation = generationFromReason(task.reason);
    const execution = await runCreateOutbound(task, generation, owner.id);
    const {code, output} = execution;
    const result = retryableTimeout(task,config.scriptDir,execution)
      ? {outcome:'waiting_stock',order_id:task.order_id,reason:'Pre-submit timeout after confirmed outbound and serial vacancy'}
      : resultFromOutput(code, output, task.order_id);
    if (result) {
      const status = result.outcome === 'waiting_stock' ? 'waiting_stock' : result.outcome === 'existing' ? 'skipped' : 'done';
      const reason = (generation && status === 'waiting_stock' ? `regenerate:${generation} ` : '') +
        (status === 'waiting_stock' ? result.reason : `${result.outcome}: ${result.serial_id || result.outbound_invoice_id}`);
      const storedReason = reason.slice(0, 255);
      await finishTask(conn, task, status, storedReason, status === 'waiting_stock' ? JSON.stringify(result).slice(-1500) : null);
      await advanceGeneration(conn, task, generation, status, storedReason);
      ok++;
      log(`task#${task.id} ${status}`, result);
    } else {
      const status = code === 1 && !execution.timedOut ? (task.priorStatus === 'waiting_stock' ? 'waiting_stock' : 'failed') : 'uncertain';
      const reason = (generation ? `regenerate:${generation} ` : '') + 'See last_error';
      await finishTask(conn, task, status, reason,
        status === 'failed' ? failureEvidence(task, `exit=${code}\n${output}`)
          : `exit=${code}\n${output}`.slice(-1500));
      if (status !== 'uncertain') await advanceGeneration(conn, task, generation, status, reason);
      failed++;
      log(`task#${task.id} ${status}`, output.slice(-500));
    }
  }
  if (!ok && !failed) await verifyIdle(conn);
  return {ok, failed};
}

async function main() {
  assertLegacyTransactions();
  if (!config.db.user || !config.db.database) {
    console.error('[outbound-poller] ARK_DB_USER / ARK_DB_NAME 未配置，退出');
    process.exit(2);
  }
  log(`config: db=${config.db.host}:${config.db.port}/${config.db.database} scriptDir=${config.scriptDir} `
    + `batch=${config.batch} maxAttempts=${config.maxAttempts} timeoutMs=${config.timeoutMs} loop=${config.loop}`);
  const mysql = await import('mysql2/promise');
  const conn = await mysql.createConnection(config.db);
  let totalFailed = 0;
  try {
    do {
      const [[lock]] = await conn.query("SELECT GET_LOCK('ark-okki-outbound-poller', 0) AS acquired");
      if (Number(lock.acquired) === 1) {
        try {
          const { ok, failed } = await runOnce(conn);
          totalFailed = failed;
          if (!config.loop && ok === 0 && failed === 0) log('no claimable tasks');
        } finally {
          const [[released]] = await conn.query("SELECT RELEASE_LOCK('ark-okki-outbound-poller') AS released");
          if (released.released !== 1) throw Error('Outbound executor fence release is unconfirmed');
        }
      } else log('another executor owns the lock');
      if (config.loop) await new Promise((r) => setTimeout(r, config.intervalMs));
    } while (config.loop);
  } finally {
    await conn.end();
  }
  process.exit(totalFailed > 0 ? 1 : 0);
}

if (process.argv[1] && path.resolve(process.argv[1]) === fileURLToPath(import.meta.url)) main().catch((err) => {
  console.error(`[outbound-poller] fatal: ${err && err.stack ? err.stack : err}`);
  process.exit(1);
});
