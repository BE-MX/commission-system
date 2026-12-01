import 'dotenv/config';
import { readFile, writeFile, mkdir, rename } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { dirname } from 'node:path';
import { OkkiAuth, OKKI_CONFIG } from './auth.js';
import pool, { closePool } from './db.js';

const auth = new OkkiAuth();
const PAGE_SIZE = 200;           // 大页：页数减半（原100→200）
const FETCH_CONCURRENCY = 8;     // API 并发拉取页数
const UPSERT_BATCH = 500;        // 每批 UPSERT 条数（攒批提交）

// 归属 JSON 的非空数组是私海范围的唯一判据；无效或空归属不属于私海。
const PRIVATE_OWNER_SQL = `CASE WHEN JSON_VALID(owner_user_ids)
  THEN JSON_TYPE(owner_user_ids) = 'ARRAY' AND JSON_LENGTH(owner_user_ids) > 0
  ELSE FALSE END`;
const PRIVATE_DETAIL_CURSOR = fileURLToPath(new URL('./logs/customer-private-detail-cursor.json', import.meta.url));

async function readPrivateDetailCursor() {
  try {
    const { lastId } = JSON.parse(await readFile(PRIVATE_DETAIL_CURSOR, 'utf8'));
    if (!Number.isSafeInteger(lastId) || lastId < 0) throw new Error('私海补档游标无效');
    return lastId;
  } catch (err) {
    if (err.code === 'ENOENT') return 0;
    throw err;
  }
}

async function savePrivateDetailCursor(lastId) {
  await mkdir(dirname(PRIVATE_DETAIL_CURSOR), { recursive: true });
  const temporary = `${PRIVATE_DETAIL_CURSOR}.tmp`;
  await writeFile(temporary, JSON.stringify({ lastId }), 'utf8');
  await rename(temporary, PRIVATE_DETAIL_CURSOR);
}

// ============================================================
// 带超时的 fetch：防止 Okki API 网络挂起导致进程永久卡死
// （根因：裸 fetch 无 AbortController 超时，TCP 挂起时无输出、CPU 0）
// ============================================================
const FETCH_TIMEOUT_MS = 30000;   // 单次 API 请求超时 30s
async function fetchWithTimeout(url, options = {}, timeoutMs = FETCH_TIMEOUT_MS) {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    return await fetch(url, { ...options, signal: controller.signal });
  } catch (err) {
    if (err.name === 'AbortError') {
      throw new Error(`API 请求超时 (${timeoutMs}ms): ${url}`);
    }
    throw err;
  } finally {
    clearTimeout(timer);
  }
}

