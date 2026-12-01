import test from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import vm from 'node:vm';

const source = readFileSync(new URL('./sync-customer-info.js', import.meta.url), 'utf8');
function fixture(query = async () => [[]], fetch = async () => { throw new Error('unexpected fetch'); }) {
  const logs = [];
  const files = new Map();
  const fileOps = [];
  const wrappedQuery = async (sql, values) => {
    const result = await query(sql, values);
    if (sql.includes('SELECT id, company_id')) {
      result[0] = result[0].filter(row => sql.includes('id > ?') ? row.id > values[0] : row.id <= values[0]).slice(0, values[1]);
    }
    return result;
  };
  const context = vm.createContext({
    pool: { query: wrappedQuery, getConnection: async () => ({
      query, beginTransaction: async () => {}, commit: async () => {},
      rollback: async () => {}, release() {},
    }) },
    fileURLToPath: url => url.pathname, dirname: path => path.substring(0, path.lastIndexOf('/')),
    readFile: async path => { if (!files.has(path)) throw Object.assign(new Error('missing'), { code: 'ENOENT' }); return files.get(path); },
    writeFile: async (path, value) => { fileOps.push(['write', path]); files.set(path, value); },
    mkdir: async () => {},
    rename: async (from, to) => { fileOps.push(['rename', from, to]); files.set(to, files.get(from)); files.delete(from); },
    OkkiAuth: class { async getAccessToken() { return 'mock-token'; } },
    OKKI_CONFIG: { baseUrl: 'https://mock.invalid' }, fetch, URL, AbortController,
    setTimeout: fn => { fn(); return 1; }, clearTimeout() {}, Date,
    console: { log: (...args) => logs.push(args.join(' ')), warn: (...args) => logs.push(args.join(' ')) },
  });
  const executable = source.replace(/^import .*;\r?\n/gm, '').split('// Main')[0].replaceAll('import.meta.url', JSON.stringify('file:///mock/sync-customer-info.js'));
  vm.runInContext(`${executable}\nglobalThis.api = { writeListBatch, updateDetail, syncPrivateMissingDetails, syncIncremental, fetchCompanyPage, fetchCompaniesSince, syncDetails };`, context);
  return { api: context.api, logs, files, fileOps };
}
const detail = { company_id: 7, name: 'Private customer', serial_id: 'C7', archive_type: 2,
  create_time: '2025-01-01 08:00:00', update_time: '2025-01-02 09:00:00', country: 'US',
  customers: [{ company_id: 7, customer_id: 9, email: ' Person@Example.com ', contact: [{ type: 'WhatsApp', value: '123' }] }] };
const response = data => ({ ok: true, status: 200, json: async () => ({ code: 200, data }) });

test('list and detail SQL never write ownership and retain parameter alignment', async () => {
  const calls = [];
  const { api } = fixture(async (sql, values) => { calls.push({ sql, values }); return [[]]; });
  await api.writeListBatch([{ company_id: 7, name: 'Customer', user_id: '{98}' }]);
  await api.updateDetail({ ...detail, user_id: [99] });
  for (const { sql, values } of calls) {
    assert.doesNotMatch(sql, /owner_user_ids/);
    assert.equal((sql.match(/\?/g) || []).length, values.length);
  }
  assert.match(calls[0].sql, /archive_type=VALUES\(archive_type\)/);
  assert.match(calls[1].sql, /timezone = \?/);
  assert.ok(calls[1].values.includes('person@example.com'));
});

