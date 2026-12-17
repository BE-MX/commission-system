"""Beijing detached checkout retention. Preview by default. JSON lines go to journald."""
import argparse
import collections
import hashlib
from datetime import datetime, timezone, timedelta
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import csv
import sys
import uuid
from contextlib import contextmanager
import time

ROOT = Path('/home/ubuntu/commission-system')
STATE = ROOT / '.deploy_state'
BASE = STATE / 'checkouts'
SHA = re.compile(r'(?<![a-fA-F0-9])[a-f0-9]{40}(?![a-fA-F0-9])')
UNRESOLVED = '73ab8fe68f200dbc053ae4c729ed0b8598d51597'
AUDIT = Path('/var/lib/ark-checkout-retention')
PNPM_PROJECTS = Path('/home/ubuntu/.local/share/pnpm/store/v10/projects')
BATCH_SECONDS = 30 * 60
STATIC = Path('/var/www/.ark-dist-releases')
ZONE = timezone(timedelta(hours=8))


def command(*args):
    timeout = None if args[:1] == ('runuser',) and args[-3:-1] == ('worktree', 'remove') else 900
    return subprocess.check_output(args, stderr=subprocess.DEVNULL, timeout=timeout).decode(errors='surrogateescape')


def git(*args):
    # Never run repository hooks or git configuration as root.
    return command('runuser', '-u', 'ubuntu', '--', 'env', 'HOME=/home/ubuntu', 'git', '--no-optional-locks',
                   '-C', ROOT, *args)


def regular(path, *, trusted=False):
    # Pin each ancestor, including the final parent, before opening the leaf.
    if os.name == 'nt':  # Local fixture tests. The entrypoint requires Beijing Linux.
        if path.is_symlink() or not path.is_file():
            raise ValueError('Unsafe file')
        return path.open('rb')
    directory = os.open('/', os.O_DIRECTORY)
    try:
        for name in path.absolute().parts[1:-1]:
            child = os.open(name, os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=directory)
            os.close(directory)
            directory = child
        fd = os.open(path.name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory)
    finally:
        os.close(directory)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or (trusted and (info.st_uid or info.st_mode & 0o022)):
        os.close(fd)
        raise ValueError('Unsafe file')
    return os.fdopen(fd, 'rb')


def content(path):
    with regular(path) as stream:
        return stream.read().decode(errors='surrogateescape')


def read(path):
    return json.loads(content(path))


def navigation(head, baseline):
    result = read(STATE / 'color-guide-navigation/success.json')
    artifact = result.get('artifact')
    current = STATIC / 'current'
    return (result.get('status') == 'succeeded' and result.get('checkout_clean') is True
            and result.get('candidate') == head and re.fullmatch('[0-9a-f]{64}', artifact or '')
            and set(git('diff', '--name-only', baseline, head, '--', 'backend', 'config').splitlines())
            <= {'backend/app/system/navigation_access_manifest.json'}
            and os.readlink(STATIC.parent / 'ark-dist') == str(current)
            and current.is_symlink() and current.resolve(strict=True) == STATIC / 'versions' / artifact)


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
    for pattern in ('storage-cutover/*/state.json', '*/current.json', '*/pending.json',
                    '*/success.json', 'color-guide-navigation/*/result.json',
                    'colorwork/maintenance/retention-*.json'):
        for path in state.glob(pattern):
            collect(refs, json.dumps(read(path)), '专项发布或恢复记录')
    # Old unit templates are generated for every preparation. Only active recovery
    # attempts need their saved units. Installed units are checked independently.
    for unit in (state / 'colorwork').glob('*.service'):
        owner = next(iter(SHA.findall(unit.name)), None)
        if not owner or owner == Path(color['source']).name or owner not in completed:
            collect(refs, content(unit), '当前或未完成切换的服务文件')
    refs[UNRESOLVED].add('上轮进程引用来源未查清')
    return prepared, live['revision'], completed, Path(color['source']).name


def collect(refs, text, reason):
    for rev in SHA.findall(text):
        refs[rev].add(reason)


def zombie(pid):
    try:
        return bool(re.search(r'^(?:State:\s+Z|Kthread:\s+1)', (pid / 'status').read_text(), re.M))
    except (FileNotFoundError, ProcessLookupError):
        return not pid.exists()