// ============================================================
// 国家代码 → 地区 映射
// ============================================================
const COUNTRY_REGION_MAP = {
  // 亚洲
  CN: '亚洲', JP: '亚洲', KR: '亚洲', IN: '亚洲', TH: '亚洲', VN: '亚洲',
  MY: '亚洲', SG: '亚洲', ID: '亚洲', PH: '亚洲', MM: '亚洲', KH: '亚洲',
  LA: '亚洲', BD: '亚洲', LK: '亚洲', NP: '亚洲', PK: '亚洲', AF: '亚洲',
  IQ: '亚洲', IR: '亚洲', SA: '亚洲', AE: '亚洲', QA: '亚洲', KW: '亚洲',
  OM: '亚洲', BH: '亚洲', YE: '亚洲', JO: '亚洲', LB: '亚洲', SY: '亚洲',
  IL: '亚洲', PS: '亚洲', TR: '亚洲', GE: '亚洲', AM: '亚洲', AZ: '亚洲',
  KZ: '亚洲', UZ: '亚洲', TM: '亚洲', KG: '亚洲', TJ: '亚洲', MN: '亚洲',
  TW: '亚洲', HK: '亚洲', MO: '亚洲', BN: '亚洲', TL: '亚洲', MV: '亚洲',
  BT: '亚洲',
  // 北美洲
  US: '北美洲', CA: '北美洲', MX: '北美洲', GT: '北美洲', BZ: '北美洲',
  HN: '北美洲', SV: '北美洲', NI: '北美洲', CR: '北美洲', PA: '北美洲',
  CU: '北美洲', JM: '北美洲', HT: '北美洲', DO: '北美洲', PR: '北美洲',
  TT: '北美洲', BB: '北美洲', BS: '北美洲', AG: '北美洲', DM: '北美洲',
  GD: '北美洲', KN: '北美洲', LC: '北美洲', VC: '北美洲', GP: '北美洲',
  MQ: '北美洲', AW: '北美洲', CW: '北美洲', VI: '北美洲', KY: '北美洲',
  BM: '北美洲', TC: '北美洲',
  // 南美洲
  BR: '南美洲', AR: '南美洲', CL: '南美洲', CO: '南美洲', PE: '南美洲',
  VE: '南美洲', EC: '南美洲', BO: '南美洲', PY: '南美洲', UY: '南美洲',
  GY: '南美洲', SR: '南美洲', GF: '南美洲', FK: '南美洲',
  // 欧洲
  GB: '欧洲', DE: '欧洲', FR: '欧洲', IT: '欧洲', ES: '欧洲', PT: '欧洲',
  NL: '欧洲', BE: '欧洲', AT: '欧洲', CH: '欧洲', SE: '欧洲', NO: '欧洲',
  DK: '欧洲', FI: '欧洲', IE: '欧洲', PL: '欧洲', CZ: '欧洲', SK: '欧洲',
  HU: '欧洲', RO: '欧洲', BG: '欧洲', HR: '欧洲', SI: '欧洲', RS: '欧洲',
  BA: '欧洲', ME: '欧洲', MK: '欧洲', AL: '欧洲', GR: '欧洲', CY: '欧洲',
  MT: '欧洲', LU: '欧洲', LI: '欧洲', MC: '欧洲', AD: '欧洲', SM: '欧洲',
  VA: '欧洲', IS: '欧洲', EE: '欧洲', LV: '欧洲', LT: '欧洲', UA: '欧洲',
  BY: '欧洲', MD: '欧洲', RU: '欧洲', XK: '欧洲',
  // 非洲
  ZA: '非洲', NG: '非洲', KE: '非洲', EG: '非洲', MA: '非洲', GH: '非洲',
  TZ: '非洲', ET: '非洲', UG: '非洲', CM: '非洲', CI: '非洲', SN: '非洲',
  ZW: '非洲', ZM: '非洲', MZ: '非洲', AO: '非洲', BW: '非洲', NA: '非洲',
  MW: '非洲', RW: '非洲', MG: '非洲', MU: '非洲', TN: '非洲', DZ: '非洲',
  LY: '非洲', SD: '非洲', SS: '非洲', CD: '非洲', CG: '非洲', GA: '非洲',
  GQ: '非洲', TD: '非洲', NE: '非洲', ML: '非洲', BF: '非洲', BJ: '非洲',
  TG: '非洲', GN: '非洲', SL: '非洲', LR: '非洲', GM: '非洲', GW: '非洲',
  CV: '非洲', ST: '非洲', SC: '非洲', DJ: '非洲', SO: '非洲', ER: '非洲',
  BI: '非洲', KM: '非洲', LS: '非洲', SZ: '非洲', CF: '非洲', RE: '非洲',
  YT: '非洲',
  // 大洋洲
  AU: '大洋洲', NZ: '大洋洲', FJ: '大洋洲', PG: '大洋洲', WS: '大洋洲',
  TO: '大洋洲', VU: '大洋洲', SB: '大洋洲', KI: '大洋洲', FM: '大洋洲',
  MH: '大洋洲', PW: '大洋洲', TV: '大洋洲', NR: '大洋洲', GU: '大洋洲',
  NC: '大洋洲', PF: '大洋洲', CK: '大洋洲', NU: '大洋洲', AS: '大洋洲',
};

function getRegion(countryCode) {
  if (!countryCode) return null;
  return COUNTRY_REGION_MAP[countryCode.toUpperCase()] || '其他';
}

// ============================================================
// Step 1: 列表接口同步基础数据
// ============================================================
async function fetchCompanyPage(token, startIndex) {
  const url = `${OKKI_CONFIG.baseUrl}/v1/company/list?count=${PAGE_SIZE}&start_index=${startIndex}&all=1`;
  const res = await fetchWithTimeout(url, { headers: { Authorization: token } });
  if (res.status === 401) throw Object.assign(new Error(`HTTP 401`), { is401: true });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const data = await res.json();
  if (data.code !== 200) throw new Error(`接口错误: ${data.message}`);
  return data.data;
}

