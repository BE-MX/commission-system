"""Beijing detached checkout retention. Preview by default. JSON lines go to journald."""
import argparse
import collections
from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

ROOT = Path('/home/ubuntu/commission-system')
STATE = ROOT / '.deploy_state'
BASE = STATE / 'checkouts'
SHA = re.compile('[a-f0-9]{40}')
ZONE = timezone(timedelta(hours=8))


def command(*args):
    return subprocess.check_output(args, stderr=subprocess.DEVNULL, timeout=900).decode(errors='surrogateescape')


def git(*args):
    # Never run repository hooks or git configuration as root.
    return command('runuser', '-u', 'ubuntu', '--', 'git', '--no-optional-locks',
                   '-C', ROOT, *args)


def read(path):
    if not stat.S_ISREG(path.lstat().st_mode):
        raise ValueError('Invalid receipt')
    return json.loads(path.read_text())


def records(state, refs):
    success = state / 'backend-success.json'
    live = read(success)
    current = read(state / 'colorwork/current.json')
    color = read(state / 'colorwork/success.json')
    if (live['status'] not in ('updated', 'unchanged') or current != color
            or color['status'] != 'succeeded'
            or not SHA.fullmatch(live['revision']) or not SHA.fullmatch(live['previous'])
            or not SHA.fullmatch(Path(color['source']).name)
            or Path(color['source']).parent != state / 'checkouts'):
        raise ValueError('Deployment incomplete')
    for item in (live, current, color):
        for rev in SHA.findall(json.dumps(item)):
            refs[rev].add('当前成功记录或上一版')
    completed = {}
    prepared = {}
    for p in state.glob('backend-prepared-*.json'):
        item = read(p)
        rev, prev = item['revision'], item['previous']
        if not SHA.fullmatch(rev) or not SHA.fullmatch(prev) or p.name != f'backend-prepared-{rev}.json':
            raise ValueError('Invalid preparation')
        prepared[rev] = p.stat().st_mtime
        if prepared[rev] >= success.stat().st_mtime:
            for name in (rev, prev):
                refs[name].add('准备时间不早于最近成功发布')
        elif prev != rev:
            completed[prev] = max(completed.get(prev, 0), prepared[rev])
    for p in state.glob('beijing-service-events-*.json'):
        event = read(p)[-1]
        rev = event['revision']
        if p.name != f'beijing-service-events-{rev}.json' or not SHA.fullmatch(rev):
            raise ValueError('Invalid service event')
        if event['phase'] == 'http-ready':
            completed[rev] = max(completed.get(rev, 0), p.stat().st_mtime)
        else:
            for name in (rev, event['previous']):
                refs[name].add('服务切换未完成或已回滚')
    for rev in sorted(completed, key=completed.get, reverse=True)[:5]:
        refs[rev].add('最近五个可回退版本')
    for rev, stamp in prepared.items():
        if completed.get(rev, 0) < stamp:
            refs[rev].add('缺少本次准备后的启用证据')
        if stamp > time.time() - 7 * 86400:
            refs[rev].add('七天内准备')
    for p in (state / 'colorwork').glob('prepared-*.json'):
        if p.stat().st_mtime >= (state / 'colorwork/success.json').stat().st_mtime:
            refs[p.stem[9:]].add('色彩工作台待核实')
    for parent in (state, state / 'colorwork'):
        for p in parent.glob('*.json'):
            if re.search('current|success|journal|rollback|recovery|pending|runtime-input', p.name):
                for rev in SHA.findall(json.dumps(read(p))):
                    refs[rev].add('发布或恢复记录引用')
    return prepared, live['revision']


def collect(refs, text, reason):
    for rev in SHA.findall(text):
        refs[rev].add(reason)


def processes(refs, proc=Path('/proc')):
    for pid in proc.iterdir():
        if not pid.name.isdecimal():
            continue
        try:
            for name in ('cmdline', 'maps'):
                collect(refs, (pid / name).read_bytes().decode(errors='ignore'), '运行进程')
            for link in [pid / 'cwd', pid / 'exe', pid / 'root', *(pid / 'fd').iterdir()]:
                try:
                    collect(refs, os.readlink(link), '运行进程')
                except (FileNotFoundError, ProcessLookupError):
                    continue
        except (FileNotFoundError, ProcessLookupError):
            if pid.exists() and (pid / 'cmdline').exists():
                raise


