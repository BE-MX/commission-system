const PAGE_SIZE = 1000;
const DETAIL_CONCURRENCY = 6;
const NOT_FOUND_RECHECK_MS = 60 * 60 * 1000;

function id(value) {
  if (typeof value === 'number' && !Number.isSafeInteger(value)) return null;
  if (typeof value !== 'number' && typeof value !== 'string') return null;
  const text = String(value);
  return /^[1-9][0-9]{0,18}$/.test(text) && BigInt(text) <= 9223372036854775807n ? text : null;
}

function ownerList(values) {
  if (!Array.isArray(values)) return null;
  const owners = new Set();
  for (const value of values) {
    const userId = id(value);
    if (userId === null || !Number.isSafeInteger(Number(userId))) return null;
    owners.add(Number(userId));
  }
  return [...owners];
}

function listedOwners(value) {
  if (Array.isArray(value)) return ownerList(value);
  if (typeof value !== 'string' || !/^\{\s*(?:[1-9][0-9]*\s*(?:,\s*[1-9][0-9]*\s*)*)?\}$/.test(value)) {
    return null;
  }
  const body = value.slice(1, -1).trim();
  return ownerList(body ? body.split(',').map(part => part.trim()) : []);
}

function detailOwners(detail) {
  return Array.isArray(detail.owner) ? ownerList(detail.owner.map(owner => owner?.user_id)) : null;
}

function sameOwners(row, owners) {
  return row?.ownerJson != null && JSON.stringify(JSON.parse(row.ownerJson)) === JSON.stringify(owners);
}

function sameMembership(a, b) {
  return a.length === b.length && a.every(userId => b.includes(userId));
}

function confirmedPublic(detail) {
  const publicFlag = detail.is_public == null ? null : String(detail.is_public);
  const publicType = detail.public_type == null ? null : String(detail.public_type);
  if (publicFlag === '0' || publicType === '0') return false;
  // OKKI's public detail example uses type 1. This tenant also returns type 2
  // for public companies. An explicit empty owner list is required separately.
  return publicFlag === '1' || publicType === '1' || publicType === '2';
}

export async function readPrivateSnapshot(fetchPage, pageSize = PAGE_SIZE) {
  const companies = new Map();
  let total;
  for (let page = 1; total === undefined || companies.size < total; page++) {
    const data = await fetchPage({ all: 0, removed: 0, count: pageSize, start_index: page });
    const reported = data?.totalItem;
    if (!/^[1-9][0-9]*$/.test(String(reported)) || !Number.isSafeInteger(Number(reported))) {
      throw new Error('OKKI 私海总数为空或无效，取消本轮归属同步');
    }
    total ??= Number(reported);
    if (Number(reported) !== total || !Array.isArray(data.list)
        || data.list.length !== Math.min(pageSize, total - companies.size)) {
      throw new Error('OKKI 私海分页不完整或总数变化，取消本轮归属同步');
    }
    for (const row of data.list) {
      const companyId = id(row?.company_id);
      if (!companyId || companies.has(companyId)) {
        throw new Error('OKKI 私海列表包含重复客户或无效公司 ID，取消本轮归属同步');
      }
      companies.set(companyId, listedOwners(row?.user_id));
    }
  }
  return companies;
}

function storedRows(rows) {
  return new Map(rows.map(row => {
    const companyId = id(row.companyId);
    if (!companyId) throw new Error('客户镜像返回无效公司 ID');
    return [companyId, row];
  }));
}

export function planOwnerChanges(companies, mirrorRows) {
  const local = storedRows(mirrorRows);
  const checks = [];
  for (const [companyId, owners] of companies) {
    if (!owners?.length) continue;
    const row = local.get(companyId);
    if (!sameOwners(row, owners)) checks.push({ companyId, owners, row, kind: row ? 'update' : 'insert' });
  }
  for (const [companyId, row] of local) {
    if (!companies.has(companyId) && JSON.parse(row.ownerJson ?? 'null')?.length > 0) {
      checks.push({ companyId, row, kind: 'public' });
    }
  }
  return checks;
}

function requiredCompanyName(value) {
  return typeof value === 'string' && value.trim() && value.trim().length <= 255 ? value.trim() : null;
}