async function writeListBatch(items, conn) {
  if (!items.length) return;
  // 复用调用方传入的连接（避免每页重新获取公网连接）；
  // 未传入时（列表模式）自行获取。
  const useConn = conn || await pool.getConnection();
  const own = !conn;
  try {
    // 锁等待/死锁重试：私海归属与档案任务可能写到同一客户行，
    // 偶发行锁等待超时会让整批（进而整轮）失败；upsert 是幂等的，直接重试即可。
    const MAX_ATTEMPTS = 3;
    for (let attempt = 1; ; attempt++) {
      try {
        await useConn.beginTransaction();
        for (const c of items) {
          await useConn.query(
            `INSERT INTO customer_info
              (company_id, company_name, short_name, serial_id, archive_type,
               create_time, update_time)
             VALUES (?,?,?,?,?,?,?)
             ON DUPLICATE KEY UPDATE
               company_name=CASE WHEN company_name IS NULL OR TRIM(company_name) = '' THEN VALUES(company_name) ELSE company_name END,
               short_name=VALUES(short_name),
               serial_id=VALUES(serial_id),
               archive_type=VALUES(archive_type),
               update_time=VALUES(update_time)`,
            [
              c.company_id,
              c.name,
              c.short_name || null,
              c.serial_id || null,
              c.archive_type ?? null,
              c.create_time || null,
              c.update_time || null,
            ]
          );
        }
        await useConn.commit();
        break;
      } catch (err) {
        await useConn.rollback().catch(() => {});
        const retriable = err.code === 'ER_LOCK_WAIT_TIMEOUT' || err.code === 'ER_LOCK_DEADLOCK';
        if (!retriable || attempt >= MAX_ATTEMPTS) throw err;
        console.warn(`  ⚠️ ${err.code}，第 ${attempt} 次重试本批（${items.length} 条）...`);
        await new Promise(r => setTimeout(r, 1000 * attempt));
      }
    }
  } finally {
    if (own) useConn.release();
    // 若为外部传入连接，交给调用方统一 release/下次复用
  }
}

async function syncList() {
  console.log('📋 Step 1: 同步客户列表基础数据...');
  let token = await auth.getAccessToken();

  const first = await fetchCompanyPage(token, 1);
  const total = first.totalItem;
  const pages = Math.ceil(total / PAGE_SIZE);
  console.log(`📦 共 ${total} 个客户，${pages} 页`);

  // 复用单个连接 + 攒批 UPSERT
  const conn = await pool.getConnection();
  let synced = 0;
  let batch = []; // 攒批缓冲

  const flush = async () => {
    if (batch.length === 0) return;
    await writeListBatch(batch, conn); // 复用 conn
    synced += batch.length;
    batch = [];
  };

  try {
    const firstList = first.list || [];
    batch.push(...firstList);
    if (batch.length >= UPSERT_BATCH) await flush();

    // 并发分片拉取（每片 FETCH_CONCURRENCY 页）
    for (let start = 2; start <= pages; start += FETCH_CONCURRENCY) {
      const end = Math.min(start + FETCH_CONCURRENCY - 1, pages);
      const jobs = [];
      for (let idx = start; idx <= end; idx++) jobs.push(idx);

      // 并发拉取本片
      const results = await Promise.allSettled(jobs.map(idx => fetchCompanyPage(token, idx)));
      // 401 处理：刷新 token 并重试失败的页；其他错误上抛
      const retryIdx = [];
      for (let i = 0; i < results.length; i++) {
        if (results[i].status === 'fulfilled') continue;
        if (results[i].reason.is401) {
          retryIdx.push(i);
        } else {
          throw results[i].reason;
        }
      }
      if (retryIdx.length > 0) {
        console.log(`  🔄 Token 已过期，刷新后重试 ${retryIdx.length} 页`);
        auth.accessToken = null;
        token = await auth.getAccessToken();
        const retryJobs = retryIdx.map(i => fetchCompanyPage(token, jobs[i]));
        const retryResults = await Promise.allSettled(retryJobs);
        for (let k = 0; k < retryIdx.length; k++) {
          const rr = retryResults[k];
          if (rr.status === 'rejected') throw rr.reason;
          results[retryIdx[k]] = rr;
        }
      }
      // 按 jobs 顺序收集
      const lists = [];
      for (let i = 0; i < results.length; i++) {
        lists.push(results[i].status === 'fulfilled' ? (results[i].value.list || []) : []);
      }

      for (const list of lists) {
        if (list.length === 0) continue;
        batch.push(...list);
        if (batch.length >= UPSERT_BATCH) await flush();
      }

      // 每 400 页刷新 Token
      if (end % 400 === 0) {
        token = await auth.getAccessToken();
      }
      if (end % 200 === 0) {
        console.log(`  进度: ${end}/${pages} 页，已写入 ${synced + batch.length} 条`);
      }
    }

    await flush(); // 收尾
  } finally {
    conn.release();
  }

  console.log(`✅ 列表同步完成，共写入 ${synced} 条`);
}

