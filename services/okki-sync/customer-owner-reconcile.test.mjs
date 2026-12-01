import assert from 'node:assert/strict';
import test from 'node:test';
import { createOwnerStore, readPrivateSnapshot, reconcileOwners } from './customer-owner-reconcile.mjs';

const row = (companyId, ownerJson) => ({ companyId, ownerJson });
const source = (company_id, user_id) => ({ company_id, user_id });
const detail = (company_id, owners, public_type = 0) => ({
  company_id, name: 'Synthetic company', country_name: 'US', public_type,
  owner: owners.map(user_id => ({ user_id })),
});

function fixture(companies, mirrors, details) {
  const calls = { pages: [], read: [], details: [], writes: [] };
  const store = {
    read: async ids => { calls.read.push(ids); return mirrors; },
    replace: async (id, expect, owners, name) => { calls.writes.push(['replace', id, expect, owners, name]); return true; },
    insert: async (id, name, country, owners) => { calls.writes.push(['insert', id, name, country, owners]); return true; },
  };
  return {
    calls,
    args: {
      mode: 'reconcile',
      store,
      listPage: async params => {
        calls.pages.push(params);
        return { totalItem: companies.length, list: companies };
      },
      fetchDetail: async id => {
        calls.details.push(id);
        if (!details.has(id)) throw new Error('unexpected detail read');
        return details.get(id);
      },
    },
  };
}

test('paginates the complete company-wide private listing and checks every page', async () => {
  const params = [];
  const snapshot = await readPrivateSnapshot(async page => {
    params.push(page);
    const items = page.start_index === 1 ? [source(1, '{42}'), source('2', '{ 17,18 }')] : [source(3, '{18}')];
    return { totalItem: '3', list: items };
  }, 2);
  assert.deepEqual([...snapshot], [['1', [42]], ['2', [17, 18]], ['3', [18]]]);
  assert.deepEqual(params, [
    { all: 0, removed: 0, count: 2, start_index: 1 },
    { all: 0, removed: 0, count: 2, start_index: 2 },
  ]);
});

test('empty, duplicate, short and drifting listings are rejected before any writes', async () => {
  for (const pages of [
    [{ totalItem: 0, list: [] }],
    [{ totalItem: 2, list: [source(1, '{42}'), source(1, '{42}')] }],
    [{ totalItem: 2, list: [source(1, '{42}')] }],
  ]) {
    const { calls, args } = fixture([], [], new Map());
    args.listPage = async ({ start_index }) => pages[start_index - 1];
    await assert.rejects(reconcileOwners(args));
    assert.deepEqual(calls.read, []);
    assert.deepEqual(calls.writes, []);
  }
  await assert.rejects(readPrivateSnapshot(
    async ({ start_index }) => ({ totalItem: start_index === 1 ? 2 : 3, list: [source(start_index, '{42}')] }),
    1,
  ), /总数变化/);
});

test('adds a mirror stub, transfers ownership, repairs numeric JSON, and skips identical values', async () => {
  const companies = [source(1, '{42,17}'), source(2, '{17}'), source(3, '{54}'), source(4, '{9}'), source(5, '{81}')];
  const mirrors = [row('1', '[42, 17]'), row('2', '[42]'), row('4', '["9"]'), row('5', null)];
  const details = new Map([['2', detail(2, ['17'])], ['3', detail(3, [54])], ['4', detail(4, ['9'])], ['5', detail(5, [81])]]);
  const { args, calls } = fixture(companies, mirrors, details);
  const result = await reconcileOwners(args);
  assert.equal(result.inserted, 1);
  assert.equal(result.updated, 3);
  assert.deepEqual(calls.details, ['2', '3', '4', '5']);
  assert.deepEqual(calls.writes, [
    ['replace', '2', '[42]', [17], 'Synthetic company'],
    ['insert', '3', 'Synthetic company', 'US', [54]],
    ['replace', '4', '["9"]', [9], 'Synthetic company'],
    ['replace', '5', null, [81], 'Synthetic company'],
  ]);
});

