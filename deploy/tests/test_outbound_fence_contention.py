"""Reproduce the 12-12 fence starvation with the real probe and worker fence module.

A fake mysql2 models MySQL user-level locks: a zero-wait GET_LOCK fails while the
lock is held, and a waiting GET_LOCK is granted on release before the holder can
retake it. Another session (the office stock executor) holds the lock, releases
it and immediately retakes it with zero wait, exactly as executor_fence() does.
"""
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
import okki_outbound_remote as remote

NODE = shutil.which('node')
MODE_MODULE = Path(__file__).parents[1] / 'okki_outbound_mode.mjs'

FAKE_MYSQL = r"""
const lock = {owner: 99, waiters: []};
let nextId = 1000;
function grantNext() {
  const waiter = lock.waiters.shift();
  if (waiter) { lock.owner = waiter.id; clearTimeout(waiter.timer); waiter.resolve(1); }
  else lock.owner = null;
}
// Office executor: hold briefly, release, retake immediately with zero wait.
const office = setInterval(() => {
  if (lock.owner !== 99) { if (lock.owner === null) lock.owner = 99; return; }
  grantNext();
  if (lock.owner === null) lock.owner = 99;
}, 2);
office.unref();
export default {
  async createConnection() {
    const id = nextId++;
    return {
      async query(sql, params = []) {
        if (sql === 'SET SESSION autocommit=1') return [[]];
        if (sql.startsWith('SELECT @@server_uuid'))
          return [[{server_uuid: '12345678-1234-1234-1234-123456789abc', schema_name: 'commission_db'}]];
        if (sql.startsWith('SELECT code, version FROM ark_order_portal_auth_barriers')) return [[]];
        if (sql === 'SELECT CONNECTION_ID() AS id, IS_USED_LOCK(?) AS owner') return [[{id, owner: lock.owner}]];
        if (sql === 'SELECT GET_LOCK(?,0) AS acquired') {
          if (lock.owner === null) { lock.owner = id; return [[{acquired: 1}]]; }
          return [[{acquired: 0}]];
        }
        if (sql === 'SELECT GET_LOCK(?,?) AS acquired') {
          if (lock.owner === null) { lock.owner = id; return [[{acquired: 1}]]; }
          // MySQL: a zero timeout never queues behind the current holder.
          if (params[1] === 0) return [[{acquired: 0}]];
          const acquired = await new Promise(resolve => {
            const waiter = {id, resolve};
            waiter.timer = setTimeout(() => {
              lock.waiters.splice(lock.waiters.indexOf(waiter), 1); resolve(0);
            }, params[1] * 1000);
            lock.waiters.push(waiter);
          });
          return [[{acquired}]];
        }
        if (sql === 'SELECT RELEASE_LOCK(?) AS released') {
          if (lock.owner !== id) return [[{released: 0}]];
          grantNext(); if (lock.owner === null) lock.owner = 99;
          return [[{released: 1}]];
        }
        if (sql === 'SELECT IS_USED_LOCK(?) AS owner') return [[{owner: lock.owner}]];
        throw Error('Unexpected SQL ' + sql);
      },
      async end() {}, destroy() {},
    };
  },
};
"""


@pytest.fixture
def fake_runtime(tmp_path):
    package = tmp_path / 'node_modules' / 'mysql2'
    package.mkdir(parents=True)
    (package / 'package.json').write_text(json.dumps(
        {'name': 'mysql2', 'type': 'module', 'exports': {'./promise': './promise.mjs'}}))
    (package / 'promise.mjs').write_text(FAKE_MYSQL)
    return tmp_path


def run_probe(cwd, wait):
    return subprocess.run(
        [NODE, '--input-type=module', '-e', remote.MODE_CONTROL_PROBE,
         MODE_MODULE.resolve().as_uri(), 'hold', str(wait)],
        cwd=cwd, input='check\nrelease\n', text=True, capture_output=True, timeout=30)


@pytest.mark.skipif(NODE is None, reason='node is required')
def test_zero_wait_fence_starves_under_office_retake(fake_runtime):
    result = run_probe(fake_runtime, 0)
    assert result.stdout.strip() == '{"fence_error":"lock_busy"}'