def processes(refs, proc=Path('/proc')):
    for pid in proc.iterdir():
        if not pid.name.isdecimal() or pid.name == str(os.getpid()) or zombie(pid):
            continue
        try:
            for name in ('cmdline', 'maps', 'environ'):
                # Extract only checkout identifiers. Never log arguments or settings.
                data = (pid / name).read_bytes().decode(errors='ignore')
                collect(refs, data, '运行进程 ' + pid.name)
            for link in [pid / 'cwd', pid / 'exe', pid / 'root', *(pid / 'fd').iterdir()]:
                try:
                    collect(refs, os.readlink(link), '运行进程 ' + pid.name)
                except (FileNotFoundError, ProcessLookupError):
                    continue
        except (FileNotFoundError, ProcessLookupError):
            if not zombie(pid):
                raise


def service_files(refs, homes, etc, spool):
    units = [etc / 'systemd/system', etc / 'systemd/user']
    for home in homes:
        units.append(home / '.config/systemd/user')
        for name in ('dump.pm2', 'dump.pm2.bak'):
            path = home / '.pm2' / name
            if path.exists():
                collect(refs, content(path), 'PM2 服务记录')
    for p in [etc / 'crontab', *(etc / 'cron.d').glob('*'), *spool.glob('*')]:
        if p.is_file():
            collect(refs, content(p.resolve(strict=True)), '定时任务')
    for folder in (etc / 'ark', etc / 'leshine'):
        for p in folder.glob('*.env'):
            collect(refs, str(p.resolve(strict=True)), '环境文件路径')
    return units


def runtime_references(refs):
    processes(refs)
    collect(refs, command('systemctl', 'show', '--all', '--property=ExecStart,ExecStartPre,ExecStartPost,'
                          'ExecStop,ExecReload,WorkingDirectory,RootDirectory,FragmentPath,'
                          'EnvironmentFiles,DropInPaths', '*.service'), '已加载服务')
    units = service_files(refs, [Path('/root'), *Path('/home').iterdir()], Path('/etc'),
                          Path('/var/spool/cron/crontabs'))
    for directory in [*units, Path('/run/systemd/system'), Path('/usr/lib/systemd/system'),
                      Path('/run/systemd/transient'), Path('/usr/lib/systemd/user')]:
        for p in directory.rglob('*'):
            if p.suffix in ('.service', '.conf', '.socket', '.timer', '.path', '.mount') and p.is_file():
                real = p.resolve(strict=True)
                if real != Path('/dev/null') and real.suffix != '.env':
                    collect(refs, content(real), '服务配置')
    collect(refs, Path('/proc/self/mountinfo').read_text(), '挂载点')


def link_reference(refs, path, target):
    literal = os.path.normpath(os.path.join(os.path.dirname(path), target))
    resolved = os.path.realpath(path)
    prefix = str(BASE) + os.sep
    # pnpm 10.33.2 registerProject hashes the absolute lockfile directory.
    if (os.path.dirname(path) == str(PNPM_PROJECTS) and literal == resolved
            and re.fullmatch(re.escape(prefix) + '[a-f0-9]{40}' + re.escape(os.sep) + 'colorwork-workbench', literal)
            and os.path.basename(path) == hashlib.sha256(os.fsencode(literal)).hexdigest()[:32]
            and os.path.islink(path)):
        return
    for dest in (literal, resolved):
        if dest.startswith(prefix):
            rev = dest[len(prefix):].split(os.sep, 1)[0]
            if SHA.fullmatch(rev) and not path.startswith(str(BASE / rev) + os.sep):
                refs[rev].add('外部软链接')


def link_pairs(stream, size=262144):
    pending = b''
    while chunk := stream.read(size):
        parts = (pending + chunk).split(b'\0')
        count = (len(parts) - 1) // 2 * 2
        pending = b'\0'.join(parts[count:])
        for i in range(0, count, 2):
            yield os.fsdecode(parts[i]), os.fsdecode(parts[i+1])
    if pending:
        raise ValueError('Truncated link inventory')