async function reconcileOne(check, fetchDetail, store, missing, now) {
  const { companyId, row, kind } = check;
  const prior = missing.get(companyId);
  if (kind === 'public' && prior?.ownerJson === row.ownerJson && prior.expiresAt > now) return 'deferredNotFound';

  const detail = await fetchDetail(companyId);
  if (detail === null) {
    if (kind === 'public') {
      missing.set(companyId, { ownerJson: row.ownerJson, expiresAt: now + NOT_FOUND_RECHECK_MS });
    }
    return 'notFound';
  }
  if (id(detail?.company_id) !== companyId) return 'unconfirmed';
  const owners = detailOwners(detail);
  if (kind === 'public') {
    const alternateOwners = detail.user_id == null ? [] : listedOwners(detail.user_id);
    if (owners?.length !== 0 || alternateOwners?.length !== 0 || !confirmedPublic(detail)) return 'unconfirmed';
  } else if (!owners?.length || confirmedPublic(detail) || !sameMembership(owners, check.owners)) {
    return 'unconfirmed';
  }

  if (sameOwners(row, owners)) return 'unchanged';
  const name = kind === 'public' ? null : requiredCompanyName(detail.name);
  if (kind === 'insert') {
    if (name === null) return 'unconfirmed';
    const country = typeof detail.country_name === 'string' ? detail.country_name.trim() : '';
    return await store.insert(companyId, name, country && country.length <= 255 ? country : null, owners)
      ? 'inserted' : 'concurrent';
  }
  return await store.replace(companyId, row.ownerJson, owners, name)
    ? (kind === 'public' ? 'released' : 'updated') : 'concurrent';
}

export async function reconcileOwners({
  listPage, fetchDetail, store, mode, notFound = new Map(), now = Date.now, onError = () => {},
}) {
  if (mode !== 'reconcile' && mode !== 'audit') throw new Error('无效客户归属同步模式');
  const companies = await readPrivateSnapshot(listPage);
  const checks = planOwnerChanges(companies, await store.read([...companies.keys()]));
  const summary = {
    listed: companies.size,
    invalidListOwner: [...companies.values()].filter(owners => !owners?.length).length,
    missingMirror: checks.filter(check => check.kind === 'insert').length,
    differentOwner: checks.filter(check => check.kind === 'update').length,
    absentFromPrivate: checks.filter(check => check.kind === 'public').length,
  };
  if (mode === 'audit') return summary;

  const time = now();
  const exits = new Set(checks.filter(check => check.kind === 'public').map(check => check.companyId));
  for (const [key, entry] of notFound) {
    if (!exits.has(key) || !Number.isFinite(entry?.expiresAt) || entry.expiresAt <= time) notFound.delete(key);
  }
  const results = {
    inserted: 0, updated: 0, released: 0, unchanged: 0,
    concurrent: 0, unconfirmed: 0, notFound: 0, deferredNotFound: 0, failed: 0,
  };
  for (let start = 0; start < checks.length; start += DETAIL_CONCURRENCY) {
    const group = checks.slice(start, start + DETAIL_CONCURRENCY);
    const batch = await Promise.allSettled(group.map(check => reconcileOne(check, fetchDetail, store, notFound, time)));
    let throttled = false;
    for (const [index, result] of batch.entries()) {
      if (result.status === 'fulfilled') {
        results[result.value]++;
      } else {
        results.failed++;
        throttled ||= result.reason?.status === 429;
        onError(group[index].companyId, result.reason);
      }
    }
    if (throttled) {
      summary.notAttempted = checks.length - start - group.length;
      break;
    }
  }
  return { ...summary, ...results };
}

export function createOwnerStore(pool, withDbRetry) {
  return {
    async read(companyIds) {
      const [rows] = await withDbRetry(() => pool.query(
        'SELECT CAST(company_id AS CHAR) AS companyId, CAST(owner_user_ids AS CHAR) AS ownerJson ' +
        "FROM customer_info WHERE company_id IN (?) OR (JSON_TYPE(owner_user_ids) = 'ARRAY' AND JSON_LENGTH(owner_user_ids) > 0)",
        [companyIds],
      ), { label: '读取客户归属镜像' });
      return rows;
    },

    async replace(companyId, expectedJson, owners, observedName = null) {
      const [result] = await withDbRetry(() => pool.query(
        'UPDATE customer_info SET owner_user_ids = CAST(? AS JSON), ' +
        'detail_synced = CASE WHEN detail_synced = 1 AND ? IS NOT NULL ' +
        'AND NOT (BINARY company_name <=> BINARY ?) THEN 0 ELSE detail_synced END ' +
        'WHERE company_id = ? AND owner_user_ids <=> CAST(? AS JSON)',
        [JSON.stringify(owners), observedName, observedName, companyId, expectedJson],
      ), { label: '更新客户归属' });
      return result.affectedRows === 1;
    },

    async insert(companyId, companyName, country, owners) {
      try {
        const [result] = await withDbRetry(() => pool.query(
          'INSERT INTO customer_info (company_id, company_name, country_name, owner_user_ids) ' +
          'VALUES (?, ?, ?, CAST(? AS JSON))',
          [companyId, companyName, country, JSON.stringify(owners)],
        ), { label: '新增私海客户最小镜像' });
        return result.affectedRows === 1;
      } catch (err) {
        if (err.code === 'ER_DUP_ENTRY') return false; // The profile job inserted it first.
        throw err;
      }
    },
  };
}
