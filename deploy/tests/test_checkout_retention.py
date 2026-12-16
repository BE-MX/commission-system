"""Temporary worktrees and synthetic Linux process/lock records only."""
import collections
import io
import hashlib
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


@pytest.fixture(autouse=True)
def local_cleanup_account(monkeypatch, tmp_path):
    uid = tmp_path.stat().st_uid
    lookup = Mock(return_value=SimpleNamespace(pw_uid=uid))
    monkeypatch.setitem(sys.modules, 'pwd', SimpleNamespace(getpwnam=lookup))
    return lookup


def test_cleanup_uid_uses_ubuntu(local_cleanup_account, monkeypatch):
    monkeypatch.setattr(os, 'getuid', lambda: 0, raising=False)
    local_cleanup_account.return_value.pw_uid = 73921
    assert retention.cleanup_uid() == 73921
    local_cleanup_account.assert_called_once_with('ubuntu')


@pytest.mark.parametrize('target', ['checkouts', 'registrations', 'admin', 'logs', 'index', 'nested'])
def test_directory_guards_before_git_status(repository, monkeypatch, capsys, target):
    path, git = repository
    rev = path.name
    admin = retention.ROOT / '.git/worktrees' / rev
    nested = path / 'colorwork-workbench/node_modules/cache'
    nested.mkdir(parents=True)
    (admin / 'logs').mkdir(exist_ok=True)
    bad = dict(checkouts=path.parent, registrations=admin.parent, admin=admin,
               logs=admin / 'logs', index=admin / 'index', nested=nested)[target]
    assert bad.exists()

    def inventory():
        refs = collections.defaultdict(set)
        return {rev: dict(identity=1, reasons=refs[rev], created='old')}, refs

    monkeypatch.setattr(retention, 'inventory', inventory)
    monkeypatch.setattr(retention, 'references', Mock())
    monkeypatch.setattr(retention, 'runtime_references', Mock())
    if os.name == 'nt':
        monkeypatch.setattr(retention, 'allocated', lambda info: info.st_size)
    snapshot = retention.batch_snapshot()
    assert not snapshot[rev]['reasons']
    original = os.lstat

    def different_owner(name, *args, **kwargs):
        info = original(name, *args, **kwargs)
        if Path(name) == bad:
            return SimpleNamespace(st_mode=info.st_mode, st_uid=info.st_uid + 1,
                                   st_dev=info.st_dev, st_ino=info.st_ino)
        return info

    expected = 'Git 登记文件' if target == 'index' else '目录不属于'
    monkeypatch.setattr(os, 'lstat', different_owner)
    status = Mock(wraps=retention.check_clean)
    monkeypatch.setattr(retention, 'check_clean', status)
    assert retention.preview(True) == 0
    output = capsys.readouterr().out
    assert '保留,old,' + rev + ',' + expected in output
    status.assert_not_called()
    with pytest.raises(RuntimeError, match=expected):
        retention.remove_one(rev, snapshot)
    status.assert_not_called()
    assert path.exists() and retention.matching_git(path) and not list(retention.AUDIT.iterdir())


@pytest.mark.parametrize('failure', ['missing', 'file', 'unreadable', 'replaced', 'registration'])
def test_scan_failure_is_local(state, monkeypatch, failure):
    base = retention.BASE
    registrations = retention.ROOT / '.git/worktrees'
    refs = collections.defaultdict(set)
    for name in (A, B):
        (base / name).mkdir()
        (registrations / name).mkdir(parents=True)
    bad = base / A
    if failure in ('missing', 'file'):
        bad.rmdir()
        if failure == 'file':
            bad.touch()
    else:
        sub = (registrations / A if failure == 'registration' else bad) / 'sub'
        sub.mkdir()
        original = os.scandir

        def scandir(folder):
            if Path(folder) == sub:
                if failure != 'replaced':
                    raise PermissionError()
                sub.rename(sub.with_name('old'))
                sub.mkdir()
            return original(folder)

        monkeypatch.setattr(os, 'scandir', scandir)
    retention.scan_trees({A: {}, B: {}}, refs)
    assert any('扫描' in message for message in refs[A])
    assert not refs[B]