// ============================================================
// Step 2: 详情接口补充国家/地区/联系信息
// ============================================================
async function fetchCompanyDetail(token, companyId) {
  const url = `${OKKI_CONFIG.baseUrl}/v1/company/info?company_id=${companyId}`;
  const res = await fetchWithTimeout(url, { headers: { Authorization: token } });
  if (res.status === 401) throw Object.assign(new Error(`HTTP 401`), { is401: true });
  if (!res.ok) throw new Error(`HTTP ${res.status}`);
  const data = await res.json();
  if (data.code !== 200) {
    console.warn(`  ⚠️ company_id=${companyId} 详情获取失败: ${data.message}`);
    return null;
  }
  return data.data;
}

async function updateDetail(detail, fillMissingBase = false) {
  if (!detail) return;
  const detailName = typeof detail.name === 'string' ? detail.name.trim() : '';
  const companyName = detailName && detailName.length <= 255 ? detailName : null;
  const countryCode = detail.country || null;
  const region = getRegion(countryCode);

  // 从 customers 数组中提取所有非空邮箱，去重后逗号拼接
  let email = null;
  if (Array.isArray(detail.customers) && detail.customers.length > 0) {
    const emails = detail.customers
      .map(c => c.email)
      .filter(e => e && e.trim())
      .map(e => e.trim().toLowerCase());
    const unique = [...new Set(emails)];
    if (unique.length > 0) {
      email = unique.join(',');
    }
  }

  await pool.query(
    `UPDATE customer_info SET
       company_name = COALESCE(?, company_name),
       ${fillMissingBase ? `serial_id = COALESCE(serial_id, ?),
       archive_type = COALESCE(archive_type, ?),
       create_time = COALESCE(create_time, ?),
       update_time = COALESCE(update_time, ?),` : ''}
       short_name = COALESCE(?, short_name),
       country_code = ?,
       country_name = ?,
       region = ?,
       province = ?,
       city = ?,
       address = ?,
       timezone = ?,
       homepage = ?,
       email = ?,
       biz_type = ?,
       star = ?,
       intention_level = ?,
       annual_procurement = ?,
       origin = ?,
       origin_name = ?,
       trail_status_name = ?,
       detail_synced = 1
     WHERE company_id = ?`,
    [
      companyName,
      ...(fillMissingBase ? [
        detail.serial_id || null,
        detail.archive_type ?? null,
        detail.create_time || null,
        detail.update_time || null,
      ] : []),
      detail.short_name || null,
      countryCode,
      detail.country_name || null,
      region,
      detail.province || null,
      detail.city || null,
      detail.address || null,
      detail.timezone || null,
      detail.homepage || null,
      email,
      detail.biz_type || null,
      detail.star ?? 0,
      detail.intention_level ?? 0,
      detail.annual_procurement ?? 0,
      detail.origin ?? null,
      detail.origin_name || null,
      detail.trail_status_name || null,
      detail.company_id,
    ]
  );
}