@pytest.mark.skipif(NODE is None, reason='node is required')
def test_bounded_wait_fence_acquires_and_releases_under_office_retake(fake_runtime):
    result = run_probe(fake_runtime, remote.FENCE_LOCK_WAIT_SECONDS)
    lines = [json.loads(line) for line in result.stdout.splitlines()]
    assert [line['phase'] for line in lines] == ['ready', 'checked', 'released'], result.stderr
    assert lines[0]['mode'] == 'legacy'


def test_deployment_hold_requests_the_bounded_wait_and_observe_does_not():
    hold = remote.mode_command(Path('/stage'), Path('/cfg'), 'hold', 7)
    observe = remote.mode_command(Path('/stage'), Path('/cfg'), 'observe', 7)
    assert hold[-2:] == ['hold', '7']
    assert observe[-2:] == ['observe', '0']
    assert 0 < remote.FENCE_LOCK_WAIT_SECONDS < remote.FENCE_DEADLINE_SECONDS
    assert remote.FENCE_ACQUIRE_SQL in remote.MODE_CONTROL_PROBE


def test_current_worker_fence_statement_is_recognized(tmp_path):
    shutil.copy(MODE_MODULE, tmp_path / 'okki_outbound_mode.mjs')
    remote.require_bounded_fence(tmp_path)


def test_changed_worker_fence_statement_fails_closed(tmp_path):
    text = MODE_MODULE.read_text(encoding='utf-8')
    (tmp_path / 'okki_outbound_mode.mjs').write_text(
        text.replace("GET_LOCK(?,0) AS acquired',[WORKER_LOCK]);\n    if(lock", "GET_LOCK(?,1) AS acquired',[WORKER_LOCK]);\n    if(lock"),
        encoding='utf-8')
    with pytest.raises(RuntimeError, match='not recognized'):
        remote.require_bounded_fence(tmp_path)


def test_fence_refuses_to_start_on_an_unrecognized_worker_statement(tmp_path, monkeypatch):
    (tmp_path / 'okki_outbound_mode.mjs').write_text('export async function serveDeploymentFence(){}')
    launch = pytest.fail
    monkeypatch.setattr(remote.subprocess, 'Popen', lambda *a, **k: launch('must not connect'))
    with pytest.raises(RuntimeError, match='not recognized'):
        remote.ModeFence(tmp_path, tmp_path / '.ark-outbound.env')


def test_each_queued_wait_is_capped_by_the_remaining_deadline(monkeypatch, tmp_path):
    shutil.copy(MODE_MODULE, tmp_path / 'okki_outbound_mode.mjs')
    fence = remote.ModeFence(tmp_path, tmp_path / '.ark-outbound.env')
    now = [0.0]
    monkeypatch.setattr(remote.time, 'monotonic', lambda: now[0])
    monkeypatch.setattr(remote.time, 'sleep', lambda seconds: now.__setitem__(0, now[0] + seconds))
    waits = []
    def launch(command, **kwargs):
        waits.append(int(command[-1])); return object()
    monkeypatch.setattr(remote.subprocess, 'Popen', launch)
    monkeypatch.setattr(fence, '_abort', lambda: None)
    def busy(phase, *, timeout):
        # The queued request timed out; the ready read always had room for it.
        assert timeout >= waits[-1] + remote.FENCE_READY_MARGIN_SECONDS - 1
        now[0] += waits[-1] + 1
        raise remote.ModeFenceBusy('busy')
    monkeypatch.setattr(fence, '_read', busy)
    with pytest.raises(remote.ModeFenceError, match='remained busy'):
        fence.__enter__()
    assert waits[0] == remote.FENCE_LOCK_WAIT_SECONDS
    assert all(0 < wait <= remote.FENCE_LOCK_WAIT_SECONDS for wait in waits)
    assert sum(wait + 1 for wait in waits) + remote.FENCE_READY_MARGIN_SECONDS <= remote.FENCE_DEADLINE_SECONDS + 1