def references(refs):
    runtime_references(refs)
    args = ['timeout', '900', 'find', '/home', '/root', '/etc', '/opt', '/usr/local', '/var/www',
            '-path', BASE, '-prune', '-o', '-type', 'l', '-printf', r'%p\0%l\0']
    with subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as child:
        for path, target in link_pairs(child.stdout):
            link_reference(refs, path, target)
        if child.wait():
            raise subprocess.CalledProcessError(child.returncode, ['find'])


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
    prepared, live, completed, color = records(STATE, refs)
    head = git('rev-parse', 'HEAD').strip()
    refs[head].add('线上主目录')
    if head != live and not navigation(head, live):
        raise ValueError('Live revision mismatch')
    valid = registration(BASE, git('worktree', 'list', '--porcelain'))
    paths = sorted(BASE.iterdir())
    if not paths:
        return {}, refs
    try:
        births = command('stat', '-c', '%W', '--', *paths).splitlines()
    except subprocess.CalledProcessError:
        births = []
        for path in paths:
            try:
                births.append(command('stat', '-c', '%W', '--', path).strip())
            except subprocess.CalledProcessError:
                births.append('0')
    rows = {}
    eligible = set()
    for p, stamp in zip(paths, births, strict=True):
        rev = p.name
        reasons = refs[rev]
        try:
            info = p.lstat()
            real = stat.S_ISDIR(info.st_mode) and p.resolve(strict=True) == p
        except OSError:
            reasons.add('工作树目录消失或无法读取')
            rows[rev] = dict(identity=(None, stamp, head), created=None, reasons=reasons)
            continue
        if not SHA.fullmatch(rev) or not real:
            reasons.add('非标准目录或软链接')
        elif rev not in valid or rev not in prepared:
            reasons.add('缺少匹配的独立工作树登记或准备记录')
        else:
            try:
                if not matching_git(p):
                    reasons.add('Git 双向登记异常')
                elif rev in completed and completed[rev] >= prepared[rev] and rev not in (live, head, color):
                    eligible.add(rev)
            except (OSError, UnicodeError):
                reasons.add('无法核实 Git 登记')
        if int(stamp) > prepared.get(rev, 0):
            reasons.add('目录晚于准备记录或无记录')
        if int(stamp) <= 0 or int(stamp) >= time.time() - 7 * 86400:
            reasons.add('七天内创建或创建日期未知')
        rows[rev] = dict(identity=(info.st_ino, stamp, head), created=datetime.fromtimestamp(int(stamp), ZONE).isoformat()
                         if int(stamp) > 0 else None, reasons=reasons)
    for rev in sorted(eligible, key=lambda name: (completed[name], name), reverse=True)[:5]:
        refs[rev].add('最近五个可回退版本')
    return rows, refs


def matching_git(p):
    admin = ROOT / '.git/worktrees' / p.name
    marker = p / '.git'
    back = admin / 'gitdir'
    return (admin.resolve() == admin and stat.S_ISREG(marker.lstat().st_mode)
            and stat.S_ISREG(back.lstat().st_mode)
            and content(marker).strip() == 'gitdir: ' + admin.as_posix()
            and content(back).strip() == marker.as_posix())


def allocated(info):
    return info.st_blocks * 512


def cleanup_uid():
    import pwd
    return pwd.getpwnam('ubuntu').pw_uid


def directory_problem(info, uid):
    # Unlink requires access to the parent, even for a read-only file.
    if not stat.S_ISDIR(info.st_mode):
        raise NotADirectoryError('Directory replaced during scan')
    if info.st_uid != uid:
        return '目录不属于清理账号 ubuntu'
    if info.st_mode & stat.S_IRWXU != stat.S_IRWXU:
        return '清理账号 ubuntu 缺少目录读、写或进入权限'
    return None


def checked_directory(folder, uid, reasons, label):
    info = os.lstat(folder)
    problem = directory_problem(info, uid)
    if problem:
        reasons.add(problem + '（' + label + '）')
    return info


def check_registration(folder, uid, reasons):
    before = checked_directory(folder, uid, reasons, 'Git 登记')
    with os.scandir(folder) as entries:
        for entry in entries:
            if entry.is_dir(follow_symlinks=False):
                check_registration(entry.path, uid, reasons)
            else:
                info = os.lstat(entry.path)
                if not stat.S_ISREG(info.st_mode) or info.st_uid != uid or not info.st_mode & stat.S_IRUSR:
                    reasons.add('Git 登记文件异常、异主或不可读')
    if not os.path.samestat(before, os.lstat(folder)):
        reasons.add('Git 登记目录扫描期间被替换')


