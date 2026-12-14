"""Run as ubuntu on the registered Beijing server. No secrets in responses."""

import hashlib
from contextlib import contextmanager
import json
from datetime import datetime, timedelta, timezone
import os
from pathlib import Path
import re
import queue
import threading
import shutil
import subprocess
import sys
import time
import urllib.request

ROOT = Path("/home/ubuntu/commission-system")
STATE = ROOT / ".deploy_state"
SERVICE = "ark-backend"
NAVIGATION_STATIC = Path('/var/www/.ark-dist-releases')


def run(args, cwd=ROOT, capture=False, timeout=900):
    result = subprocess.run(args, cwd=cwd, check=True, text=True,
                            stdout=subprocess.PIPE if capture else sys.stderr,
                            stderr=sys.stderr, timeout=timeout)
    return result.stdout.strip() if capture else ""


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def service_event(state, component, revision, previous, phase):
    """Availability timestamps are evidence, never a replacement for health checks."""
    try:
        path = Path(state) / (component + '-service-events-' + revision + '.json')
        path.parent.mkdir(parents=True, exist_ok=True)
        rows = json.loads(path.read_text(encoding='utf-8')) if path.exists() else []
        if not isinstance(rows, list):
            raise ValueError('Invalid availability timestamps')
        rows.append(dict(phase=phase, at=datetime.now(timezone(timedelta(hours=8))).isoformat(),
                         revision=revision, previous=previous))
        temporary = path.with_suffix('.next')
        temporary.write_text(json.dumps(rows[-100:]), encoding='utf-8')
        os.replace(temporary, path)
    except (OSError, ValueError, TypeError):
        print('WARNING: service availability timestamp unavailable', file=sys.stderr, flush=True)


