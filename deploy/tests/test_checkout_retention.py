"""Temporary worktrees and synthetic Linux process/lock records only."""
import collections
import json
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import checkout_retention as retention


A, B, C = [char * 40 for char in 'abc']


@pytest.fixture
def state(tmp_path, monkeypatch):
    base = tmp_path / '.deploy_state/checkouts'
    base.mkdir(parents=True)
    (base.parent / 'backend.lock').touch()
    monkeypatch.setattr(retention, 'BASE', base)
    monkeypatch.setattr(retention, 'ROOT', tmp_path)
    monkeypatch.setattr(retention, 'STATE', base.parent)
    monkeypatch.setitem(sys.modules, 'fcntl', SimpleNamespace(flock=Mock(), LOCK_EX=2, LOCK_NB=4))
    return base.parent


def test_running_process(tmp_path):
    pid = tmp_path / '42'
    (pid / 'fd').mkdir(parents=True)
    (pid / 'cmdline').write_bytes(b'node\0/checkouts/' + A.encode() + b'/index.js')
    (pid / 'maps').write_text('/checkouts/' + B + '/mapped')
    refs = collections.defaultdict(set)
    retention.processes(refs, tmp_path)
    assert set(refs) == {A, B}


def test_receipts_and_incomplete_release(state):
    color = state / 'colorwork'
    color.mkdir()
    for name in ('current', 'success'):
        (color / (name + '.json')).write_text(json.dumps(
            dict(status='succeeded', source=str(state / 'checkouts' / C))))
    (state / 'backend-success.json').write_text(json.dumps(dict(status='updated', revision=A, previous=B)))
    refs = collections.defaultdict(set)
    retention.records(state, refs)
    assert set(refs) == {A, B, C}
    (color / 'current.json').write_text('{"status":"activating"}')
    with pytest.raises(ValueError):
        retention.records(state, refs)


def test_locked_or_wrong_registration(state):
    path = state / 'checkouts' / A
    row = f'worktree {path}\nHEAD {A}\ndetached'
    assert retention.registration(path.parent, row) == {A}
    for invalid in (row + '\nlocked', row.replace('HEAD ' + A, 'HEAD ' + B),
                    row.replace('detached', 'branch refs/heads/main')):
        assert not retention.registration(path.parent, invalid)


def test_links_and_unknown_names(state, monkeypatch):
    base = state / 'checkouts'
    (base / 'unknown').mkdir()
    if os.name == 'nt':
        (base / A).mkdir()
        original = Path.lstat
        monkeypatch.setattr(Path, 'lstat', lambda path: SimpleNamespace(st_mode=0o120777)
                            if path == base / A else original(path))
    else:
        (base / A).symlink_to(state, target_is_directory=True)
    monkeypatch.setattr(retention, 'records', lambda *_: ({A: 100}, B))
    monkeypatch.setattr(retention, 'git', lambda *_: B)
    monkeypatch.setattr(retention, 'command', lambda *_: '1\n1')
    rows, _ = retention.inventory()
    assert all('非标准目录或软链接' in row['reasons'] for row in rows.values())
    with pytest.raises(ValueError):
        retention.remove_one('../' + A)


def test_hardlinks(tmp_path, monkeypatch):
    monkeypatch.setattr(retention, 'allocated', lambda s: s.st_size)
    first, second = tmp_path / A, tmp_path / B
    first.mkdir()
    second.mkdir()
    file = first / 'shared'
    file.write_bytes(b'abc')
    os.link(file, second / 'copy')
    assert retention.estimate([first]) == 0
    assert retention.estimate([first, second]) == 3
    os.link(file, tmp_path / 'outside')
    assert retention.estimate([first, second]) == 0


def test_lock_busy(state, monkeypatch):
    sys.modules['fcntl'].flock.side_effect = BlockingIOError()
    git = Mock()
    monkeypatch.setattr(retention, 'git', git)
    with pytest.raises(BlockingIOError):
        retention.remove_one(A)
    git.assert_not_called()