test('clears only a verified public customer and keeps malformed or missing ownership', async () => {
  const companies = [source(1, '{}'), source(2, '{17}'), source(3, '{17,18}')];
  const mirrors = ['1', '2', '3', '4', '5', '6', '7', '8', '9', '10', '11'].map(id => row(id, '[42]'));
  const details = new Map([
    ['2', detail(2, [])], ['3', detail(3, [17, null])], ['4', detail(4, [], 2)],
    ['5', detail(5, [], 0)], ['6', detail(60, [], 1)], ['7', null],
    ['8', detail(8, [42], 2)], ['9', { ...detail(9, [], 2), owner: null }],
    ['10', { ...detail(10, [], 2), is_public: 0 }], ['11', { ...detail(11, [], 1), user_id: [42] }],
  ]);
  const { args, calls } = fixture(companies, mirrors, details);
  const result = await reconcileOwners(args);
  assert.equal(result.invalidListOwner, 1);
  assert.equal(result.released, 1);
  assert.equal(result.unconfirmed, 8);
  assert.equal(result.notFound, 1);
  assert.deepEqual(calls.writes, [['replace', '4', '[42]', [], null]]);
  assert.ok(!calls.details.includes('1'));
});

test('rejects a list/detail transfer race and a concurrent write', async () => {
  const { args, calls } = fixture(
    [source(1, '{17}'), source(2, '{17}')],
    [row('1', '[42]'), row('2', '[42]')],
    new Map([['1', detail(1, [18])], ['2', detail(2, [17])]]),
  );
  args.store.replace = async (...params) => { calls.writes.push(params); return false; };
  const result = await reconcileOwners(args);
  assert.equal(result.unconfirmed, 1);
  assert.equal(result.concurrent, 1);
  assert.deepEqual(calls.writes, [['2', '[42]', [17], 'Synthetic company']]);
});

test('a confirmed 404 is retried after one hour and never clears a customer', async () => {
  const { args, calls } = fixture([source(1, '{17}')], [row('1', '[17]'), row('2', '[42]')], new Map([['2', null]]));
  const notFound = new Map();
  assert.equal((await reconcileOwners({ ...args, notFound, now: () => 0 })).notFound, 1);
  assert.equal((await reconcileOwners({ ...args, notFound, now: () => 180_000 })).deferredNotFound, 1);
  assert.equal((await reconcileOwners({ ...args, notFound, now: () => 3_600_000 })).notFound, 1);
  assert.deepEqual(calls.details, ['2', '2']);
  assert.deepEqual(calls.writes, []);
});

test('hourly audit reports candidates without fetching details or writing', async () => {
  const { args, calls } = fixture(
    [source(1, '{17}'), source(2, '{17}')],
    [row('1', '[42]'), row('4', '[42]')], new Map(),
  );
  const result = await reconcileOwners({ ...args, mode: 'audit' });
  assert.deepEqual(result, { listed: 2, invalidListOwner: 0, missingMirror: 1, differentOwner: 1, absentFromPrivate: 1 });
  assert.deepEqual(calls.writes, []);
  assert.deepEqual(calls.details, []);
});

test('DB writes use numeric JSON and compare the expected value without overwriting inserted rows', async () => {
  const [result, calls] = [{ affectedRows: 1 }, []];
  const pool = { query: async (sql, params) => { calls.push({ sql, params }); return [result]; } };
  const store = createOwnerStore(pool, work => work());
  assert.equal(await store.replace('5', null, [42]), true);
  assert.match(calls[0].sql, /owner_user_ids <=> CAST\(\? AS JSON\)/);
  assert.deepEqual(calls[0].params, ['[42]', null, null, '5', null]);
  assert.match(calls[0].sql, /detail_synced = CASE WHEN detail_synced = 1/);
  assert.equal(await store.insert('5', 'Synthetic company', null, [42]), true);
  assert.doesNotMatch(calls[1].sql, /UPDATE/);
  pool.query = async () => { throw Object.assign(new Error('duplicate'), { code: 'ER_DUP_ENTRY' }); };
  assert.equal(await store.insert('5', 'Synthetic company', null, [42]), false);
});