def runtime_references(refs):
    processes(refs)
    collect(refs, command('systemctl', 'show', '--all', '--property=ExecStart,ExecStartPre,ExecStartPost,'
                          'ExecStop,ExecReload,WorkingDirectory,RootDirectory,FragmentPath', '*.service'),
            '已加载服务')
    for directory in ('/etc/systemd/system', '/run/systemd/system', '/usr/lib/systemd/system',
                      '/run/systemd/transient', '/etc/systemd/user', '/usr/lib/systemd/user'):
        for p in Path(directory).rglob('*'):
            if p.suffix in ('.service', '.conf', '.socket', '.timer', '.path', '.mount') and p.is_file():
                collect(refs, p.read_text(errors='ignore'), '服务配置')
    collect(refs, Path('/proc/self/mountinfo').read_text(), '挂载点')


def link_reference(refs, path, target):
    target = os.path.normpath(os.path.join(os.path.dirname(path), target))
    prefix = str(BASE) + os.sep
    if not target.startswith(prefix):
        return
    rev = target[len(prefix):].split(os.sep, 1)[0]
    if SHA.fullmatch(rev) and not path.startswith(str(BASE / rev) + os.sep):
        refs[rev].add('外部软链接')


def references(refs):
    runtime_references(refs)
    # Stream links. Ignore only references internal to the same removable tree.
    with subprocess.Popen(['find', ROOT, '/etc/systemd/system', '/opt', '/usr/local',
                           '-type', 'l', '-printf', r'%p\0%l\0'], stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL) as child:
        pending = b''
        while chunk := child.stdout.read(262144):
            parts = (pending + chunk).split(b'\0')
            count = (len(parts) - 1) // 2 * 2
            pending = b'\0'.join(parts[count:])
            for i in range(0, count, 2):
                path, dest = os.fsdecode(parts[i]), os.fsdecode(parts[i+1])
                if '/' not in dest and dest not in ('.', '..') and not SHA.fullmatch(dest):
                    continue
                link_reference(refs, path, dest)
        if pending or child.wait():
            raise RuntimeError('Link inventory incomplete')
    runtime_references(refs)


def registration(base, listing):
    valid = set()
    for row in listing.strip().split('\n\n'):
        lines = row.splitlines()
        if not lines:
            continue
        path = Path(lines[0].removeprefix('worktree '))
        if path.parent == base and lines == [f'worktree {path}', f'HEAD {path.name}', 'detached']:
            valid.add(path.name)
    return valid


def inventory():
    if BASE.resolve(strict=True) != BASE or not BASE.is_dir() or BASE.is_mount():
        raise ValueError('Unsafe checkout root')
    refs = collections.defaultdict(set)
    prepared, live = records(STATE, refs)
    if git('rev-parse', 'HEAD').strip() != live:
        raise ValueError('Live revision mismatch')
    valid = registration(BASE, git('worktree', 'list', '--porcelain'))
    paths = sorted(BASE.iterdir())
    if not paths:
        return {}, refs
    births = command('stat', '-c', '%W', '--', *paths).splitlines()
    rows = {}
    for p, stamp in zip(paths, births, strict=True):
        rev = p.name
        reasons = refs[rev]
        if not SHA.fullmatch(rev) or not stat.S_ISDIR(p.lstat().st_mode) or p.resolve() != p:
            reasons.add('非标准目录或软链接')
        elif rev not in valid or rev not in prepared:
            reasons.add('缺少匹配的独立工作树登记或准备记录')
        else:
            try:
                if not matching_git(p):
                    reasons.add('Git 双向登记异常')
            except (OSError, UnicodeError):
                reasons.add('无法核实 Git 登记')
        if int(stamp) > prepared.get(rev, 0):
            reasons.add('目录晚于准备记录或无记录')
        if int(stamp) <= 0 or int(stamp) >= time.time() - 7 * 86400:
            reasons.add('七天内创建或创建日期未知')
        rows[rev] = dict(created=datetime.fromtimestamp(int(stamp), ZONE).isoformat()
                         if int(stamp) > 0 else None, reasons=reasons)
    return rows, refs


def matching_git(p):
    admin = ROOT / '.git/worktrees' / p.name
    marker = p / '.git'
    back = admin / 'gitdir'
    return (admin.resolve() == admin and stat.S_ISREG(marker.lstat().st_mode)
            and stat.S_ISREG(back.lstat().st_mode)
            and marker.read_text().strip() == 'gitdir: ' + admin.as_posix()
            and back.read_text().strip() == marker.as_posix())


def allocated(info):
    return info.st_blocks * 512