def test_disappearing_checkout_during_birth_lookup(state, monkeypatch):
    base = retention.BASE
    (base / A).mkdir()
    (base / B).mkdir()
    monkeypatch.setattr(retention, 'records', lambda *_: ({A: 100, B: 100}, C, {}, C))
    monkeypatch.setattr(retention, 'git', lambda *_: C)

    def stat_command(*args):
        if base / A in args:
            if (base / A).exists():
                (base / A).rmdir()
            raise subprocess.CalledProcessError(1, args)
        assert args[-1] == base / B
        return '10\n'

    monkeypatch.setattr(retention, 'command', stat_command)
    rows, refs = retention.inventory()
    assert '工作树目录消失或无法读取' in refs[A]
    assert rows[B]['identity'] == ((base / B).stat().st_ino, '10', C)


@pytest.mark.parametrize('owner,mode,reason', [
    (0, 0o755, '不属于'), (0, 0o777, '不属于'),
    (1000, 0o555, '缺少'), (1000, 0o600, '缺少'), (1000, 0o300, '缺少'),
    (1000, 0o700, None),
])
def test_directory_permissions(owner, mode, reason):
    problem = retention.directory_problem(SimpleNamespace(st_uid=owner, st_mode=0o040000 | mode), 1000)
    if reason:
        assert reason in problem
    else:
        assert problem is None


@pytest.fixture
def state(tmp_path, monkeypatch):
    base = tmp_path / '.deploy_state/checkouts'
    base.mkdir(parents=True)
    (base.parent / 'backend.lock').touch()
    monkeypatch.setattr(retention, 'BASE', base)
    monkeypatch.setattr(retention, 'ROOT', tmp_path)
    monkeypatch.setattr(retention, 'STATE', base.parent)
    audit = tmp_path / 'journal'
    audit.mkdir(mode=0o700)
    monkeypatch.setattr(retention, 'AUDIT', audit)
    if os.name == 'nt':
        monkeypatch.setitem(sys.modules, 'fcntl', SimpleNamespace(flock=Mock(), LOCK_EX=2, LOCK_NB=4))
    return base.parent


def test_running_process(tmp_path):
    pid = tmp_path / '42'
    (pid / 'fd').mkdir(parents=True)
    (pid / 'status').write_text('State: S')
    (pid / 'environ').write_text('PYTHONPATH=/checkouts/' + C)
    (pid / 'cmdline').write_bytes(b'node\0/checkouts/' + A.encode() + b'/index.js')
    (pid / 'maps').write_text('/checkouts/' + B + '/mapped')
    refs = collections.defaultdict(set)
    retention.processes(refs, tmp_path)
    assert set(refs) == {A, B, C}
    (pid / 'status').write_text('State: Z')
    refs.clear()
    retention.processes(refs, tmp_path)
    assert not refs


def test_receipts_and_incomplete_release(state):
    color = state / 'colorwork'
    color.mkdir()
    for name in ('current', 'success'):
        (color / (name + '.json')).write_text(json.dumps(
            dict(status='succeeded', source=str(state / 'checkouts' / C))))
    (state / 'backend-success.json').write_text(json.dumps(dict(status='updated', revision=A, previous=B)))
    refs = collections.defaultdict(set)
    retention.records(state, refs)
    assert set(refs) == {A, B, C, retention.UNRESOLVED}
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
        monkeypatch.setattr(Path, 'lstat', lambda path: SimpleNamespace(st_mode=0o120777, st_ino=42)
                            if path == base / A else original(path))
    else:
        (base / A).symlink_to(state, target_is_directory=True)
    monkeypatch.setattr(retention, 'records', lambda *_: ({A: 100}, B, {}, C))
    monkeypatch.setattr(retention, 'git', lambda *_: B)
    monkeypatch.setattr(retention, 'command', lambda *_: '1\n1')
    rows, _ = retention.inventory()
    assert all('非标准目录或软链接' in row['reasons'] for row in rows.values())
    with pytest.raises(ValueError):
        retention.remove_one('../' + A, {})