def scan_trees(rows, refs, estimate=False):
    # One pass over all worktrees. Track owners until the last link is seen.
    shared = {}
    sizes = collections.Counter()
    uid = cleanup_uid()
    registrations = ROOT / '.git/worktrees'
    for index, rev in enumerate(rows):
        root = BASE / rev
        if not SHA.fullmatch(rev):
            refs[rev].add('非标准工作树名称')
            continue
        modules = str(root / 'colorwork-workbench/node_modules') + os.sep
        bit = 1 << index

        def visit(folder):
            before = checked_directory(folder, uid, refs[rev], '工作树')
            with os.scandir(folder) as entries:
                for entry in entries:
                    if entry.is_dir(follow_symlinks=False):
                        visit(entry.path)
                    elif entry.is_symlink():
                        dest = os.readlink(entry.path)
                        link_reference(refs, entry.path, dest)
                        if entry.path == str(root / 'backend/.env'):
                            continue
                        if not (entry.path.startswith(modules) and os.path.realpath(entry.path).startswith(modules)):
                            refs[rev].add('非预期软链接')
                    else:
                        if entry.path.startswith(modules) and entry.name.lower().endswith(
                                ('.sqlite', '.sqlite3', '.db', '.sql.gz', '.log', '.env')):
                            refs[rev].add('依赖目录中有数据文件')
                        if not estimate:
                            continue
                        info = entry.stat(follow_symlinks=False)
                        if not stat.S_ISREG(info.st_mode):
                            refs[rev].add('特殊文件')
                            continue
                        owners = bit
                        if info.st_nlink > 1:
                            key = info.st_dev, info.st_ino
                            count, mask = shared.get(key, (0, 0))
                            owners |= mask
                            if count + 1 < info.st_nlink:
                                shared[key] = count + 1, owners
                                continue
                            del shared[key]
                        sizes[owners] += allocated(info)
            if not os.path.samestat(before, os.lstat(folder)):
                refs[rev].add('工作树目录扫描期间被替换')

        try:
            checked_directory(BASE, uid, refs[rev], 'checkouts')
            visit(root)
        except OSError:
            refs[rev].add('工作树扫描失败，目录或条目不可读、消失或被替换')
        try:
            checked_directory(registrations, uid, refs[rev], 'Git 登记父目录')
            check_registration(registrations / rev, uid, refs[rev])
        except OSError:
            refs[rev].add('Git 登记扫描失败，目录或条目不可读、消失或被替换')
    return sizes


def released(rows, sizes):
    mask = sum(1 << i for i, row in enumerate(rows.values()) if not row['reasons'])
    return sum(size for owners, size in sizes.items() if owners & mask == owners)


def emit(**data):
    print(json.dumps(dict(at=datetime.now(ZONE).isoformat(), **data), ensure_ascii=False), file=sys.stderr, flush=True)


def generated(root, name):
    path = root / name.rstrip('/')
    if name == 'backend/.env':
        return path.is_symlink() and path.resolve() == (ROOT / 'backend/.env').resolve()
    if path.is_symlink() or path.resolve() != path:
        return False
    if name == 'backend/uploads/':
        return all(p.is_dir() and not p.is_symlink() and p.relative_to(path).as_posix()
                   in ('design', 'insight', 'insight/intelligence_reports') for p in path.rglob('*'))
    if name.endswith('/__pycache__/'):
        return all(p.is_file() and not p.is_symlink() and p.suffix == '.pyc' for p in path.iterdir())
    if not name.startswith('colorwork-workbench/'):
        return False
    artifact = name.split('/', 1)[1]
    if artifact == '.dev.vars':
        return path.is_file() and stat.S_IMODE(path.stat().st_mode) == 0o600
    if artifact == 'next-env.d.ts':
        return path.is_file()
    if artifact == 'node_modules/':
        return path.is_dir()  # scan_trees checks links and data inside dependencies.
    allowed = {'.next/': {'types/routes.d.ts'}, '.wrangler/': {'deploy/config.json'}}
    if artifact == 'dist/':
        allowed[artifact] = set(read(STATE / 'colorwork' / ('build-' + root.name + '.json'))['files'])
    if artifact not in allowed:
        return False
    files = allowed[artifact]
    for item in path.rglob('*'):
        rel = item.relative_to(path).as_posix()
        if item.is_symlink():
            return False
        if item.is_dir():
            if not (artifact == '.wrangler/' and rel == 'tmp') and not any(f.startswith(rel + '/') for f in files):
                return False
        elif not item.is_file() or rel not in files:
            return False
    return True