def estimate(paths):
    # Count allocated regular file blocks only if all names will disappear.
    total = 0
    links = collections.Counter()
    for path in paths:
        for directory, _, files in os.walk(path, onerror=raise_error):
            for name in files:
                s = (Path(directory) / name).lstat()
                if stat.S_ISREG(s.st_mode):
                    key = s.st_dev, s.st_ino
                    if s.st_nlink > 1:
                        links[key] += 1
                        if links[key] != s.st_nlink:
                            continue
                        del links[key]
                    total += allocated(s)
    return total


def raise_error(exc):
    raise exc


def emit(**data):
    print(json.dumps(dict(at=datetime.now(ZONE).isoformat(), **data), ensure_ascii=False), flush=True)


def check_clean(rev):
    path = BASE / rev
    env = path / 'backend/.env'
    if not env.is_symlink() or env.resolve() != (ROOT / 'backend/.env').resolve():
        return False
    uploads = path / 'backend/uploads'
    if os.path.lexists(uploads):
        if uploads.resolve() != uploads or not uploads.is_dir():
            return False
        for directory, dirs, files in os.walk(uploads, onerror=raise_error):
            if files or any((Path(directory) / d).is_symlink() for d in dirs):
                return False
    return not git('-C', path, 'status', '--porcelain', '--untracked-files=normal')


def remove_one(rev):
    import fcntl
    lock = STATE / 'backend.lock'
    if not SHA.fullmatch(rev) or lock.resolve(strict=True) != lock:
        raise ValueError('Invalid target')
    with lock.open('rb') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        rows, refs = inventory()
        if rows[rev]['reasons'] or not check_clean(rev):
            raise RuntimeError('Protected or dirty')
        references(refs)
        if refs[rev]:
            raise RuntimeError('In use or changed')
        latest, _ = inventory()
        if latest[rev]['reasons'] or latest[rev]['created'] != rows[rev]['created'] or not check_clean(rev):
            raise RuntimeError('Changed during scan')
        processes(refs)
        path = BASE / rev
        if refs[rev] or path.resolve(strict=True) != path or not matching_git(path):
            raise RuntimeError('In use or changed')
        emit(action='removing', revision=rev)
        git('worktree', 'remove', path)
        if (os.path.lexists(path) or os.path.lexists(ROOT / '.git/worktrees' / rev)
                or f'worktree {path}\n' in git('worktree', 'list', '--porcelain')):
            raise RuntimeError('Removal incomplete')


def apply(revisions):
    failed = []
    for rev in revisions:
        try:
            remove_one(rev)
        except Exception as error:
            failed.append(rev)
            emit(action='failed', revision=rev, error=type(error).__name__)
        else:
            emit(action='removed', revision=rev)
    return failed


def validate_snapshot(rows):
    import fcntl
    with (STATE / 'backend.lock').open('rb') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        latest, _ = inventory()
        if latest.keys() != rows.keys():
            raise RuntimeError('Checkout inventory changed')
        for name, row in rows.items():
            if latest[name]['created'] != row['created']:
                raise RuntimeError('Checkout replaced')
            row['reasons'].update(latest[name]['reasons'])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--apply', action='store_true', help='Read approved revisions from stdin')
    parser.add_argument('--estimate', action='store_true')
    args = parser.parse_args()
    emit(action='start', mode='apply' if args.apply else 'preview')
    if Path('/etc/machine-id').read_text().strip() != 'fd410411419d40079742fdbc36dec028':
        raise RuntimeError('Unexpected host')
    if args.apply:
        approved = sys.stdin.read().split()
        if args.estimate or not approved or not all(map(SHA.fullmatch, approved)):
            parser.error('Supply approved full revisions only')
        failed = apply(dict.fromkeys(approved))
        emit(action='finished', failed=failed)
        return int(bool(failed))
    rows, refs = inventory()
    references(refs)
    targets = []
    errors = 0
    for rev, row in rows.items():
        if not row['reasons']:
            try:
                if not check_clean(rev):
                    row['reasons'].add('工作树有本地改动')
            except Exception:
                row['reasons'].add('无法核实本地改动')
                errors += 1
    validate_snapshot(rows)
    runtime_references(refs)
    for rev, row in rows.items():
        if not row['reasons']:
            targets.append(BASE / rev)
        emit(action='keep' if row['reasons'] else 'candidate', revision=rev,
             created=row['created'], reasons=sorted(row['reasons']))
    emit(action='finished', candidates=len(targets), errors=errors,
         estimated_bytes=estimate(targets) if args.estimate else None)
    return int(bool(errors))


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as error:
        emit(action='aborted', error=type(error).__name__)
        raise SystemExit(1)