// ============================================================
// Step 2.5: 同步联系人到 customer_contacts + customer_contact_socials
// ============================================================
async function syncContacts(detail) {
  if (!detail || !Array.isArray(detail.customers) || detail.customers.length === 0) return;

  for (const c of detail.customers) {
    // 解析电话
    let tel = null;
    let telAreaCode = null;
    if (Array.isArray(c.tel_list) && c.tel_list.length > 0) {
      const first = c.tel_list[0];
      if (Array.isArray(first) && first.length >= 2) {
        telAreaCode = first[0] || null;
        tel = first[1] || null;
      }
    }

    // UPSERT 联系人
    await pool.query(
      `INSERT INTO customer_contacts
        (company_id, customer_id, name, email, gender, post, post_grade,
         tel, tel_area_code, tel_list, remark, birth, is_main)
       VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
       ON DUPLICATE KEY UPDATE
         name = VALUES(name),
         email = VALUES(email),
         gender = VALUES(gender),
         post = VALUES(post),
         post_grade = VALUES(post_grade),
         tel = VALUES(tel),
         tel_area_code = VALUES(tel_area_code),
         tel_list = VALUES(tel_list),
         remark = VALUES(remark),
         birth = VALUES(birth),
         is_main = VALUES(is_main)`,
      [
        c.company_id,
        c.customer_id,
        c.name || null,
        c.email || null,
        c.gender ?? 0,
        c.post || null,
        c.post_grade ?? 0,
        tel,
        telAreaCode,
        c.tel_list && c.tel_list.length > 0 ? JSON.stringify(c.tel_list) : null,
        c.remark || null,
        c.birth || null,
        c.main_customer_flag ?? 0,
      ]
    );

    // 同步社交平台信息
    if (Array.isArray(c.contact) && c.contact.length > 0) {
      // 先删旧数据再插入（保持最新）
      await pool.query(
        'DELETE FROM customer_contact_socials WHERE customer_id = ?',
        [c.customer_id]
      );
      for (const social of c.contact) {
        if (social.type && social.value) {
          await pool.query(
            `INSERT INTO customer_contact_socials (customer_id, platform, value)
             VALUES (?, ?, ?)`,
            [c.customer_id, social.type, social.value]
          );
        }
      }
    }
  }
}

async function fetchCompanyDetailWithRetry(companyId) {
  let token = await auth.getAccessToken();
  try {
    return await fetchCompanyDetail(token, companyId);
  } catch (err) {
    if (err.is401) {
      console.log(`  🔄 Token 已过期，正在刷新...`);
      auth.accessToken = null;
      token = await auth.getAccessToken();
      return await fetchCompanyDetail(token, companyId);
    }
    throw err;
  }
}

async function syncDetails(batchSize = 50) {
  console.log('\n🔍 Step 2: 补充客户详情（国家/地区）...');

  // 查找未同步详情的记录
  const [rows] = await pool.query(
    `SELECT company_id FROM customer_info WHERE detail_synced = 0 AND NOT (${PRIVATE_OWNER_SQL}) ORDER BY id LIMIT ?`,
    [batchSize]
  );

  if (rows.length === 0) {
    console.log('✅ 非私海待补客户详情已同步完毕，私海缺档由增量任务补齐');
    return 0;
  }

  // 获取总待同步数
  const [[{ pending }]] = await pool.query(
    `SELECT COUNT(*) as pending FROM customer_info WHERE detail_synced = 0 AND NOT (${PRIVATE_OWNER_SQL})`
  );
  console.log(`📦 待同步详情: ${pending} 条，本批处理 ${rows.length} 条`);

  let done = 0;
  let errors = 0;

  for (const row of rows) {
    try {
      const detail = await fetchCompanyDetailWithRetry(row.company_id);
      await updateDetail(detail);
      await syncContacts(detail);
      done++;
    } catch (err) {
      console.warn(`  ❌ ${row.company_id}: ${err.message}`);
      errors++;
      // 标记为已同步避免无限重试
      await pool.query(
        `UPDATE customer_info SET detail_synced = -1 WHERE company_id = ? AND detail_synced = 0 AND NOT (${PRIVATE_OWNER_SQL})`,
        [row.company_id]
      );
    }

    if (done % 100 === 0) {
      console.log(`  进度: ${done}/${rows.length}`);
    }
    // 控速：每个请求间隔 50ms
    await new Promise(r => setTimeout(r, 50));
  }

  console.log(`✅ 本批完成: 成功 ${done}，失败 ${errors}，剩余 ${pending - rows.length}`);
  return pending - rows.length;
}