test('empty incremental still fills bounded private stubs and contacts before marking complete', async () => {
  const calls = [];
  const requests = [];
  const { api } = fixture(async (sql, values) => {
    calls.push({ sql, values });
    if (sql.includes('SELECT last_cursor')) return [[{ last_cursor: '2025-01-01 00:00:00' }]];
    if (/SELECT (?:id, )?company_id/.test(sql)) return [[{ id: 7, company_id: 7 }]];
    return [[]];
  }, async url => { requests.push(url); return response(url.includes('/company/list') ? { list: [] } : detail); });
  await api.syncIncremental();
  const select = calls.find(c => /SELECT (?:id, )?company_id/.test(c.sql));
  assert.match(select.sql, /detail_synced = 0/);
  assert.match(select.sql, /JSON_VALID\(owner_user_ids\)/);
  assert.match(select.sql, /JSON_TYPE\(owner_user_ids\) = 'ARRAY'/);
  assert.match(select.sql, /JSON_LENGTH\(owner_user_ids\) > 0/);
  assert.equal(select.values[1], 50);
  const update = calls.find(c => c.sql.includes('UPDATE customer_info SET'));
  assert.equal((update.sql.match(/\?/g) || []).length, update.values.length);
  assert.match(update.sql, /serial_id = COALESCE\(serial_id, \?\)/);
  assert.match(update.sql, /update_time = COALESCE\(update_time, \?\)/);
  assert.doesNotMatch(update.sql, /owner_user_ids/);
  assert.ok(calls.findIndex(c => c.sql.includes('INSERT INTO customer_contacts')) < calls.indexOf(update));
  assert.ok(calls.some(c => c.sql.includes('INSERT INTO customer_contact_socials')));
  const listUrl = new URL(requests[0]);
  assert.equal(listUrl.searchParams.get('all'), '1');
  assert.equal(listUrl.searchParams.get('time_type'), '2');
  assert.equal(listUrl.searchParams.get('start_time'), '2025-01-01 00:00:00');
});

for (const failure of ['api-null', 'wrong-id', 'contact-write', 'detail-write']) {
  test(`private fill ${failure} remains retryable and does not count success`, async () => {
    const calls = [];
    const { api } = fixture(async (sql, values) => {
      calls.push({ sql, values });
      if (/SELECT (?:id, )?company_id/.test(sql)) return [[{ id: 7, company_id: 7 }]];
      if (failure === 'contact-write' && sql.includes('INSERT INTO customer_contacts')) throw new Error('mock contact error');
      if (failure === 'detail-write' && sql.includes('UPDATE customer_info')) throw new Error('mock detail error');
      return [[]];
    }, async () => failure === 'api-null'
      ? { ok: true, status: 200, json: async () => ({ code: 500, message: 'mock failure' }) }
      : response(failure === 'wrong-id' ? { ...detail, company_id: 8 } : detail));
    const result = await api.syncPrivateMissingDetails();
    assert.equal(result.done, 0);
    assert.equal(result.failed, 1);
    assert.ok(!calls.some(c => /detail_synced\s*=\s*-1/.test(c.sql)));
    if (failure !== 'detail-write') assert.ok(!calls.some(c => c.sql.includes('UPDATE customer_info')));
    const retry = await api.syncPrivateMissingDetails();
    assert.equal(retry.failed, 1);
    assert.equal(calls.filter(c => /SELECT (?:id, )?company_id/.test(c.sql)).length >= 2, true);
  });
}

test('full-list pagination keeps live count/start_index/all contract', async () => {
  let request;
  const { api } = fixture(undefined, async url => { request = new URL(url); return response({ list: [], totalItem: 0 }); });
  await api.fetchCompanyPage('token', 3);
  assert.equal(request.searchParams.get('count'), '200');
  assert.equal(request.searchParams.get('start_index'), '3');
  assert.equal(request.searchParams.get('all'), '1');
});