def check_clean(rev):
    path = BASE / rev
    try:
        git('merge-base', '--is-ancestor', rev, 'HEAD')
    except subprocess.CalledProcessError as error:
        if error.returncode == 1:
            return '提交尚未并入线上版本'
        raise
    status = git('-C', path, 'status', '--porcelain', '--ignored=matching', '--untracked-files=normal', '-z')
    if '!! backend/.env' not in status.split('\0'):
        return '环境链接缺失'
    for item in status.split('\0'):
        if item and (not item.startswith('!! ') or not generated(path, item[3:])):
            return '本地改动或非白名单文件'
    return None


def details(error):
    result = dict(error=type(error).__name__)
    if isinstance(error, (subprocess.CalledProcessError, subprocess.TimeoutExpired)):
        args = error.cmd
        result['command'] = 'git ' + next((a for a in args if a in (
            'status', 'merge-base', 'worktree', 'diff', 'rev-parse')), '') if args[0] == 'runuser' else args[0]
        result['returncode'] = getattr(error, 'returncode', 'timeout')
    return result


class DeploymentBusy(BlockingIOError):
    pass


@contextmanager
def deployment_lock():
    import fcntl
    with regular(STATE / 'backend.lock') as stream:
        try:
            fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as error:
            raise DeploymentBusy() from error
        yield


