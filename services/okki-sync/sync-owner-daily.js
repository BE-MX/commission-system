import 'dotenv/config';
import { readFile, rename, writeFile } from 'node:fs/promises';
import { OkkiAuth, OKKI_CONFIG } from './auth.js';
import pool, { closePool, withDbRetry } from './db.js';
import { createOwnerStore, reconcileOwners } from './customer-owner-reconcile.mjs';

const stateFile = new URL('./logs/owner-not-found.json', import.meta.url);

async function loadNotFound() {
  try {
    const entries = JSON.parse(await readFile(stateFile, 'utf8'));
    return new Map(entries);
  } catch (error) {
    if (error.code !== 'ENOENT') console.warn('[customer-owner] cannot read not-found cache:', error.code ?? error.name);
    return new Map();
  }
}

async function saveNotFound(cache) {
  const temporary = new URL('./logs/owner-not-found.tmp', import.meta.url);
  await writeFile(temporary, JSON.stringify([...cache]), { mode: 0o600 });
  await rename(temporary, stateFile);
}

async function okkiReader() {
  const auth = new OkkiAuth();
  let token = await auth.getAccessToken();
  let refreshing;

  return async (path, params) => {
    const url = new URL(path, OKKI_CONFIG.baseUrl);
    for (const [key, value] of Object.entries(params)) url.searchParams.set(key, String(value));

    async function send(accessToken) {
      const response = await fetch(url, {
        headers: { Authorization: accessToken },
        signal: AbortSignal.timeout(12_000),
      });
      const body = response.ok ? await response.json() : null;
      return { response, body };
    }

    const original = token;
    let { response, body } = await send(original);
    if (response.status === 401 || Number(body?.code) === 401) {
      if (token === original) {
        refreshing ??= (async () => {
          auth.accessToken = null;
          token = await auth.getAccessToken();
        })().finally(() => { refreshing = undefined; });
        await refreshing;
      }
      ({ response, body } = await send(token));
    }
    if (path === '/v1/company/info' && response.ok && Number(body?.code) === 404
        && body.message === 'Not Found Resource' && body.data == null) {
      return null;
    }
    if (!response.ok || Number(body?.code) !== 200 || !body.data || typeof body.data !== 'object') {
      const error = new Error('OKKI customer request failed');
      error.status = response.ok ? Number(body?.code) || response.status : response.status;
      throw error;
    }
    return body.data;
  };
}

try {
  const mode = process.argv[2];
  if (mode !== 'reconcile' && mode !== 'audit') throw new Error('Use reconcile or audit');
  const request = await okkiReader();
  const notFound = mode === 'reconcile' ? await loadNotFound() : new Map();
  const result = await reconcileOwners({
    mode,
    store: createOwnerStore(pool, withDbRetry),
    listPage: params => request('/v1/company/list', params),
    fetchDetail: companyId => request('/v1/company/info', { company_id: companyId }),
    notFound,
    onError: (companyId, error) => {
      console.warn('[customer-owner] failed to check company:', companyId, error.status ?? error.code ?? error.name);
    },
  });
  if (mode === 'reconcile') await saveNotFound(notFound);
  console.log('[customer-owner]', mode, JSON.stringify(result));
  if (result.failed) process.exitCode = 1;
} catch (error) {
  console.error('[customer-owner] stopped:', error.status ?? error.code ?? error.message);
  process.exitCode = 1;
} finally {
  await closePool();
}