def test_hardlinks(tmp_path, monkeypatch):
    monkeypatch.setattr(retention, 'allocated', lambda s: s.st_size)
    first, second = tmp_path / A, tmp_path / B
    first.mkdir()
    second.mkdir()
    file = first / 'shared'
    file.write_bytes(b'abc')
    os.link(file, second / 'copy')
    monkeypatch.setattr(retention, 'BASE', tmp_path)
    if os.name == 'nt':
        # Win32 enumeration lacks link counts. Query the actual NTFS inode instead.
        from contextlib import contextmanager
        original = os.scandir
        @contextmanager
        def scandir(path):
            with original(path) as entries:
                yield (SimpleNamespace(name=e.name, path=e.path, is_dir=e.is_dir,
                                       is_symlink=e.is_symlink, stat=Path(e.path).stat) for e in entries)
        monkeypatch.setattr(os, 'scandir', scandir)

    def estimate(paths):
        rows = {path.name: dict(reasons=set()) for path in paths}
        return retention.released(rows, retention.scan_trees(rows, collections.defaultdict(set), True))
    assert estimate([first]) == 0
    assert estimate([first, second]) == 3
    os.link(file, tmp_path / 'outside')
    assert estimate([first, second]) == 0


def test_lock_busy(state, monkeypatch):
    if os.name == 'nt':
        sys.modules['fcntl'].flock.side_effect = BlockingIOError()
    with (state / 'backend.lock').open('rb') as held:
        if os.name != 'nt':
            import fcntl
            fcntl.flock(held, fcntl.LOCK_EX)
        with pytest.raises(retention.DeploymentBusy):
            retention.remove_one(A, {})
        with pytest.raises(retention.DeploymentBusy):
            retention.preview(False)


def test_five_rollback_points_and_reprepared_version(state, monkeypatch):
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
    _, live, _, _ = retention.records(state, refs)
    for rev in revisions:
        path = state / 'checkouts' / rev
        path.mkdir()
        admin = state.parent / '.git/worktrees' / rev
        admin.mkdir(parents=True)
        (path / '.git').write_text('gitdir: ' + admin.as_posix())
        (admin / 'gitdir').write_text((path / '.git').as_posix())
    listing = '\n\n'.join(f"worktree {state / 'checkouts' / rev}\nHEAD {rev}\ndetached"
                             for rev in revisions if rev != revisions[5])
    monkeypatch.setattr(retention, 'git', lambda *args: live if args[0] == 'rev-parse' else listing)
    monkeypatch.setattr(retention, 'command', lambda *_: '1\n' * len(revisions))
    rows, refs = retention.inventory()
    assert '最近五个可回退版本' not in refs[revisions[5]]
    assert '缺少本次准备后的启用证据' in refs[revisions[1]]
    assert '缺少本次准备后的启用证据' in refs[revisions[-1]]
    assert sum('最近五个可回退版本' in r for r in refs.values()) == 5
    assert '最近五个可回退版本' not in refs[revisions[2]]


def test_link_target_must_point_inside_checkout(state):
    refs = collections.defaultdict(set)
    base = state / 'checkouts'
    retention.link_reference(refs, str(state / 'tool'), str(state / 'cache' / A / 'cli'))
    retention.link_reference(refs, str(base / B / 'internal'), str(base / B / 'bin'))
    retention.link_reference(refs, str(base / B / 'other'), str(base / C / 'bin'))
    assert set(refs) == {C}


@pytest.mark.parametrize('chunk', [1, 2, 7, 262144])
def test_link_frames(chunk):
    value = b'/link\0../a\0/a/link\0../b\0'
    assert list(retention.link_pairs(io.BytesIO(value), chunk)) == [('/link', '../a'), ('/a/link', '../b')]
    with pytest.raises(ValueError):
        list(retention.link_pairs(io.BytesIO(value[:-1]), chunk))