def receipt(rev, action, **data):
    record = dict(revision=rev, action=action, at=datetime.now(ZONE).isoformat(),
                  invocation=os.environ.get('INVOCATION_ID'), **data)
    temporary = AUDIT / uuid.uuid4().hex
    with temporary.open('x', encoding='utf8') as stream:
        json.dump(record, stream)
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, AUDIT / (rev + '.json'))
    if os.name != 'nt':
        fd = os.open(AUDIT, os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def audit_ready():
    info = AUDIT.lstat()
    if (not stat.S_ISDIR(info.st_mode) or AUDIT.resolve() != AUDIT
            or (os.name != 'nt' and (info.st_uid or info.st_mode & 0o022))):
        raise ValueError('Unsafe audit directory')
    for path in AUDIT.glob('*.json'):
        if read(path)['action'] != 'removed':
            raise RuntimeError('Unresolved removal receipt')


def batch_snapshot():
    with deployment_lock():
        audit_ready()
        rows, refs = inventory()
    # Only slow, cross-directory references are reused across removals.
    references(refs)
    scan_trees(rows, refs)
    return rows


def remove_one(rev, snapshot):
    if not SHA.fullmatch(rev):
        raise ValueError('Invalid target')
    with deployment_lock():
        audit_ready()
        rows, refs = inventory()
        if (snapshot[rev]['reasons'] or refs[rev]
                or rows[rev]['identity'] != snapshot[rev]['identity']):
            raise RuntimeError('Protected or changed since scan')
        scan_trees({rev: rows[rev]}, refs)
        if refs[rev]:
            raise RuntimeError('Protected during directory scan: ' + '、'.join(sorted(refs[rev])))
        if check_clean(rev):
            raise RuntimeError('Protected or dirty')
        runtime_references(refs)
        path = BASE / rev
        if refs[rev] or path.resolve(strict=True) != path or not matching_git(path):
            raise RuntimeError('In use or changed')
        receipt(rev, 'removing')
        try:
            emit(action='removing', revision=rev)
            git('worktree', 'remove', path)
            if (os.path.lexists(path) or os.path.lexists(ROOT / '.git/worktrees' / rev)
                    or f'worktree {path}\n' in git('worktree', 'list', '--porcelain')):
                raise RuntimeError('Removal incomplete')
        except Exception as error:
            receipt(rev, 'failed', **details(error))
            raise
        receipt(rev, 'removed')


def apply(revisions):
    deadline = time.monotonic() + BATCH_SECONDS
    snapshot = batch_snapshot()
    failed = []
    for index, rev in enumerate(revisions):
        if index:
            time.sleep(2)  # Give a waiting publisher an unlocked interval.
        if time.monotonic() >= deadline:
            emit(action='paused', reason='time-limit', pending=revisions[index:])
            return failed, revisions[index:]
        try:
            remove_one(rev, snapshot)
        except DeploymentBusy:
            emit(action='paused', reason='deployment-in-progress', pending=revisions[index:])
            return failed, revisions[index:]
        except Exception as error:
            failed.append(rev)
            emit(action='failed', revision=rev, **details(error))
        else:
            emit(action='removed', revision=rev)
    return failed, []


def validate_snapshot(rows):
    with deployment_lock():
        latest, _ = inventory()
        if latest.keys() - rows.keys():
            raise RuntimeError('Checkout inventory changed')
        for name, row in rows.items():
            if name not in latest:
                row['reasons'].add('工作树在扫描期间消失')
                continue
            if latest[name]['identity'] != row['identity']:
                if latest[name]['identity'][2] != row['identity'][2]:
                    raise RuntimeError('Live revision changed')
                row['reasons'].add('工作树在扫描期间被替换或无法核实')
            row['reasons'].update(latest[name]['reasons'])


def approval(path):
    with regular(path, trusted=True) as stream:
        revisions = stream.read().decode('utf-8-sig').splitlines()
    if not revisions or len(set(revisions)) != len(revisions) or not all(map(SHA.fullmatch, revisions)):
        raise ValueError('Invalid approval list')
    return revisions


def preview(estimate):
    start = time.monotonic()
    with deployment_lock():
        rows, refs = inventory()
    inventory_done = time.monotonic()
    references(refs)
    links_done = time.monotonic()
    # Detect inaccessible directories before git status runs as ubuntu.
    sizes = scan_trees(rows, refs, estimate)
    trees_done = time.monotonic()
    errors = 0
    for rev, row in rows.items():
        if not row['reasons']:
            try:
                reason = check_clean(rev)
                if reason:
                    row['reasons'].add(reason)
            except Exception as error:
                row['reasons'].add('无法核实本地改动')
                emit(action='check_failed', revision=rev, **details(error))
                errors += 1
    checks_done = time.monotonic()
    validate_snapshot(rows)
    runtime_references(refs)
    if estimate:
        writer = csv.writer(sys.stdout, lineterminator='\n')
        writer.writerow(['审批建议', '创建时间（北京时间）', '完整提交号', '依据'])
    for rev, row in sorted(rows.items(), key=lambda item: item[1]['created'] or ''):
        reasons = sorted(row['reasons'])
        if estimate:
            writer.writerow(['保留' if reasons else '拟删除', row['created'], rev, '、'.join(reasons)
                             or '超过七天，已启用并合入线上，登记正常，未发现使用或回退引用'])
        else:
            emit(action='keep' if reasons else 'candidate', revision=rev, created=row['created'], reasons=reasons)
    emit(action='timing', inventory=inventory_done - start, references=links_done - inventory_done,
         checks=checks_done - trees_done, trees=trees_done - links_done, final=time.monotonic() - checks_done)
    emit(action='finished', candidates=sum(not r['reasons'] for r in rows.values()), errors=errors,
         estimated_bytes=released(rows, sizes) if estimate else None)
    return int(bool(errors))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--apply', type=Path, metavar='APPROVED_FILE')
    mode.add_argument('--estimate', action='store_true')
    args = parser.parse_args()
    emit(action='start', mode='apply' if args.apply else 'preview')
    if content(Path('/etc/machine-id')).strip() != 'fd410411419d40079742fdbc36dec028':
        raise RuntimeError('Unexpected host')
    if args.apply:
        failed, pending = apply(approval(args.apply))
        emit(action='finished', failed=failed, pending=pending)
        return int(bool(failed or pending))
    try:
        return preview(args.estimate)
    except DeploymentBusy:
        emit(action='skipped', reason='deployment-in-progress')
        return 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except Exception as error:
        emit(action='aborted', **details(error))
        raise SystemExit(1)