test('nightly detail skips owner-created private stubs and old failures before incremental fill', async () => {
  const rows = [
    { id: 1, company_id: 7, private: true, status: 0 },
    { id: 2, company_id: 8, private: false, status: -1 },
  ];
  const calls = [];
  const { api } = fixture(async (sql, values) => {
    calls.push({ sql, values });
    if (sql.includes('SELECT company_id')) {
      assert.match(sql, /detail_synced = 0 AND NOT \(CASE WHEN JSON_VALID/);
      return [rows.filter(row => row.status === 0 && !row.private)];
    }
    if (sql.includes('SELECT id, company_id')) return [rows.filter(row => row.status === 0 && row.private)];
    if (sql.includes('UPDATE customer_info SET')) rows.find(row => row.company_id === values.at(-1)).status = 1;
    return [[]];
  }, async () => response(detail));
  assert.equal(await api.syncDetails(), 0);
  assert.equal(rows[0].status, 0);
  assert.equal(rows[1].status, -1);
  const filled = await api.syncPrivateMissingDetails();
  assert.equal(filled.done, 1);
  assert.equal(rows[0].status, 1);
  assert.equal(rows[1].status, -1);
});

test('nightly failure marker cannot overwrite a newly owned pending row', async () => {
  const row = { company_id: 7, private: false, status: 0 };
  let guarded = false;
  const { api } = fixture(async (sql) => {
    if (sql.includes('SELECT company_id')) return [[row]];
    if (sql.includes('SELECT COUNT')) {
      assert.match(sql, /detail_synced = 0 AND NOT \(CASE WHEN JSON_VALID/);
      return [[{ pending: 1 }]];
    }
    if (sql.includes('detail_synced = -1')) {
      assert.match(sql, /WHERE company_id = \? AND detail_synced = 0 AND NOT \(CASE WHEN JSON_VALID/);
      guarded = true;
      if (row.status === 0 && !row.private) row.status = -1;
    }
    return [[]];
  }, async () => { row.private = true; throw new Error('mock API outage after ownership assignment'); });
  assert.equal(await api.syncDetails(), 0);
  assert.equal(guarded, true);
  assert.equal(row.status, 0);
});

test('failed first fifty cannot starve later rows and cursor atomically wraps for retry', async () => {
  const attempted = [];
  const rows = Array.from({ length: 55 }, (_, i) => ({ id: i + 1, company_id: i + 1 }));
  const { api, files, fileOps } = fixture(async sql => {
    if (sql.includes('SELECT id, company_id')) {
      assert.match(sql, /detail_synced = 0/);
      assert.match(sql, /ORDER BY id ASC LIMIT \?/);
      return [rows];
    }
    assert.doesNotMatch(sql, /detail_synced = -1/);
    return [[]];
  }, async url => { attempted.push(Number(new URL(url).searchParams.get('company_id'))); throw new Error('outage'); });
  assert.equal((await api.syncPrivateMissingDetails()).failed, 50);
  assert.deepEqual(attempted, Array.from({ length: 50 }, (_, i) => i + 1));
  assert.equal(JSON.parse([...files.values()][0]).lastId, 50);
  attempted.length = 0;
  assert.equal((await api.syncPrivateMissingDetails()).failed, 50);
  assert.deepEqual(attempted.slice(0, 5), [51, 52, 53, 54, 55]);
  assert.deepEqual(attempted.slice(5), Array.from({ length: 45 }, (_, i) => i + 1));
  assert.equal(JSON.parse([...files.values()][0]).lastId, 45);
  assert.equal(fileOps.length, 200);
  for (let i = 0; i < fileOps.length; i += 2) {
    assert.equal(fileOps[i][0], 'write');
    assert.match(fileOps[i][1], /customer-private-detail-cursor\.json\.tmp$/);
    assert.deepEqual(fileOps[i + 1], ['rename', fileOps[i][1], fileOps[i][1].slice(0, -4)]);
  }
});


test('list preserves existing names and every detail path uses only a nonblank detail name', async () => {
  const calls = [];
  const { api } = fixture(async (sql, values) => { calls.push({ sql, values }); return [[]]; });
  await api.writeListBatch([{ company_id: 7, name: 'Stale list name' }]);
  assert.match(calls[0].sql, /company_name=CASE WHEN company_name IS NULL OR TRIM\(company_name\) = '' THEN VALUES\(company_name\) ELSE company_name END/);
  for (const missing of [false, true]) {
    for (const [name, expected] of [['  Detail name  ', 'Detail name'], ['  ', null], [null, null], [123, null], ['x'.repeat(256), null]]) {
      await api.updateDetail({ ...detail, name }, missing);
      const call = calls.at(-1);
      assert.match(call.sql, /company_name = COALESCE\(\?, company_name\)/);
      assert.equal(call.values[0], expected);
      assert.equal((call.sql.match(/\?/g) || []).length, call.values.length);
    }
  }
});