def test_service_sources_and_boundaries(tmp_path):
    home, etc, spool = tmp_path / 'user', tmp_path / 'etc', tmp_path / 'spool'
    for path, rev in [(home / '.pm2/dump.pm2', A), (etc / 'cron.d/job', B), (spool / 'ubuntu', C)]:
        path.parent.mkdir(parents=True)
        path.write_text('/checkouts/' + rev)
    refs = collections.defaultdict(set)
    units = retention.service_files(refs, [home], etc, spool)
    assert home / '.config/systemd/user' in units
    assert set(refs) == {A, B, C}
    retention.collect(refs, 'd' * 64 + ' ' + 'F' + 'e' * 40, 'digest')
    assert set(refs) == {A, B, C}


def test_snapshot_drift(state, monkeypatch):
    def row(inode, head=A):
        return dict(identity=(inode, '10', head), reasons=set())
    original = {A: row(1), B: row(3)}
    monkeypatch.setattr(retention, 'inventory', lambda: (latest, {}))
    for latest in ({A: row(1), B: row(3), C: row(4)}, {A: row(1, C), B: row(3, C)}):
        with pytest.raises(RuntimeError):
            retention.validate_snapshot(original)
    latest = {A: row(2), B: row(3)}
    retention.validate_snapshot(original)
    assert any('替换' in message for message in original[A]['reasons'])
    assert not original[B]['reasons']
    latest = {B: row(3)}
    latest[B]['reasons'].add('new reference')
    retention.validate_snapshot(original)
    assert any('消失' in message for message in original[A]['reasons'])
    assert original[B]['reasons'] == {'new reference'}


def test_approval_validation(tmp_path):
    path = tmp_path / 'approved.txt'
    for data in ('', '../' + A, A + '\n' + A, A[:12], A + ' ' + B, ' ' + A):
        path.write_text(data)
        with pytest.raises(ValueError):
            retention.approval(path)
    path.write_text(A + '\n' + B + '\n', encoding='utf-8-sig')
    assert retention.approval(path) == [A, B]
    if os.name != 'nt':
        path.chmod(0o666)
        with pytest.raises(ValueError):
            retention.approval(path)
        link = tmp_path / 'wrong'
        link.symlink_to(path)
        with pytest.raises(OSError):
            retention.approval(link)


def test_interrupted_audit_blocks_next_run(state):
    retention.audit_ready()
    for action in ('removing', 'failed'):
        retention.receipt(A, action)
        with pytest.raises(RuntimeError):
            retention.audit_ready()
    retention.receipt(A, 'removed')
    retention.audit_ready()


def test_partial_result_exit_code(state, monkeypatch, capsys):
    approved = state / 'approved'
    approved.write_text(A + '\n' + B + '\n' + C)
    monkeypatch.setattr(sys, 'argv', ['checkout_retention.py', '--apply', str(approved)])
    original = retention.content
    monkeypatch.setattr(retention, 'content', lambda path: 'fd410411419d40079742fdbc36dec028'
                        if str(path).replace('\\', '/') == '/etc/machine-id' else original(path))
    monkeypatch.setattr(retention, 'batch_snapshot', lambda: {A: {}, B: {}, C: {}})
    monkeypatch.setattr(retention.time, 'sleep', Mock())
    def remove(rev, snapshot):
        assert rev in snapshot
        if rev == B:
            raise subprocess.CalledProcessError(128, ['runuser', 'git', 'worktree', 'remove', rev])
        retention.receipt(rev, 'removed')
    monkeypatch.setattr(retention, 'remove_one', remove)
    assert retention.main() == 1
    events = [json.loads(line) for line in capsys.readouterr().err.splitlines()]
    assert [e['action'] for e in events] == ['start', 'removed', 'failed', 'removed', 'finished']
    assert events[2]['command'] == 'git worktree' and events[2]['returncode'] == 128
    assert events[-1]['failed'] == [B]