// ============================================================
// 增量同步（每 5 分钟一次）
// 通过 start_time + time_type=2 只拉取最近更新的客户
// ============================================================
async function ensureStateTable() {
  await pool.query(`
    CREATE TABLE IF NOT EXISTS sync_state (
      id INT AUTO_INCREMENT PRIMARY KEY,
      entity VARCHAR(50) NOT NULL UNIQUE,
      last_cursor DATETIME NULL,
      updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
  `);
}

async function getLastCursor() {
  const [[row]] = await pool.query(
    `SELECT last_cursor FROM sync_state WHERE entity = 'customer'`
  );
  return row?.last_cursor || null;
}

async function saveLastCursor(cursor) {
  await pool.query(
    `INSERT INTO sync_state (entity, last_cursor) VALUES ('customer', ?)
     ON DUPLICATE KEY UPDATE last_cursor = VALUES(last_cursor)`,
    [cursor]
  );
}

// 拉取某个时间点之后新增/更新的客户列表（分页）
async function fetchCompaniesSince(token, sinceTime, extraDelay = 30) {
  const items = [];
  let startIndex = 1;
  let hasMore = true;
  // 兼容 Date 对象（mysql2 会把 DATETIME 反序列化为 Date）或字符串
  const fmt = dt => {
    const pad = n => String(n).padStart(2, '0');
    return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())} ${pad(dt.getHours())}:${pad(dt.getMinutes())}:${pad(dt.getSeconds())}`;
  };
  const sinceStr = Object.prototype.toString.call(sinceTime) === '[object Date]'
    ? fmt(sinceTime)
    : String(sinceTime);

  while (hasMore) {
    const url = new URL(`${OKKI_CONFIG.baseUrl}/v1/company/list`);
    url.searchParams.set('count', PAGE_SIZE);
    url.searchParams.set('start_index', startIndex);
    url.searchParams.set('all', '1');
    url.searchParams.set('start_time', sinceStr);
    url.searchParams.set('time_type', '2'); // 2=按 update_time 过滤

    const res = await fetch(url.toString(), { headers: { Authorization: token } });
    if (res.status === 401) throw Object.assign(new Error(`HTTP 401`), { is401: true });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    if (data.code !== 200) throw new Error(`接口错误: ${data.message}`);

    const list = data.data?.list || [];
    items.push(...list);

  // 过滤掉由于 start_time 边界月份/日期重复而可能落后的记录（防御）
    hasMore = list.length === PAGE_SIZE;
    startIndex++;
    await new Promise(r => setTimeout(r, extraDelay));
  }

  return items;
}

// 负责人同步新插入的最小镜像可能早于增量时间窗口，单独有界补齐。
// 只处理已归属私海的缺档，不扫描全部历史待补详情；失败保留 0 供下轮重试。
async function syncPrivateMissingDetails(batchSize = 50) {
  const cursor = await readPrivateDetailCursor();
  const [rows] = await pool.query(
    `SELECT id, company_id FROM customer_info
     WHERE detail_synced = 0 AND (${PRIVATE_OWNER_SQL}) AND id > ?
     ORDER BY id ASC LIMIT ?`,
    [cursor, batchSize]
  );
  // 越过末尾后回绕，单轮最多 batchSize 条，且不会在本轮重复处理。
  if (cursor > 0 && rows.length < batchSize) {
    const [wrapped] = await pool.query(
      `SELECT id, company_id FROM customer_info
       WHERE detail_synced = 0 AND (${PRIVATE_OWNER_SQL}) AND id <= ?
       ORDER BY id ASC LIMIT ?`,
      [cursor, batchSize - rows.length]
    );
    rows.push(...wrapped);
  }
  let done = 0, failed = 0;
  for (const row of rows) {
    try {
      const detail = await fetchCompanyDetailWithRetry(row.company_id);
      if (!detail || String(detail.company_id) !== String(row.company_id)) {
        throw new Error('客户详情为空或客户编号不匹配');
      }
      // 联系人完成后才标记档案完成，失败不会永久跳过。
      await syncContacts(detail);
      await updateDetail(detail, true);
      done++;
    } catch (err) {
      console.warn(`  ❌ ${row.company_id} 私海缺档补齐失败: ${err.message}`);
      failed++;
    }
    // 成功与失败都向前推进，下轮越过故障记录；回绕后仍可重试。
    await savePrivateDetailCursor(Number(row.id));
    await new Promise(r => setTimeout(r, 50));
  }
  console.log(`  私海缺档补齐：成功 ${done}，失败 ${failed}`);
  return { done, failed };
}

// 增量同步主流程
async function syncIncremental(extraMinutes = 60) {
  await ensureStateTable();

  // 统一格式化为 Okki API 期望的 YYYY-MM-DD HH:mm:ss
  const fmt = dt => {
    const pad = n => String(n).padStart(2, '0');
    return `${dt.getFullYear()}-${pad(dt.getMonth() + 1)}-${pad(dt.getDate())} ${pad(dt.getHours())}:${pad(dt.getMinutes())}:${pad(dt.getSeconds())}`;
  };
  const cn = () => new Date(new Date().toLocaleString('en-US', { timeZone: 'Asia/Shanghai' }));
  const nowTime = fmt(cn());

  // 上次游标；若无则回看 60 分钟（首次运行补近一小时数据）
  let lastCursor = await getLastCursor();
  if (!lastCursor) {
    lastCursor = fmt(new Date(cn().getTime() - extraMinutes * 60 * 1000));
    console.log(`  ℹ️  无历史游标，首次运行回看 ${extraMinutes} 分钟：${lastCursor}`);
  }

  // 本次同步完成后游标：向前偏移 5 分钟避免边界漏数据（幂等 UPSERT 可去重）
  const sinceTime = fmt(new Date(cn().getTime() - 5 * 60 * 1000));

  console.log(`🔄 [增量同步] 拉取 ${lastCursor} 之后更新的客户（本次窗口 ${lastCursor} ~ ${nowTime}）...`);

  const token = await auth.getAccessToken();
  let items = [];
  try {
    items = await fetchCompaniesSince(token, lastCursor);
  } catch (err) {
    if (err.is401) {
      console.log('  🔄 Token 已过期，正在刷新...');
      auth.accessToken = null;
      const freshToken = await auth.getAccessToken();
      items = await fetchCompaniesSince(freshToken, lastCursor);
    } else {
      throw err;
    }
  }

  if (items.length === 0) {
    console.log('  ℹ️  无新增/更新客户');
    await syncPrivateMissingDetails();
    await saveLastCursor(sinceTime);
    return;
  }

  console.log(`  📋 发现 ${items.length} 条更新的客户，写入基础数据...`);
  await writeListBatch(items);

  // 对更新的客户拉取详情，补国家/联系人
  let detailDone = 0, detailFailed = 0;
  for (const c of items) {
    try {
      const detail = await fetchCompanyDetailWithRetry(c.company_id);
      await updateDetail(detail);
      await syncContacts(detail);
      detailDone++;
    } catch (err) {
      console.warn(`  ❌ ${c.company_id} 详情失败: ${err.message}`);
      detailFailed++;
    }
    await new Promise(r => setTimeout(r, 50));
  }

  await syncPrivateMissingDetails();

  console.log(`  ✅ 增量同步完成：列表 ${items.length} 条，详情成功 ${detailDone}，失败 ${detailFailed}`);
  await saveLastCursor(sinceTime);
}

// ============================================================
// Main
// ============================================================
const args = process.argv.slice(2);
const mode = args[0] || 'all'; // all | incremental | list | detail
const detailBatch = parseInt(args[1]) || 5000;

try {
  if (mode === 'incremental') {
    await syncIncremental();
  } else {
    if (mode === 'all' || mode === 'list') {
      await syncList();
    }

    if (mode === 'all' || mode === 'detail') {
      let remaining = 1;
      while (remaining > 0) {
        remaining = await syncDetails(detailBatch);
        if (remaining > 0) {
          console.log(`\n⏳ 继续下一批... 剩余 ${remaining} 条`);
        }
      }
    }
  }
} catch (err) {
  console.error('❌ 同步失败:', err.message);
  process.exit(1);
} finally {
  await closePool();
}