@contextmanager
def database_lock(source, python):
    process = subprocess.Popen([str(python), "-u", str(source / "deploy/database_lock.py")],
        cwd=source / "backend", stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        if process.stdout.readline().strip() != "READY":
            raise RuntimeError("Shared database release lock unavailable; no service activation attempted")
        yield
    finally:
        try:
            process.communicate(input="release\n", timeout=20)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()


def protocol_command(source, python, operation):
    return [str(python), '-u', str(source / 'deploy/rollback_protocol.py'), operation]


def parse_protocol(line, phase):
    try:
        value=json.loads(line)
        if (not isinstance(value,dict) or value.pop('phase',None)!=phase
                or set(value)!={'mode','database_fingerprint'} or value.get('mode') not in {'legacy','outbound-worker-v1'}
                or not isinstance(value.get('database_fingerprint'),str)
                or not re.fullmatch(r'[0-9a-f]{64}',value['database_fingerprint'])):
            raise ValueError('Invalid rollback observation')
        return value
    except (ValueError,TypeError):
        raise RuntimeError('Rollback protocol cannot be confirmed; writers held stopped') from None


def protocol_observation(source, python):
    try:return parse_protocol(run(protocol_command(source,python,'observe'),cwd=source/'backend',capture=True),'observed')
    except Exception:
        raise RuntimeError('Rollback protocol cannot be confirmed; no activation attempted') from None


class rollback_guard:
    """Dedicated connection holds the legacy executor fence across code/env restore and readiness."""
    def __init__(self,source,python,expected):
        self.source,self.python,self.expected=source,python,expected
        self.child=None
    def _read(self,phase):
        result=queue.Queue(maxsize=1)
        def read():
            try:result.put(self.child.stdout.readline(8193))
            except Exception:result.put(None)
        threading.Thread(target=read,daemon=True).start()
        try:
            line=result.get(timeout=30)
            if not line or len(line)>8192 or not line.endswith('\n'):raise ValueError('Incomplete control')
            value=parse_protocol(line,phase)
            if value!=self.expected:raise ValueError('Rollback target changed')
            return value
        except (queue.Empty,ValueError):
            raise RuntimeError('Rollback control cannot be confirmed; writers held stopped') from None
    def _abort(self):
        if self.child is None:return
        if self.child.poll() is None:self.child.kill();self.child.wait(timeout=10)
        for stream in (self.child.stdin,self.child.stdout,self.child.stderr):
            if stream and not stream.closed:
                try:stream.close()
                except OSError:pass  # Child is already terminated; dead pipe is not release evidence.
    def _command(self,command,phase):
        try:
            self.child.stdin.write(command+'\n');self.child.stdin.flush()
            return self._read(phase)
        except Exception:
            raise RuntimeError('Rollback control cannot be confirmed; writers held stopped') from None
    def __enter__(self):
        if (not isinstance(self.expected,dict) or self.expected.get('mode')!='legacy'
                or not isinstance(self.expected.get('database_fingerprint'),str)
                or not re.fullmatch(r'[0-9a-f]{64}',self.expected['database_fingerprint'])):
            raise RuntimeError('Rollback requires verified protocol compatibility; writers held stopped')
        try:
            self.child=subprocess.Popen(protocol_command(self.source,self.python,'hold'),cwd=self.source/'backend',
                stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding='utf-8')
            self.child.stdin.write(json.dumps(self.expected)+'\n');self.child.stdin.flush()
            self._read('ready');return self
        except BaseException:
            self._abort();raise
    def check(self):return self._command('check','checked')
    def __exit__(self,kind,*_):
        try:
            if kind is None:
                self._command('release','released');self.child.stdin.close()
                if self.child.wait(timeout=30)!=0:raise RuntimeError('Rollback release cannot be confirmed')
        finally:self._abort()


def schema_check(source, python, allow_pending=False):
    code = '''
import json
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, text
from app.core.config import get_settings
script=ScriptDirectory('alembic')
heads=script.get_heads()
engine=create_engine(get_settings().commission_db_url)
with engine.connect() as c:
    current=list(c.execute(text('SELECT version_num FROM alembic_version')).scalars())
engine.dispose()
if len(heads)!=1 or len(current)!=1:
    raise RuntimeError('Expected one database revision and one code head')
script.get_revision(current[0])
pending=[r.revision for r in script.iterate_revisions(heads[0],current[0],implicit_base=True)]
print(json.dumps({'schema':heads[0], 'database':current[0], 'pending':list(reversed(pending))}))
'''
    result = json.loads(run([str(python), "-c", code], cwd=source / "backend", capture=True))
    if result["pending"] and not allow_pending:
        raise RuntimeError("Pending shared database migration; run verified full office release: " + json.dumps(result))
    return result


def prepare(revision, allow_pending=False, recover_149=False, recover_151=False, recover_168=False, *, resume_previous=None):
    if run(["git", "status", "--porcelain", "--untracked-files=no"], capture=True):
        raise RuntimeError("Beijing checkout has tracked changes; refusing to overwrite")
    run(["git", "fetch", "/home/ubuntu/repo.git", revision])
    source = STATE / "checkouts" / revision
    if not source.exists():
        source.parent.mkdir(parents=True, exist_ok=True)
        run(["git", "worktree", "add", "--detach", str(source), revision])
    env_file = source / "backend/.env"
    if not env_file.exists():
        env_file.symlink_to(ROOT / "backend/.env")
    requirements = source / "backend/requirements.txt"
    current_requirements = ROOT / "backend/requirements.txt"
    requirements_changed = digest(requirements) != digest(current_requirements)
    if resume_previous and run(['git', 'diff', '--name-only', resume_previous, revision, '--', 'backend/requirements.txt'], capture=True):
        raise RuntimeError('Interrupted Beijing dependency switch needs environment reconciliation before retry')
    python = ROOT / "backend/.venv/bin/python"
    candidate_env = STATE / "python-envs" / digest(requirements)
    if requirements_changed:
        marker = candidate_env / ".ark-ready"
        if not marker.exists():
            if not candidate_env.exists():
                candidate_env.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(ROOT / "backend/.venv", candidate_env, symlinks=True)
            python = candidate_env / "bin/python"
            prefix = run([str(python), "-c", "import sys;print(sys.prefix)"], capture=True)
            if Path(prefix).resolve() != candidate_env.resolve():
                raise RuntimeError("Candidate environment is not isolated")
            run([str(python), "-m", "pip", "install", "-r", str(requirements)])
            run([str(python), "-m", "pip", "check"])
            marker.write_text(digest(requirements))
        python = candidate_env / "bin/python"
    checked = schema_check(source, python, allow_pending=allow_pending)
    run([str(python), "-m", "app.invoice.pdf_font"], cwd=source / "backend")
    if recover_168 and checked["schema"] != "168_customer_media_customer_tags":
        raise RuntimeError("Recovery 168 requires code head 168")
    if recover_151 and checked["schema"] != "154_okki_outbound_tasks":
        raise RuntimeError("Recovery 151 requires the reviewed 154 code head")
    if recover_149 and checked["schema"] != "149_dom_order_review_columns":
        raise RuntimeError("Recovery 149 requires the corrected code head")
    run([str(python), "-m", "compileall", "-q", str(source / "backend/app")])
    # Import the new route graph without starting the application lifespan/seeds/jobs.
    run([str(python), "-c", "import app.routers"], cwd=source / "backend")
    colorwork = json.loads(run([
        str(python), str(source / "deploy/colorwork_release.py"), "prepare",
        "--root", str(ROOT), "--source", str(source), "--python", str(python),
    ], capture=True).splitlines()[-1])
    previous = resume_previous or run(["git", "rev-parse", "HEAD"], capture=True)
    changes = run(["git", "diff", "--name-only", previous, revision, "--", "backend", "config"], capture=True)
    info = {"revision": revision, "previous": previous, "schema": checked["schema"],
            "schema_changed": bool(checked["pending"]) or recover_149 or recover_151 or recover_168,
            "changed": bool(changes) or bool(resume_previous), "environment": str(candidate_env) if requirements_changed else None,
            "colorwork": colorwork}
    STATE.mkdir(exist_ok=True)
    (STATE / ("backend-prepared-" + revision + ".json")).write_text(json.dumps(info))
    return info


def healthy():
    with urllib.request.urlopen("http://127.0.0.1:8001/health", timeout=8) as response:
        result = json.load(response)
        if response.status != 200 or result.get("status") != "ok" or result.get("database") != "connected":
            raise RuntimeError("Beijing health check failed")
    if run(['sudo', '-n', 'systemctl', 'is-active', SERVICE], capture=True, timeout=5) != 'active':
        raise RuntimeError('Beijing service is not active')


def wait_ready(timeout=300):
    """The same cold-start budget applies to forward, unchanged and rollback."""
    deadline = time.monotonic() + timeout
    # The attempt cap also bounds a broken clock/sleep implementation.
    for attempt in range(int(timeout / 2) + 1):
        try:
            healthy()
            return
        except Exception as error:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or attempt == int(timeout / 2):
                raise RuntimeError('Beijing readiness deadline exceeded') from error
            print('Beijing readiness retry: ' + type(error).__name__, file=sys.stderr, flush=True)
            time.sleep(min(2, remaining))


def activate(revision, *, post_ddl=False):
    info = json.loads((STATE / ("backend-prepared-" + revision + ".json")).read_text())
    source = STATE / "checkouts" / revision
    python = Path(info["environment"]) / "bin/python" if info["environment"] else ROOT / "backend/.venv/bin/python"
    with database_lock(source, python):
        if post_ddl:
            return activate_locked(revision, post_ddl=True)
        return activate_locked(revision)


def activate_locked(revision, *, post_ddl=False):
    record = STATE / ("backend-prepared-" + revision + ".json")
    info = json.loads(record.read_text())
    if post_ddl:
        if (info['revision'] != revision or info['schema'] != '302_invoice_shipping'
                or info['previous'] != 'cd95eaaa56482e3f170f31daa0fdcb8fc69e3505'):
            raise RuntimeError('Unexpected post-DDL application checkpoint')
        info['schema_changed'] = True
    if run(["git", "rev-parse", "HEAD"], capture=True) not in {info["previous"], revision}:
        raise RuntimeError("Beijing code changed after preparation")
    source = STATE / "checkouts" / revision
    python = Path(info["environment"]) / "bin/python" if info["environment"] else ROOT / "backend/.venv/bin/python"
    schema_check(source, python)
    if not info["changed"] and not info.get("schema_changed"):
        wait_ready()
        activate_colorwork(info, source, python)
        run(['git', 'checkout', '--detach', revision])
        info['status'] = 'unchanged'
        (STATE / 'backend-success.json').write_text(json.dumps(info))
        return {"status": "unchanged", "revision": revision, "schema": info["schema"]}
    protocol_before=protocol_observation(source,python)
    venv = ROOT / "backend/.venv"
    backup_env = STATE / ("previous-venv-" + info["previous"])
    switched_env = False
    try:
        service_event(STATE, 'beijing', revision, info['previous'], 'stop-requested')
        run(["sudo", "-n", "systemctl", "stop", SERVICE])
        if info["environment"]:
            if venv.is_symlink():
                previous_env = str(venv.resolve())
                venv.unlink()
            else:
                if backup_env.exists():
                    raise RuntimeError("Previous environment backup already exists")
                venv.rename(backup_env)
                previous_env = str(backup_env)
            switched_env = True
            info["previous_environment"] = previous_env
            venv.symlink_to(info["environment"], target_is_directory=True)
        run(["git", "checkout", "--detach", revision])
        service_event(STATE, 'beijing', revision, info['previous'], 'start-requested')
        run(["sudo", "-n", "systemctl", "start", SERVICE])
        wait_ready()
        service_event(STATE, 'beijing', revision, info['previous'], 'http-ready')
        info["status"] = "updated"
        (STATE / "backend-success.json").write_text(json.dumps(info))
    except Exception:
        run(["sudo", "-n", "systemctl", "stop", SERVICE])
        if info.get("schema_changed"):
            raise RuntimeError("Beijing activation failed after schema change; service held stopped, no code downgrade") from None
        try:
            with rollback_guard(source,python,protocol_before) as guard:
                run(["git", "checkout", "--detach", info["previous"]])
                if switched_env:
                    venv.unlink(missing_ok=True)
                    venv.symlink_to(info["previous_environment"], target_is_directory=True)
                service_event(STATE, 'beijing', revision, info['previous'], 'rollback-start-requested')
                run(["sudo", "-n", "systemctl", "start", SERVICE])
                wait_ready();guard.check()
                service_event(STATE, 'beijing', revision, info['previous'], 'rollback-http-ready')
        except Exception:
            run(["sudo", "-n", "systemctl", "stop", SERVICE])
            raise RuntimeError('Beijing rollback unverified; service held stopped, inspect protocol compatibility') from None
        raise
    # COS readiness calls the backend storage bridge. Only activate this dependent
    # service once the target backend is healthy; a colorwork failure must not
    # roll back or stop the successfully activated backend.
    activate_colorwork(info, source, python)
    return {"status": "updated", "revision": revision, "schema": info["schema"]}


def activate_colorwork(info, source, python):
    if info.get("colorwork"):
        run([str(python), str(source / "deploy/colorwork_release.py"), "activate",
             "--root", str(ROOT), "--source", str(source)])


def verified_navigation_source(head, baseline):
    directory = STATE / 'color-guide-navigation'
    try:
        raw = subprocess.check_output(['sudo', '-n', 'cat', str(directory / 'success.json')],
                                      cwd=ROOT, encoding='utf-8', stderr=subprocess.DEVNULL, timeout=5)
        record = json.loads(raw)
        artifact = record.get('artifact')
        if (record.get('status') != 'succeeded' or record.get('checkout_clean') is not True
                or record.get('candidate') != head or not isinstance(artifact, str) or not re.fullmatch(r'[0-9a-f]{64}', artifact)):
            return False
        # This standalone release does not restart the backend. Its recorded
        # checkout may contain only the approved navigation change in backend/.
        navigation = 'backend/app/system/navigation_access_manifest.json'
        changes = run(['git', 'diff', '--name-only', baseline, head, '--', 'backend', 'config'], capture=True)
        current = NAVIGATION_STATIC / 'current'
        return (set(changes.splitlines()) <= {navigation}
                and os.readlink(current.parent.parent / 'ark-dist') == str(current.parent / 'current')
                and current.is_symlink() and current.resolve(strict=True) == current.parent / 'versions' / artifact)
    except (OSError, ValueError, AttributeError, subprocess.SubprocessError):
        return False


def active_source(resume_revision=None):
    record = json.loads((STATE / 'backend-success.json').read_text(encoding='utf-8'))
    head = run(['git', 'rev-parse', 'HEAD'], capture=True)
    if (not isinstance(record, dict) or record.get('status') not in {'updated', 'unchanged'}
            or not isinstance(record.get('revision'), str) or not re.fullmatch(r'[0-9a-f]{40}', record['revision'])
            or run(['git', '--no-optional-locks', 'status', '--porcelain', '--untracked-files=no'], capture=True)
            or run(['git', 'rev-parse', 'HEAD'], capture=True) != head):
        raise RuntimeError('Beijing checkout does not match its successful backend receipt')
    if record['revision'] != head:
        if not re.fullmatch(r'[0-9a-f]{40}', head):
            raise RuntimeError('Beijing checkout does not match its successful backend receipt')
        if verified_navigation_source(head, record['revision']):
            return {'status': 'verified', 'revision': head}
        if head != resume_revision:
            raise RuntimeError('Beijing checkout does not match its successful backend receipt')
        prepared = json.loads((STATE / ('backend-prepared-' + head + '.json')).read_text(encoding='utf-8'))
        if prepared.get('revision') != head or prepared.get('previous') != record['revision']:
            raise RuntimeError('Beijing checkout does not match its interrupted preparation receipt')
        return {'status': 'verified', 'revision': head, 'resume_previous': record['revision']}
    return {'status': 'verified', 'revision': head}


def main():
    request = json.load(sys.stdin)
    if request.get('action') == 'active-source':
        print(json.dumps(active_source(request.get('resume_revision'))))
        return

    import fcntl
    STATE.mkdir(exist_ok=True)
    lock = (STATE / "backend.lock").open("a")
    fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    revision = request["revision"]
    if not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("Expected a complete commit SHA")
    if request["action"] == "prepare":
        expected_previous = request.get('expected_previous')
        options = {}
        if expected_previous is not None:
            observed = active_source(revision if request.get('resume') is True else None)
            if observed['revision'] != expected_previous:
                raise RuntimeError('Beijing source evidence changed after the production hotfix check')
            if observed.get('resume_previous'):
                options['resume_previous'] = observed['resume_previous']
        result = prepare(revision, request.get("allow_pending", False), request.get("recover_149", False), request.get("recover_151", False), request.get("recover_168", False), **options)
    elif request["action"] == "activate":
        result = activate(revision)
    elif request["action"] == "activate-after-302":
        result = activate(revision, post_ddl=True)
    else:
        raise ValueError("Unknown backend action")
    print(json.dumps(result))


if __name__ == "__main__":
    main()