@pytest.fixture
def repository(state, monkeypatch):
    root = state.parent
    def git(*args):
        return subprocess.check_output(['git', '-C', root, *args], text=True)
    git('init', '-q')
    (root / '.gitignore').write_text('backend/.env\nbackend/uploads/\nbackend/data/\n'
                                     'colorwork-workbench/.wrangler/\ncolorwork-workbench/node_modules/\n')
    git('add', '.gitignore')
    git('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'baseline')
    rev = git('rev-parse', 'HEAD').strip()
    path = state / 'checkouts' / rev
    git('worktree', 'add', '--detach', '-q', path, rev)
    (root / 'backend').mkdir()
    (root / 'backend/.env').touch()
    (path / 'backend').mkdir()
    env = path / 'backend/.env'
    if os.name == 'nt':
        env.touch()
        symlink, resolve = Path.is_symlink, Path.resolve
        monkeypatch.setattr(Path, 'is_symlink', lambda p: p == env or symlink(p))
        monkeypatch.setattr(Path, 'resolve', lambda p, *a, **kw: root / 'backend/.env'
                            if p == env else resolve(p, *a, **kw))
    else:
        env.symlink_to(root / 'backend/.env')
    monkeypatch.setattr(retention, 'git', git)
    return path, git


def test_real_ignored_and_unmerged(repository):
    path, git = repository
    assert retention.check_clean(path.name) is None
    assert retention.matching_git(path)
    for relative in ('backend/data/archive.db', 'backend/uploads/example', 'untracked.txt',
                     'colorwork-workbench/.wrangler/state/v3/local.sqlite'):
        file = path / relative
        file.parent.mkdir(parents=True, exist_ok=True)
        file.touch()
        assert retention.check_clean(path.name)
        file.unlink()
        parent = file.parent
        while parent not in (path, path / 'backend'):
            parent.rmdir()
            parent = parent.parent
    assert retention.check_clean(path.name) is None
    git('-C', path, '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
        'commit', '--allow-empty', '-qm', 'unmerged')
    assert '未并入' in retention.check_clean(git('-C', path, 'rev-parse', 'HEAD').strip())
    (retention.ROOT / '.git/worktrees' / path.name / 'gitdir').write_text('wrong')
    assert not retention.matching_git(path)


@pytest.mark.skipif(os.name == 'nt', reason='Uses Linux symlinks and find')
@pytest.mark.parametrize('lock_during_removal', [False, True])
def test_linux_references_and_removal(repository, monkeypatch, capsys, lock_during_removal):
    path, git = repository
    root = retention.ROOT
    rev = path.name
    alias = root / 'alias'
    alias.symlink_to(retention.BASE)
    external = root / 'external'
    external.symlink_to(alias / rev)
    refs = collections.defaultdict(set)
    retention.link_reference(refs, str(external), str(alias / rev))
    assert rev in refs
    external.unlink()
    alias.unlink()
    env = path / 'backend/.env'
    env.unlink()
    env.symlink_to(root / 'wrong')
    assert retention.check_clean(rev)
    env.unlink()
    env.symlink_to(root / 'backend/.env')
    modules = path / 'colorwork-workbench/node_modules'
    modules.mkdir(parents=True)
    (modules / 'escape').symlink_to(root)
    retention.scan_trees({rev: {}}, refs)
    assert '非预期软链接' in refs[rev]
    (modules / 'escape').unlink()

    # Isolate only OS data sources. Exercise the real find, references, locks,
    # git status, snapshot validation, audit, removal and postcondition checks.
    proc = root / 'proc'
    proc.mkdir()
    original_processes = retention.processes
    monkeypatch.setattr(retention, 'processes', lambda refs: original_processes(refs, proc))
    def inventory():
        refs = collections.defaultdict(set)
        return {rev: dict(reasons=refs[rev], identity=path.stat().st_ino, created='old')}, refs
    monkeypatch.setattr(retention, 'inventory', inventory)
    popen = subprocess.Popen
    def launch(args, **kwargs):
        if args[0] == 'timeout':
            args = ['find', root, *args[args.index('-path'):]]
        return popen(args, **kwargs)
    monkeypatch.setattr(subprocess, 'Popen', launch)
    command = retention.command
    monkeypatch.setattr(retention, 'command', lambda *args: 'WorkingDirectory=/srv'
                        if args[0] == 'systemctl' else command(*args))
    def isolated_path(value):
        text = str(value)
        if text.startswith(('/home', '/etc', '/root', '/run', '/usr', '/var', '/proc')):
            return root / text.lstrip('/')
        return Path(value)
    monkeypatch.setattr(retention, 'Path', isolated_path)
    for name in ('home', 'proc/self', 'root/.config/systemd/user'):
        (root / name).mkdir(parents=True, exist_ok=True)
    (root / 'proc/self/mountinfo').touch()
    unit = root / 'root/.config/systemd/user/test.service'
    snapshot = retention.batch_snapshot()
    cache = modules / 'nested/__pycache__'
    cache.mkdir(parents=True)
    bytecode = cache / 'module.pyc'
    bytecode.touch(mode=0o400)
    cache.chmod(0o555)
    try:
        assert retention.preview(True) == 0
        output = capsys.readouterr().out
        assert '保留,old,' + rev + ',清理账号 ubuntu 缺少' in output
        with pytest.raises(RuntimeError, match='清理账号 ubuntu 缺少'):
            retention.remove_one(rev, snapshot)
        assert bytecode.exists() and retention.matching_git(path) and not list(retention.AUDIT.iterdir())
    finally:
        cache.chmod(0o755)
    if os.getuid() == 0:
        os.chown(cache, 65534, -1)
        try:
            assert retention.preview(True) == 0
            assert '保留,old,' + rev + ',目录不属于' in capsys.readouterr().out
            with pytest.raises(RuntimeError, match='目录不属于'):
                retention.remove_one(rev, snapshot)
            assert bytecode.exists() and not list(retention.AUDIT.iterdir())
        finally:
            os.chown(cache, 0, -1)
    unit.write_text('WorkingDirectory=' + str(path))
    with pytest.raises(RuntimeError, match='In use'):
        retention.remove_one(rev, snapshot)
    assert path.exists()
    unit.unlink()
    (path / 'untracked').touch()
    with pytest.raises(RuntimeError, match='dirty'):
        retention.remove_one(rev, snapshot)
    (path / 'untracked').unlink()
    assert retention.preview(True) == 0
    assert rev in capsys.readouterr().out
    assert path.exists()
    if lock_during_removal:
        original_receipt = retention.receipt
        def lock_after_intent(revision, action, **data):
            original_receipt(revision, action, **data)
            if action == 'removing':
                git('worktree', 'lock', path)
        monkeypatch.setattr(retention, 'receipt', lock_after_intent)
        with pytest.raises(subprocess.CalledProcessError) as caught:
            retention.remove_one(rev, snapshot)
        failure = retention.read(retention.AUDIT / (rev + '.json'))
        assert failure['action'] == 'failed' and failure['returncode'] == caught.value.returncode
        assert path.is_dir()
        with pytest.raises(RuntimeError, match='Unresolved'):
            retention.remove_one(rev, snapshot)
        return
    retention.remove_one(rev, snapshot)
    assert not path.exists()
    assert not (root / '.git/worktrees' / rev).exists()
    assert retention.read(retention.AUDIT / (rev + '.json'))['action'] == 'removed'



@pytest.mark.skipif(os.name == 'nt', reason='Linux directory descriptors, FIFO and symlink checks')
def test_no_follow_on_lock_and_receipt(state):
    lock = state / 'backend.lock'
    lock.unlink()
    other = state / 'other'
    other.touch()
    lock.symlink_to(other)
    with pytest.raises(OSError):
        with retention.deployment_lock():
            pytest.fail('accepted substituted lock')
    parent = state / 'parent'
    parent.symlink_to(state)
    with pytest.raises(OSError):
        retention.content(parent / 'other')
    fifo = state / 'fifo'
    os.mkfifo(fifo)
    with pytest.raises(ValueError):
        retention.content(fifo)


@pytest.mark.skipif(os.name == 'nt', reason='Linux deployment layout')
def test_navigation_only_release(repository, state, monkeypatch):
    path, git = repository
    navigation = state / 'color-guide-navigation'
    navigation.mkdir()
    manifest = state.parent / 'backend/app/system/navigation_access_manifest.json'
    manifest.parent.mkdir(parents=True)
    manifest.write_text('{}')
    git('add', str(manifest))
    git('-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', 'commit', '-qm', 'navigation')
    head = git('rev-parse', 'HEAD').strip()
    artifact = 'a' * 64
    static = state / 'static'
    monkeypatch.setattr(retention, 'STATIC', static)
    version = static / 'versions' / artifact
    version.mkdir(parents=True)
    (static / 'current').symlink_to(version)
    (state / 'ark-dist').symlink_to(static / 'current')
    receipt = navigation / 'success.json'
    receipt.write_text(json.dumps(dict(candidate=head, status='succeeded', checkout_clean=True, artifact=artifact)))
    assert retention.navigation(head, path.name)
    (state / 'ark-dist').unlink()
    (state / 'ark-dist').symlink_to(version)
    assert not retention.navigation(head, path.name)


def test_incomplete_events_nested_receipts_and_recovery_units(state):
    color = state / 'colorwork'
    color.mkdir()
    for name in ('current', 'success'):
        (color / (name + '.json')).write_text(json.dumps(
            dict(status='succeeded', source=str(state / 'checkouts' / C))))
    (state / 'backend-success.json').write_text(json.dumps(dict(status='unchanged', revision=A, previous=B)))
    attempt = state / 'storage-cutover/move'
    attempt.mkdir(parents=True)
    (attempt / 'state.json').write_text(json.dumps(dict(revision='d' * 40)))
    (color / ('previous-unit-' + A + '-attempt.service')).write_text('WorkingDirectory=' + 'e' * 40)
    (state / ('beijing-service-events-' + A + '.json')).write_text(json.dumps([
        dict(revision=A, previous=B, phase='http-ready'),
        dict(revision=A, previous=B, phase='rollback-start-requested')]))
    refs = collections.defaultdict(set)
    retention.records(state, refs)
    assert all('服务切换未完成或已回滚' in refs[n] for n in (A, B))
    assert '专项发布或恢复记录' in refs['d' * 40]
    assert '当前或未完成切换的服务文件' in refs['e' * 40]


def test_generated_whitelist_and_local_data(state):
    root = state / 'checkouts' / A
    work = root / 'colorwork-workbench'
    config = work / '.wrangler/deploy/config.json'
    config.parent.mkdir(parents=True)
    config.touch()
    assert retention.generated(root, 'colorwork-workbench/.wrangler/')
    (work / '.wrangler/state').mkdir()
    assert not retention.generated(root, 'colorwork-workbench/.wrangler/')
    modules = work / 'node_modules'
    modules.mkdir()
    (modules / 'runtime.sqlite').touch()
    refs = collections.defaultdict(set)
    retention.scan_trees({A: {}}, refs)
    assert '依赖目录中有数据文件' in refs[A]


def test_lock_busy_preview_exits_success(state, monkeypatch, capsys):
    monkeypatch.setattr(sys, 'argv', ['checkout_retention.py'])
    original = retention.content
    monkeypatch.setattr(retention, 'content', lambda path: 'fd410411419d40079742fdbc36dec028'
                        if str(path).replace('\\', '/') == '/etc/machine-id' else original(path))
    with (state / 'backend.lock').open('rb') as held:
        if os.name == 'nt':
            sys.modules['fcntl'].flock.side_effect = BlockingIOError()
        else:
            import fcntl
            fcntl.flock(held, fcntl.LOCK_EX)
        assert retention.main() == 0
    assert json.loads(capsys.readouterr().err.splitlines()[-1])['action'] == 'skipped'


@pytest.mark.skipif(os.name == 'nt', reason='Real pnpm-style relative symlinks on Linux')
def test_only_exact_pnpm_project_registration_is_exempt(state, monkeypatch):
    projects = state.parent / 'store/v10/projects'
    projects.mkdir(parents=True)
    monkeypatch.setattr(retention, 'PNPM_PROJECTS', projects)
    work = retention.BASE / A / 'colorwork-workbench'
    work.mkdir(parents=True)
    short = hashlib.sha256(os.fsencode(work)).hexdigest()[:32]

    def protected(directory, name, target):
        directory.mkdir(exist_ok=True, parents=True)
        path = directory / name
        path.symlink_to(os.path.relpath(target, directory))
        refs = collections.defaultdict(set)
        retention.link_reference(refs, str(path), os.readlink(path))
        path.unlink()
        return bool(refs.get(A))

    assert not protected(projects, short, work)
    assert protected(projects, 'x' * 32, work)
    assert protected(projects, '0' * 32, work)
    assert protected(projects, short + '0', work)
    assert protected(projects, short, work.parent)
    assert protected(projects, short, work / 'dist')
    assert protected(projects / 'nested', short, work)
    assert protected(projects.parent.parent / 'v11/projects', short, work)
    alias = state / 'alias'
    alias.symlink_to(work)
    assert protected(projects, short, alias)


def test_elapsed_limit_never_aborts_a_started_removal(monkeypatch, capsys):
    now = [0]
    snapshots = []
    completed = []

    def scan():
        now[0] += 10
        return {A: {}, B: {}}

    def remove(rev, snapshot):
        snapshots.append(snapshot)
        now[0] += retention.BATCH_SECONDS
        completed.append(rev)

    monkeypatch.setattr(retention.time, 'monotonic', lambda: now[0])
    monkeypatch.setattr(retention.time, 'sleep', Mock())
    monkeypatch.setattr(retention, 'batch_snapshot', scan)
    monkeypatch.setattr(retention, 'remove_one', remove)
    assert retention.apply([A, B]) == ([], [B])
    assert completed == [A]
    events = [json.loads(line) for line in capsys.readouterr().err.splitlines()]
    assert [row['action'] for row in events] == ['removed', 'paused']
    assert events[-1]['reason'] == 'time-limit'
    assert events[-1]['pending'] == [B]


def test_publisher_can_acquire_lock_between_removals(state, monkeypatch):
    snapshot = {A: {}, B: {}, C: {}}
    prepare = Mock(return_value=snapshot)
    attempts = []

    def remove(rev, rows):
        assert rows is snapshot
        attempts.append(rev)
        with retention.deployment_lock():
            assert rev == A

    with (state / 'backend.lock').open('rb') as publisher:
        def publish(seconds):
            assert seconds > 0
            if os.name == 'nt':
                sys.modules['fcntl'].flock.side_effect = BlockingIOError()
            else:
                import fcntl
                fcntl.flock(publisher, fcntl.LOCK_EX | fcntl.LOCK_NB)
        monkeypatch.setattr(retention.time, 'sleep', publish)
        monkeypatch.setattr(retention, 'batch_snapshot', prepare)
        monkeypatch.setattr(retention, 'remove_one', remove)
        assert retention.apply([A, B, C]) == ([], [B, C])
    assert attempts == [A, B]
    prepare.assert_called_once_with()


def test_batch_slow_scan_outside_lock_and_fresh_identity(state, monkeypatch):
    refs = collections.defaultdict(set)
    original = {A: dict(reasons=refs[A], identity=(1, 'old', B))}
    monkeypatch.setattr(retention, 'inventory', lambda: (original, refs))
    phases = []

    def slow(label):
        with retention.deployment_lock():
            phases.append(label)

    monkeypatch.setattr(retention, 'references', lambda refs: slow('links'))
    monkeypatch.setattr(retention, 'scan_trees', lambda rows, refs: slow('trees'))
    snapshot = retention.batch_snapshot()
    assert phases == ['links', 'trees']
    latest = {A: dict(reasons=set(), identity=(2, 'new', C))}
    monkeypatch.setattr(retention, 'inventory', lambda: (latest, refs))
    with pytest.raises(RuntimeError, match='changed since scan'):
        retention.remove_one(A, snapshot)
    assert phases == ['links', 'trees']