def test_reference_appearing_before_removal(state, monkeypatch):
    refs = collections.defaultdict(set)
    monkeypatch.setattr(retention, 'inventory', lambda: ({A: dict(reasons=refs[A])}, refs))
    monkeypatch.setattr(retention, 'check_clean', lambda rev: True)
    monkeypatch.setattr(retention, 'references', lambda r: r[A].add('service'))
    git = Mock()
    monkeypatch.setattr(retention, 'git', git)
    with pytest.raises(RuntimeError):
        retention.remove_one(A)
    git.assert_not_called()


def test_partial_failure(capsys, monkeypatch):
    remove = Mock(side_effect=[None, OSError(), None])
    monkeypatch.setattr(retention, 'remove_one', remove)
    assert retention.apply([A, B, C]) == [B]
    assert [json.loads(s)['action'] for s in capsys.readouterr().out.splitlines()] == [
        'removed', 'failed', 'removed']


def test_real_worktree_removal(state, monkeypatch):
    def git(*args):
        return subprocess.check_output(['git', '-C', state.parent, *args], text=True)
    git('init', '-q')
    git('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '--allow-empty', '-qm', 'initial')
    rev = git('rev-parse', 'HEAD').strip()
    path = state / 'checkouts' / rev
    git('worktree', 'add', '--detach', '-q', path, rev)
    monkeypatch.setattr(retention, 'git', git)
    monkeypatch.setattr(retention, 'inventory', lambda: ({rev: dict(reasons=set(), created=1)}, {rev: set()}))
    monkeypatch.setattr(retention, 'references', lambda refs: None)
    monkeypatch.setattr(retention, 'processes', lambda refs: None)
    monkeypatch.setattr(retention, 'check_clean', lambda rev: True)
    retention.remove_one(rev)
    assert not path.exists()
    assert not (state.parent / '.git/worktrees' / rev).exists()


def test_five_rollback_points_and_reprepared_version(state):
    color = state / 'colorwork'
    color.mkdir()
    for name in ('current', 'success'):
        (color / (name + '.json')).write_text(json.dumps(
            dict(status='succeeded', source=str(state / 'checkouts' / C))))
    revisions = [f'{n:040x}' for n in range(9)]
    for i, rev in enumerate(revisions):
        path = state / f'backend-prepared-{rev}.json'
        path.write_text(json.dumps(dict(revision=rev, previous=revisions[max(i - 1, 0)])))
        os.utime(path, (100 + i, 100 + i))
    # Re-preparation after a formerly successful activation invalidates old evidence.
    os.utime(state / f'backend-prepared-{revisions[1]}.json', (120, 120))
    (state / 'backend-success.json').write_text(json.dumps(dict(status='updated', revision=A, previous=B)))
    refs = collections.defaultdict(set)
    retention.records(state, refs)
    assert '缺少本次准备后的启用证据' in refs[revisions[1]]
    assert '缺少本次准备后的启用证据' in refs[revisions[-1]]
    assert sum('最近五个可回退版本' in r for r in refs.values()) == 5
    assert not refs[revisions[2]]


def test_preview_never_calls_delete(monkeypatch, capsys):
    monkeypatch.setattr(sys, 'argv', ['checkout_retention.py'])
    monkeypatch.setattr(Path, 'read_text', lambda p: 'fd410411419d40079742fdbc36dec028')
    monkeypatch.setattr(retention, 'inventory', lambda: ({A: dict(reasons=set(), created='old')}, {}))
    monkeypatch.setattr(retention, 'references', lambda refs: None)
    monkeypatch.setattr(retention, 'validate_snapshot', lambda rows: None)
    monkeypatch.setattr(retention, 'runtime_references', lambda refs: None)
    monkeypatch.setattr(retention, 'check_clean', lambda rev: True)
    remove = Mock()
    monkeypatch.setattr(retention, 'remove_one', remove)
    assert retention.main() == 0
    assert json.loads(capsys.readouterr().out.splitlines()[-1])['candidates'] == 1
    remove.assert_not_called()


def test_link_target_must_point_inside_checkout(state):
    refs = collections.defaultdict(set)
    base = state / 'checkouts'
    retention.link_reference(refs, str(state / 'tool'), str(state / 'cache' / A / 'cli'))
    retention.link_reference(refs, str(base / B / 'internal'), str(base / B / 'bin'))
    retention.link_reference(refs, str(base / B / 'other'), str(base / C / 'bin'))
    assert set(refs) == {C}
