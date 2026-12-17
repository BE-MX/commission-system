"""One release entry for office and cloud; explicit partial scope for cloud-only."""

import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import uuid

import cloud_backend
import static_sync
from desktop_events import emit, step, timing_session, enabled as desktop_enabled
from runtime_root import resolve_live_root
from release_scope import INCLUDE_SINGAPORE, ScopeSelectionError, require_singapore, targets_for_scope

ROOT = resolve_live_root(sys.argv[1:], __file__)
STATE = ROOT / ".deploy_state"
SG = "root@119.28.107.92"
BJ = "ubuntu@154.8.205.162"


def run(args, cwd=ROOT, capture=False):
    print("  " + " ".join(str(a) for a in args[:4]), flush=True)
    result = subprocess.run([str(a) for a in args], cwd=cwd, check=True, text=True,
                            stdout=subprocess.PIPE if capture else None, timeout=1200)
    return result.stdout.strip() if capture else ""


def atomic_json(path, data):
    temporary = path.with_suffix(".next")
    temporary.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True), encoding="utf-8")
    for attempt in range(10):
        try:
            os.replace(temporary, path)
            return
        except PermissionError as error:
            # Windows readers/AV may briefly deny delete-sharing on the journal.
            # Retry only the same atomic rename, never the release operation.
            if getattr(error, 'winerror', None) not in {5, 32, 33} or attempt == 9:
                raise
            time.sleep(0.05 * (attempt + 1))


@contextmanager
def deployment_lock():
    STATE.mkdir(exist_ok=True)
    lock = STATE / "publish.lock"
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as exc:
        raise RuntimeError("Deployment locked; inspect the running/previous process before retrying") from exc
    try:
        os.write(fd, str(os.getpid()).encode())
        os.close(fd)
        yield
    finally:
        lock.unlink()


def input_digest(paths, extra=""):
    digest = hashlib.sha256(extra.encode())
    ignored = {"node_modules", "dist", "dist-lan", ".venv", "__pycache__", ".pytest_cache", ".git", ".deploy_state", "release"}
    for path in paths:
        files = []
        if path.is_dir():
            for directory, folders, names in os.walk(path):
                folders[:] = sorted(n for n in folders if n not in ignored)
                files.extend(Path(directory) / n for n in sorted(names))
        else:
            files = [path]
        for file in files:
            if not file.is_file() or any(part in ignored for part in file.relative_to(ROOT).parts):
                continue
            digest.update(file.relative_to(ROOT).as_posix().encode())
            digest.update(file.read_bytes())
    return digest.hexdigest()


def marker(name):
    path = STATE / (name + ".json")
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def npm_command():
    executable = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not executable:
        raise RuntimeError("Node.js/npm is required on the publishing machine")
    return executable


def npm_install(folder):
    import npm_cache
    npm = npm_command()
    key = npm_cache.fingerprint(folder, npm, run)
    stamp = input_digest([folder / "package.json", folder / "package-lock.json"],
                         run(["node", "--version"], capture=True))
    if key:
        stamp = key
    name = "deps-" + folder.name
    if marker(name).get("digest") != stamp or not (folder / "node_modules").exists():
        restored = key and step('dependency-cache-restore:' + folder.name, '恢复独立依赖副本 ' + folder.name,
                                npm_cache.restore, folder, STATE, key)
        if not restored:
            step('dependencies:' + folder.name, '安装依赖 ' + folder.name,
                 run, [npm, "ci", "--prefer-offline", "--no-audit", "--no-fund"], cwd=folder)
            if key:
                try:
                    step('dependency-cache-store:' + folder.name, '保存依赖缓存 ' + folder.name,
                         npm_cache.store, folder, STATE, key)
                except (OSError, ValueError):
                    # A cache write is optional; npm ci already succeeded. Never
                    # hide install failures or record unvalidated restored data.
                    print('WARNING: dependency cache not saved; isolated installation retained', flush=True)
        atomic_json(STATE / (name + ".json"), {"digest": stamp})


def pnpm_command():
    executable = shutil.which("pnpm.cmd" if os.name == "nt" else "pnpm")
    if not executable:
        raise RuntimeError("Registered customer portal requires pnpm on the publishing machine")
    return executable


def portal_install(folder):
    if not (folder / "pnpm-lock.yaml").is_file():
        raise RuntimeError("Customer portal requires its committed pnpm lockfile")
    executable = pnpm_command()
    stamp = input_digest([folder / "package.json", folder / "pnpm-lock.yaml"],
                         run(["node", "--version"], capture=True) + run([executable, "--version"], capture=True))
    name = "deps-" + folder.name
    if marker(name).get("digest") != stamp or not (folder / "node_modules").exists():
        step('dependencies:' + folder.name, '安装依赖 ' + folder.name,
             run, [executable, "install", "--frozen-lockfile", "--ignore-scripts"], cwd=folder)
        atomic_json(STATE / (name + ".json"), {"digest": stamp})


def build_frontends(include_portal=False):
    extension = ROOT / "extensions/whatsapp-translation"
    downloads = ROOT / "frontend/public/downloads/whatsapp-translation"
    stamp = input_digest([extension])
    packaged = STATE / "builds" / ("extension-" + stamp)
    if marker("extension").get("digest") != stamp or not (packaged / "latest.json").exists():
        npm_install(extension)
        run([npm_command(), "run", "package", "--", "--output", downloads], cwd=extension)
        shutil.copytree(downloads, packaged, dirs_exist_ok=True)
        atomic_json(STATE / "extension.json", {"digest": stamp, "files": static_sync.manifest(packaged, False)})
    elif static_sync.manifest(packaged, False) != marker("extension")["files"]:
        raise RuntimeError("Cached extension package is corrupt")
    shutil.copytree(packaged, downloads, dirs_exist_ok=True)
    outputs = {}
    node = run(["node", "--version"], capture=True)
    for name in ["frontend", "frontend-pm"] + (["frontend-portal"] if include_portal else []):
        folder = ROOT / name
        stamp = input_digest([folder], node)
        dist = STATE / "builds" / (name + "-" + stamp)
        if not (dist / "index.html").exists() or marker("build-" + name).get("digest") != stamp:
            if name == "frontend-portal":
                portal_install(folder)
                step('compile:' + name, '编译 ' + name, run,
                     [pnpm_command(), "exec", "vite", "build", "--outDir", dist], cwd=folder)
            else:
                npm_install(folder)
                step('compile:' + name, '编译 ' + name, run,
                     [npm_command(), "run", "build", "--", "--outDir", dist], cwd=folder)
            atomic_json(STATE / ("build-" + name + ".json"), {"digest": stamp, "files": static_sync.manifest(dist)})
        elif static_sync.manifest(dist) != marker("build-" + name)["files"]:
            raise RuntimeError("Cached build is corrupt: " + name)
        else:
            print(f"  {name}: unchanged, build skipped", flush=True)
        outputs[name] = dist
    return outputs


def build_lan():
    folder = ROOT / "frontend-pm"
    stamp = input_digest([folder], run(["node", "--version"], capture=True) + ":base=/pm/")
    dist = STATE / "builds" / ("pm-lan-" + stamp)
    if not (dist / "index.html").exists() or marker("build-pm-lan").get("digest") != stamp:
        npm_install(folder)
        run([npm_command(), "run", "build", "--", "--base=/pm/", "--outDir", dist], cwd=folder)
        atomic_json(STATE / "build-pm-lan.json", {"digest": stamp, "files": static_sync.manifest(dist)})
    elif static_sync.manifest(dist) != marker("build-pm-lan")["files"]:
        raise RuntimeError("Cached LAN build is corrupt")
    return dist


def publish(args):
    global ROOT
    include_singapore = getattr(args, 'include_singapore', False)
    recover_168 = getattr(args, "recover_migration_168", False)
    if recover_168 and (args.cloud_only or not args.revision or args.recover_migration_149 or args.recover_migration_151):
        raise RuntimeError("Recovery 168 requires a pinned full release")
    recover_149 = getattr(args, "recover_migration_149", False)
    recover_151 = getattr(args, "recover_migration_151", False)
    if recover_151 and (recover_149 or args.cloud_only or not args.revision):
        raise RuntimeError("Recovery 151 requires a pinned full office/cloud release")
    if recover_149 and (args.cloud_only or not args.revision):
        raise RuntimeError("Recovery 149 requires a pinned --revision and a full office/cloud release")
    import source_release
    live = ROOT
    scope = 'cloud-only' if args.cloud_only else 'office-and-cloud'
    emit("begin", prepare_only=args.prepare_only)
    with deployment_lock(), timing_session(STATE, prepare_only=args.prepare_only, revision=args.revision) as timings:
        checkpoint = getattr(args, '_readiness_checkpoint', None)
        if checkpoint:
            if (hashlib.sha256((STATE / 'publish-current.json').read_bytes()).hexdigest() != checkpoint['journal_sha256']
                    or run(['git', 'rev-parse', 'HEAD'], cwd=live, capture=True) != checkpoint['previous']):
                raise RuntimeError('Readiness recovery binding changed before resumed publication')
        ROOT, revision, previous, source_revisions, source_confirmations = step(
            "source", "核对生产热修并校验候选源码", source_release.prepare, live, STATE, not args.no_pull,
            pinned_revision=args.revision, scope=scope, include_singapore=include_singapore)
        timings.update(revision=revision, previous=previous)
        if desktop_enabled():
            emit("plan", revision=revision, previous=previous,
                 files=run(["git", "diff", "--name-status", previous, revision], cwd=live, capture=True).splitlines())
        import schema_release
        schema_release.check_recovery(recover_149=recover_149, recover_151=recover_151, recover_168=recover_168)
        from office_release import prepare as office_prepare, activate as office_activate, stage_static
        office_options = {"recover_168": True} if recover_168 else {"recover_149": True} if recover_149 else {"recover_151": True} if recover_151 else {}
        office = None if args.cloud_only else step("office-prepare", "办公室服务、依赖与迁移链预检", office_prepare, live, previous, revision, **office_options)
        if recover_149:
            office["recover_149"] = True
        if recover_151:
            office["recover_151"] = True
        if recover_168:
            office["recover_168"] = True
        inventory = json.loads((ROOT / "deploy/platforms.json").read_text(encoding="utf-8-sig"))
        static_targets = targets_for_scope(inventory['static_targets'], include_singapore,
                                          '静态站', config=inventory)
        import okki_outbound_release as outbound_release
        outbound_targets = [item for item in inventory.get('external_services', [])
                            if item.get('name') == 'ark-okki-outbound-poller']
        if len(outbound_targets) != 1 or outbound_targets[0].get('source') != 'deploy/okki_outbound_poller.js':
            raise RuntimeError('Required managed outbound service missing from release inventory')
        if office:
            step("schema-preflight", "共享数据库与全部写入实例预检", schema_release.preflight, office, inventory, args.migration_credentials)
            emit("schema", target=office.get("schema"), pending=office.get("pending", []))
        previous_release = marker('publish-current')
        recovery_original = None
        if recover_168:
            from migration_recovery168 import prepare_release
            recovery_original = prepare_release(STATE, ROOT, revision, previous_release)
        release_id = (previous_release.get('release_id') if previous_release.get('revision') == revision
                      and previous_release.get('scope') == scope
                      and previous_release.get('include_singapore', True) == include_singapore
                      and previous_release.get('status') != 'succeeded' else None) or uuid.uuid4().hex
        if recovery_original:
            release_id = recovery_original["release_id"]
        timings['release_id'] = release_id
        journal = {"revision": revision, "release_id": release_id,
                   "scope": scope, "include_singapore": include_singapore,
                   "status": "preparing", "completed": [], "deferred": [], 'pending_sources': [],
                   'source_revisions': source_revisions.copy(), 'source_confirmations': source_confirmations}
        resuming = (release_id == previous_release.get('release_id')
                    and source_release.activation_in_progress(previous_release))
        if resuming:
            journal['activation_started'] = True
            if previous_release.get('legacy_sources_unresolved') or 'pending_sources' not in previous_release:
                journal['legacy_sources_unresolved'] = True
            journal['pending_sources'] = previous_release.get('pending_sources', []).copy()
            journal['completed'] = previous_release.get('completed', []).copy()
        if source_confirmations:
            confirmation_history = STATE / 'source-confirmation-history'
            confirmation_history.mkdir(exist_ok=True)
            atomic_json(confirmation_history / (release_id + '.json'), {
                'revision': revision, 'scope': scope, 'include_singapore': include_singapore,
                'targets': source_confirmations,
            })

        def pending(target):
            if target not in journal['pending_sources']:
                journal['pending_sources'].append(target)
            if target in journal['completed']:
                journal['completed'].remove(target)
            atomic_json(STATE / 'publish-current.json', journal)
            source_release.record_target(STATE, target, None)

        def verified(target, source_revision=revision):
            source_release.record_target(STATE, target, source_revision)
            source_revisions[target] = source_revision
            journal['source_revisions'][target] = source_revision
            journal['pending_sources'].remove(target)
            journal['completed'].append(target)
            atomic_json(STATE / 'publish-current.json', journal)
        outbound_revision = recovery_original["revision"] if recovery_original else revision
        if recovery_original:
            journal["recovery_original"] = recovery_original
            journal["outbound_artifact_revision"] = outbound_revision
        outbound = step("outbound-prepare", "准备已登记的出库轮询器", outbound_release.prepare, ROOT, outbound_revision, release_id, allow_pending=bool(office and office.get('pending')))
        journal['outbound'] = outbound['receipt']
        atomic_json(STATE / "publish-current.json", journal)
        outputs = step("build", "构建已登记站点与浏览器扩展", build_frontends,
                       include_portal=any(target["component"] == "frontend-portal" for target in static_targets))
        if office:
            lan = step('build-pm-lan', '构建内网 PM 站', build_lan)
            step("office-static", "准备办公室静态文件与内网 PM 站", stage_static, {**{name: dist for name, dist in outputs.items() if name in {"frontend", "frontend-pm"}}, "pm-lan": lan}, office)
        backend = step("beijing-prepare", "准备北京后端与色块服务", cloud_backend.prepare, ROOT, revision,
                       allow_pending=bool(office), expected_previous=source_revisions.get('beijing-backend'),
                       resume=bool(resuming), **office_options)
        import mail_worker_release
        mail_worker = None
        if any(item.get('name') == 'ark-mail-outreach' for item in inventory.get('external_services', [])):
            mail_worker = step('mail-worker-prepare', '准备北京邮件 Worker 与固定 CLI', mail_worker_release.prepare, ROOT, revision, release_id)
            journal['mail_worker'] = mail_worker['receipt']
            atomic_json(STATE / 'publish-current.json', journal)
        import colorwork_routing
        colorwork_routes = step("routing-prepare", "校验色块路由配置", colorwork_routing.prepare, ROOT / "deploy",
                               include_singapore=include_singapore)
        targets = []
        outputs["customer-media"] = outputs["frontend"] / "customer-media"
        for target in static_targets:
            if args.cloud_only and target.get("backend_owner") == "office":
                files = static_sync.manifest(outputs[target["component"]])
                comparison = static_sync.remote(target["host"], {"action": "plan", "root": target["root"], "manifest": files})
                if comparison["missing"]:
                    journal["deferred"].append(target["domain"] + ": changed frontend waits for matching office backend")
                    print("DEFERRED " + journal["deferred"][-1], flush=True)
                    atomic_json(STATE / "publish-current.json", journal)
                    continue
            targets.append(target)
        from static_prepare import prepare_all
        prepared = step('static-prepare-all', '准备全部云端静态站', prepare_all, targets, outputs, STATE / 'transfers')
        if args.prepare_only:
            journal["status"] = "prepared"
            atomic_json(STATE / "publish-current.json", journal)
            print("Prepared and verified; no service or live static pointer activated.")
            emit("result", status="prepared", revision=revision, include_singapore=include_singapore)
            return
        journal.update(status='activating', activation_started=True)
        atomic_json(STATE / "publish-current.json", journal)
        journal['outbound'] = step("freeze", "暂停并排空出库轮询器", outbound_release.phase, outbound, 'freeze')
        if recovery_original and journal['outbound'].get('schedule') != recovery_original['outbound']['schedule']:
            raise RuntimeError('Recovery 168 outbound baseline drift')
        atomic_json(STATE / "publish-current.json", journal)
        if mail_worker:
            journal['mail_worker'] = step('mail-worker-freeze', '停止邮件领取并排空发送及回执', mail_worker_release.invoke, mail_worker, 'freeze')
            atomic_json(STATE / 'publish-current.json', journal)
        stopped = step("migration", "共享数据库迁移（无变更则跳过）", schema_release.migrate, office, inventory, args.migration_credentials) if office else []
        pending('singapore-outbound')
        journal['outbound'] = step("outbound-install", "安装完整出库制品并保持调度暂停", outbound_release.phase, outbound, 'install')
        atomic_json(STATE / "publish-current.json", journal)
        if office:
            pending('office')
            print(json.dumps(step("office-activate", "切换并验证办公室应用及静态文件", office_activate, office)), flush=True)
            verified('office')
        pending('beijing-backend')
        print(json.dumps(step("beijing-activate", "切换并验证北京后端与色块服务", cloud_backend.activate, revision)), flush=True)
        verified('beijing-backend')
        for item in colorwork_routes:
            region = item['payload']['region']
            target = 'colorwork-routing:' + region
            pending(target)
            result = step('routing:' + region, '激活色块路由 ' + region, colorwork_routing.activate, item, ROOT / 'deploy')
            if result['region'] != region:
                raise RuntimeError('Colorwork route activation returned a different region')
            verified(target)
        if office:
            with schema_release.database_lock(ROOT, office["python"]):
                schema_release.schema_check(ROOT, office["python"])
                step("seed-pm", "同步 PM 基础数据", run, [office["python"], "scripts/seed_pm.py"], cwd=ROOT / "backend")
                step("seed-pantone", "同步色卡基础数据", run, [office["python"], "scripts/import_pantone.py"], cwd=ROOT / "backend")
        for item in prepared:
            target = item['target'] + ':' + item['request']['root']
            pending(target)
            print(json.dumps(step("static-activate:" + item["request"].get("host", item["target"]), "切换并验证静态站 " + item["request"].get("host", item["target"]), static_sync.activate, item)), flush=True)
            verified(target)
        journal['outbound'] = step("outbound-activate", "更新已登记的出库脚本并核验模式目标", outbound_release.phase, outbound, 'activate')
        atomic_json(STATE / "publish-current.json", journal)
        if stopped:
            step("writers-resume", "恢复原本运行的关联写入服务", schema_release.resume_external, stopped, office, outbound=outbound, journal=journal)
        journal['outbound'] = step("outbound-verify", "核验出库版本摘要与调度状态", outbound_release.verify_completion, outbound, journal)
        verified('singapore-outbound', journal['outbound']['revision'])
        if mail_worker:
            pending('beijing-mail-worker')
            journal['mail_worker'] = step('mail-worker-activate', '切换并验证北京邮件 Worker', mail_worker_release.invoke, mail_worker, 'activate')
            journal['mail_worker'] = step('mail-worker-verify', '核验邮件 Worker 版本、OAuth 与回执', mail_worker_release.invoke, mail_worker, 'verify')
            verified('beijing-mail-worker')
        atomic_json(STATE / "publish-current.json", journal)
        if office:
            step('maintenance-resume', '全部制品验收后恢复数据库事件和镜像定时同步', schema_release.resume_maintenance, office)
            schema_release.complete(office)
        summary = {"revision": revision, "scope": scope, "include_singapore": include_singapore,
                   "source_revisions": source_revisions, 'source_confirmations': source_confirmations,
                   "schema": backend["schema"], "transfer_bytes": sum(item["bytes"] for item in prepared),
                   "deferred": journal["deferred"], "outbound": journal['outbound'],
                   "unmanaged_services": [dict(name=item['name'], status='not_deployed')
                                          for item in inventory.get('external_services', [])
                                          if item['name'] not in {'ark-okki-outbound-poller', 'ark-mail-outreach'}]}
        if mail_worker:
            summary['mail_worker'] = journal['mail_worker']
        atomic_json(STATE / "publish-success.json", summary)
        journal["status"] = "succeeded"
        atomic_json(STATE / "publish-current.json", journal)
        if office:
            from candidate_retention import record_success
            try:
                record_success(STATE, revision, previous)
            except Exception as error:
                journal['candidate_retention_error'] = type(error).__name__
                atomic_json(STATE / 'publish-current.json', journal)
                raise
            try:
                from devlog_ledger import record
                summary["devlog_ledger"] = record(office, ROOT, revision, release_id, scope)
            except Exception as error:
                # The release and rollback history are already durable. Keep the receipt actionable.
                summary["devlog_ledger"] = {"status": "failed", "error": type(error).__name__}
                print("WARNING devlog ledger hook failed: " + type(error).__name__, flush=True)
            try:
                atomic_json(STATE / "publish-success.json", summary)
            except OSError as error:
                # Maintenance will also persist the summary. Keep a verified release successful.
                print("WARNING devlog receipt update failed: " + type(error).__name__, flush=True)
        atomic_json(STATE / 'maintenance-pending.json', {
            'revision': revision, 'release_id': release_id, 'scope': scope,
            'status': 'pending', 'static_retention': {'status': 'deferred'},
            'candidate_retention': {'status': 'deferred'} if office else None})
        if getattr(args, 'inline_maintenance', False):
            from maintenance_status import complete as complete_maintenance
            from static_retention_release import run as retain_static
            try:
                summary['static_retention'] = step('static-retention', '清理过期前端资源与回滚备份',
                                                   retain_static, live, ROOT, include_office=bool(office),
                                                   include_singapore=include_singapore)
                complete_maintenance(STATE, 'static_retention', summary['static_retention'])
            except Exception as error:
                journal['static_retention_error'] = type(error).__name__ + ': ' + str(error)
                atomic_json(STATE / 'publish-current.json', journal)
                raise
            atomic_json(STATE / 'publish-success.json', summary)
            if office:
                from candidate_retention import run as retain_candidates
                try:
                    summary['candidate_retention'] = step('candidate-retention', '清理过期源码与静态暂存副本',
                                                           retain_candidates, live, ROOT, previous)
                    complete_maintenance(STATE, 'candidate_retention', summary['candidate_retention'])
                except Exception as error:
                    journal['candidate_retention_error'] = type(error).__name__
                    atomic_json(STATE / 'publish-current.json', journal)
                    raise
                atomic_json(STATE / 'publish-success.json', summary)
        else:
            summary['static_retention'] = {'status': 'deferred', 'entrypoint': '--static-retention-only'}
            if office:
                summary['candidate_retention'] = {'status': 'deferred', 'entrypoint': '--candidate-retention-only'}
            atomic_json(STATE / 'publish-success.json', summary)
            atomic_json(STATE / 'maintenance-pending.json', {
                'revision': revision, 'release_id': release_id, 'scope': scope,
                'status': 'pending', 'static_retention': summary['static_retention'],
                'candidate_retention': summary.get('candidate_retention')})
            print('APPLICATION VERIFIED; retention deferred to managed maintenance entrypoints', flush=True)
        emit("result", status="succeeded", revision=revision, completed=journal["completed"],
             include_singapore=include_singapore,
             unmanaged_services=summary["unmanaged_services"], deferred=journal["deferred"])
        print("CLOUD RELEASE COMPLETED (office not included)" if args.cloud_only else "MANAGED APPLICATION RELEASE COMPLETED")
        print(json.dumps(summary), flush=True)
        print("Independent service and terminal installation coverage: deploy/platforms.json")
        for item in inventory["pending_targets"]:
            print("PENDING " + item["component"] + ": " + item["reason"])


if __name__ == "__main__":
    sys.modules["publish"] = sys.modules[__name__]
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--whatsapp-connector-only', metavar='BASELINE_SHA', help='Publish only the reviewed office connector from a fixed baseline; no schema/backend/static activation')
    parser.add_argument('--office-beijing-ingress', choices=['prepare', 'key', 'server', 'client', 'verify', 'reconnect', 'routes-prepare', 'routes-activate', 'rollback', 'receipt-config'], help='Install and verify the dedicated Beijing office tunnel; preserve Singapore fallback')
    parser.add_argument('--color-guide-site', metavar='PLAN_JSON', help='Publish one static color guide matching the plan domain and region')
    parser.add_argument('--color-guide-navigation', metavar='PLAN_JSON', help='Publish only the Beijing color-guide navigation overlay')
    parser.add_argument('--customer-portal-site', choices=['https', 'verify'], help='Configure or verify the approved Beijing customer-site HTTPS boundary; no business gates')
    parser.add_argument('--customer-portal-application-revision', help='Pin the existing live application for config-only changes; --revision still pins this clean controller')
    parser.add_argument('--customer-portal-db-backup', action='store_true', help='Protected full revision-182 snapshot on office; no migration or service activation')
    parser.add_argument('--customer-portal-config', choices=['prepare', 'enable-access', 'enable-orders', 'stop-orders', 'close'], help='Merge protected Beijing customer config; enable-orders opens only order/PI gates, mail/outbound stay unchanged')
    parser.add_argument('--static-retention-only', action='store_true', help='Prune expired main-frontend assets and backups without restarting applications')
    parser.add_argument('--candidate-retention-only', action='store_true', help='Inspect or retire owned office source/static candidates without replaying deployment')
    parser.add_argument('--colorwork-backup-policy', action='store_true', help='Install hourly retention of two recent Colorwork recovery backups')
    parser.add_argument('--colorwork-runtime-only', metavar='BASELINE_SHA', help='Publish only a pinned Beijing Colorwork runtime dependency update')
    parser.add_argument('--agent-cloud-migration', choices=['prepare', 'validate-staged', 'freeze-source', 'copy-frozen-state', 'configure-target', 'activate-target', 'verify-target', 'retire-source', 'nginx-prepare', 'nginx-activate', 'nginx-verify', 'source-routes-prepare', 'source-routes-activate', 'source-routes-verify'], help='Execute one journalled phase of the inspected Agent migration')
    parser.add_argument('--storage-maintenance', metavar='PLAN_JSON', help='Freeze/restore API ingress and direct office LAN access')
    parser.add_argument('--recover-colorwork-start-order', metavar='PLAN_JSON', help='Recover the inspected schema-160 dependency-order interruption')
    parser.add_argument('--finalize-release', metavar='PLAN_JSON', help='Complete the inspected post-DDL activated release without repeating migrations')
    parser.add_argument('--recover-office-readiness', metavar='PLAN_JSON', help='Restore an inspected no-DDL rollback and resume its original release')
    parser.add_argument('--recover-legacy-audit', action='store_true', help='Resume the inspected schema-302 application startup interruption')
    parser.add_argument('--recover-office-activation', metavar='PLAN_JSON', help='Resume the inspected schema-186 office readiness interruption')
    parser.add_argument('--recover-routing-activation', metavar='PLAN_JSON', help='Resume the inspected schema-262 routing interruption without DDL or application restart')
    parser.add_argument('--recover-outbound-activation', metavar='PLAN_JSON', help='Resume the inspected post-static outbound activation interruption')
    parser.add_argument('--storage-cutover', metavar='PLAN_JSON', help='Execute a journalled COS cutover phase')
    parser.add_argument("--storage-routing-only", metavar="PROBES_JSON", help="Prepare/activate public COS routing with explicit cloud object probes")
    parser.add_argument("--okki-outbound-only", action="store_true", help="Deploy and enable only the Beijing outbound worker")
    parser.add_argument('--okki-sync-only', metavar='PLAN_JSON', help='Prepare/activate only the reviewed Beijing outbound mirror')
    parser.add_argument('--mail-worker-stage', choices=['prepare', 'provision', 'configure', 'oauth', 'enable-sending'], help='Prepare Beijing mail service/OAuth without activating application code')
    parser.add_argument('--sales-agent-stage', choices=['prepare', 'configure', 'verify', 'model', 'activate', 'verify-active', 'pause'], help='Prepare or activate the dedicated Beijing research agent')
    parser.add_argument('--sales-agent-model-config', help='Local private model file; transferred through SSH stdin only')
    parser.add_argument('--sales-agent-reuse-model', action='store_true', help='Revalidate the unchanged protected cloud model saved by the preceding pause')
    parser.add_argument('--sales-agent-runtime-revision', help='Full SHA of the existing prepared sales runtime')
    parser.add_argument("--cloud-only", action="store_true")
    parser.add_argument(INCLUDE_SINGAPORE, action="store_true", help="Explicitly include Singapore deployment targets")
    parser.add_argument("--no-pull", action="store_true")
    parser.add_argument("--revision", help="Pin a reviewed full commit SHA; fetch still runs unless --no-pull")
    parser.add_argument("--live-root", help="Installed checkout for a pinned deployer under its .deploy_state/sources")
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--inline-maintenance", action="store_true", help="Run retention after application verification; default records deferred maintenance")
    parser.add_argument('--restore-service-only', action='store_true', help='With --recover-office-readiness: restore the verified old service and stop before resuming publication')
    parser.add_argument("--restore-pre151", metavar="PLAN", help="Restore only the reviewed compatible applications after the failed 151 migration")
    parser.add_argument("--office-lan-https", metavar="PLAN", help="Configure only office LAN HTTPS using an existing domain certificate")
    parser.add_argument("--shipping-video-routing-only", action="store_true", help="Enable 100MB private shipping video uploads on existing backends")
    parser.add_argument("--voucher-routing-only", action="store_true", help="Route recharge uploads and voucher reads to each site's COS backend")
    parser.add_argument("--factory-inbound-routing-only", action="store_true", help="Route factory delivery review and private images to the office")
    parser.add_argument("--followup-recording-routing-only", action="store_true", help="Allow 200MB follow-up recordings on Beijing; refuse them on the frp entry")
    parser.add_argument("--receipt-routing-only", action="store_true", help="Route receipts and 10MiB proofs to the office only")
    parser.add_argument("--teamrouter-chat-route", choices=["prepare", "activate", "rollback"], help="Manage only the Singapore TeamRouter chat route")
    parser.add_argument("--whatsapp-routing-only", action="store_true", help="Route WhatsApp connector APIs to the single office connector")
    parser.add_argument("--colorwork-routing-only", action="store_true", help="Route colorwork to the existing healthy Beijing module")
    parser.add_argument("--migrate-only", metavar="PLAN", help="Execute only the reviewed 137 -> 138 migration using a verified local plan")
    parser.add_argument("--recover-migration-168", action="store_true", help="Recover only the inspected 168 collation incident")
    parser.add_argument("--invoice-schema-only", metavar="PLAN", help="Repair only the reviewed 164 -> 167 invoice schema gap")
    parser.add_argument("--recover-invoice-166", metavar="PLAN", help="Resume only the inspected partial invoice migration 166")
    parser.add_argument("--recover-migration-151", action="store_true", help="Resume only the reviewed 151 foreign-key failure preserving original writer evidence")
    parser.add_argument("--recover-migration-149", action="store_true", help="Resume only the inspected revision-149 overflow with original writer evidence")
    parser.add_argument("--migration-credentials", help="Override protected DBA user/password file; defaults to .deploy_state/credentials/migration.env when DDL is pending")
    try:
        args = parser.parse_args()
        if args.recover_legacy_audit:
            if (not args.live_root or not args.no_pull or not args.revision or any(value for key, value in vars(args).items()
                    if key not in {'recover_legacy_audit', 'prepare_only', 'live_root', 'revision', 'no_pull'})):
                raise RuntimeError('Recovery requires the pinned managed controller and original two-host scope')
            from recover_legacy_audit import execute
            print(json.dumps(execute(args.revision, args.prepare_only)), flush=True)
            sys.exit(0)
        if getattr(args, 'teamrouter_chat_route', None):
            from teamrouter_chat_routing import validate_args, execute
            validate_args(args)
            with deployment_lock():
                execute(args.teamrouter_chat_route)
            sys.exit(0)
        if getattr(args, 'whatsapp_connector_only', None):
            from whatsapp_connector_release import validate_args, execute
            validate_args(args)
            with deployment_lock():
                print(json.dumps(execute(Path(__file__).resolve().parent.parent, ROOT, STATE,
                                         args.revision, args.whatsapp_connector_only, args.prepare_only)), flush=True)
            sys.exit(0)
        if args.office_beijing_ingress:
            if any(value for key, value in vars(args).items() if key != 'office_beijing_ingress'):
                raise RuntimeError('Office ingress accepts only its stage')
            from office_beijing_ingress import execute
            with deployment_lock():
                print(json.dumps(execute(args.office_beijing_ingress)), flush=True)
            sys.exit(0)
        if args.colorwork_runtime_only:
            if not args.revision or any(value for key, value in vars(args).items()
                                        if key not in {'colorwork_runtime_only', 'revision', 'prepare_only'}):
                raise RuntimeError('Colorwork runtime release requires only the baseline, --revision and optional --prepare-only')
            from colorwork_runtime import execute_local
            with deployment_lock():
                execute_local(ROOT, args.colorwork_runtime_only, args.revision, args.prepare_only)
            sys.exit(0)
        for option, module in [('color_guide_site', 'color_guide_site'), ('color_guide_navigation', 'color_guide_navigation')]:
            if getattr(args, option):
                options = {'include_singapore': args.include_singapore} if option == 'color_guide_site' else {}
                if any(value for key, value in vars(args).items() if key not in {option, 'prepare_only', *options}):
                    raise RuntimeError('Incompatible color guide release options')
                import importlib
                with deployment_lock():
                    importlib.import_module(module).execute(getattr(args, option), args.prepare_only, **options)
                sys.exit(0)
        if getattr(args, 'restore_service_only', False) and not getattr(args, 'recover_office_readiness', None):
            raise RuntimeError('--restore-service-only requires --recover-office-readiness PLAN')
        if args.whatsapp_routing_only and any(value for key, value in vars(args).items()
                                               if key not in {"whatsapp_routing_only", "prepare_only", "include_singapore"}):
            raise RuntimeError("WhatsApp routing only accepts --prepare-only and --include-singapore")
        if (args.sales_agent_model_config or args.sales_agent_runtime_revision or args.sales_agent_reuse_model) and not args.sales_agent_stage:
            raise RuntimeError('Sales parameters require --sales-agent-stage')
        if args.sales_agent_stage:
            if any(value for key, value in vars(args).items() if key not in {'sales_agent_stage', 'sales_agent_model_config', 'sales_agent_runtime_revision', 'sales_agent_reuse_model', 'revision', 'live_root', 'no_pull'}):
                raise RuntimeError('Sales preparation cannot be combined with application release actions')
            if (int(bool(args.sales_agent_model_config)) + int(args.sales_agent_reuse_model)) != int(args.sales_agent_stage == 'model'):
                raise RuntimeError('Model stage requires exactly one private file or protected cloud reuse')
            if bool(args.sales_agent_runtime_revision) != (args.sales_agent_stage in {'model', 'activate', 'verify-active', 'pause'}):
                raise RuntimeError('Model activation must bind the existing runtime revision')
            from sales_agent_release import execute
            with deployment_lock():
                execute(Path(__file__).resolve().parent.parent, args.revision, args.sales_agent_stage, STATE,
                        args.sales_agent_model_config, args.sales_agent_runtime_revision, reuse_model=args.sales_agent_reuse_model)
            sys.exit(0)
        if args.customer_portal_application_revision and not args.customer_portal_config:
            raise RuntimeError('Customer application revision only applies to customer config')
        if args.customer_portal_config:
            if any(value for key, value in vars(args).items() if key not in {'customer_portal_config', 'revision', 'customer_portal_application_revision'}):
                raise RuntimeError('Customer configuration only accepts its phase and pinned revision')
            from customer_portal_site import execute
            execute(args.customer_portal_config, args.revision, config=True, application_revision=args.customer_portal_application_revision)
            sys.exit(0)
        if args.customer_portal_db_backup:
            if any(value for key, value in vars(args).items() if key not in {'customer_portal_db_backup', 'revision', 'live_root', 'no_pull'}):
                raise RuntimeError('Portal backup only accepts the installed root and pinned revision')
            from customer_portal_backup import execute
            execute(args.revision)
            sys.exit(0)
        if args.customer_portal_site:
            if any(value for key, value in vars(args).items() if key not in {'customer_portal_site', 'prepare_only', 'revision'}):
                raise RuntimeError('Customer-site infrastructure only accepts its phase and --prepare-only')
            from customer_portal_site import execute
            execute(args.customer_portal_site, args.revision, args.prepare_only)
            sys.exit(0)
        if args.static_retention_only:
            from static_retention_release import execute
            print(json.dumps(execute(args, ROOT, Path(__file__).resolve().parent.parent, deployment_lock)), flush=True)
            sys.exit(0)
        if args.candidate_retention_only:
            from candidate_retention import execute
            print(json.dumps(execute(args, ROOT, Path(__file__).resolve().parent.parent, deployment_lock)), flush=True)
            sys.exit(0)
        if args.okki_sync_only:
            if any(value for key, value in vars(args).items() if key not in {'okki_sync_only', 'prepare_only'}):
                raise RuntimeError('Outbound mirror release only accepts its plan and --prepare-only')
            from okki_sync_release import execute
            execute(args.okki_sync_only, args.prepare_only)
            sys.exit(0)
        if args.recover_migration_168 and any(value for key, value in vars(args).items() if key not in {"recover_migration_168", "prepare_only", "revision", "live_root", "no_pull", "migration_credentials", "include_singapore"}):
            raise RuntimeError("Recovery 168 only accepts a pinned full release")
        if args.mail_worker_stage:
            if any(value for key, value in vars(args).items() if key not in {'mail_worker_stage', 'revision', 'live_root', 'no_pull'}):
                raise RuntimeError('Mail setup cannot be combined with application release actions')
            source = Path(__file__).resolve().parent.parent
            actual = run(['git', 'rev-parse', 'HEAD'], cwd=source, capture=True)
            if args.revision != actual or run(['git', 'status', '--porcelain', '--untracked-files=normal'], cwd=source, capture=True):
                raise RuntimeError('Mail setup requires the clean pinned candidate')
            with deployment_lock():
                if args.mail_worker_stage in {'configure', 'enable-sending'}:
                    from mail_worker_config import configure
                    print(json.dumps(configure(source, ROOT, args.revision, enable_sending=args.mail_worker_stage == 'enable-sending')), flush=True)
                else:
                    from mail_worker_release import execute
                    execute(source, args.revision, args.mail_worker_stage)
        elif args.colorwork_backup_policy:
            if any(value for key, value in vars(args).items() if key not in {'colorwork_backup_policy', 'prepare_only'}):
                raise RuntimeError('Backup policy only accepts --prepare-only')
            from colorwork_backup_policy import execute
            execute(args.prepare_only)
        elif args.agent_cloud_migration:
            if any(value for key, value in vars(args).items() if key != 'agent_cloud_migration'):
                raise RuntimeError('Agent migration cannot be combined with other release actions')
            from agent_cloud_migration import execute
            execute(args.agent_cloud_migration)
        elif args.recover_colorwork_start_order:
            if any(value for key, value in vars(args).items() if key not in {'recover_colorwork_start_order', 'prepare_only', 'include_singapore'}):
                raise RuntimeError('Start-order recovery only accepts --prepare-only and --include-singapore')
            require_singapore(args.include_singapore, '色块启动顺序恢复')
            from recover_colorwork_order import execute
            execute(args.recover_colorwork_start_order, args.prepare_only)
        elif args.storage_cutover:
            if any(value for key, value in vars(args).items() if key not in {'storage_cutover', 'prepare_only'}):
                raise RuntimeError('Storage cutover only accepts --prepare-only')
            from storage_cutover import execute
            execute(args.storage_cutover, args.prepare_only)
        elif args.recover_office_readiness:
            if any(value for key, value in vars(args).items() if key not in {'recover_office_readiness', 'restore_service_only', 'prepare_only', 'live_root', 'revision', 'no_pull', 'include_singapore'}):
                raise RuntimeError('Readiness recovery requires only its pinned controller and reviewed plan')
            from recover_office_readiness import execute
            print(json.dumps(execute(args.recover_office_readiness, args)), flush=True)
        elif args.recover_routing_activation:
            if any(value for key, value in vars(args).items() if key not in {'recover_routing_activation', 'prepare_only', 'live_root', 'revision', 'no_pull', 'include_singapore'}):
                raise RuntimeError('Routing recovery cannot be combined with other release actions')
            require_singapore(args.include_singapore, '历史色块路由及静态站发布恢复')
            from recover_routing_activation import execute
            print(json.dumps(execute(args.recover_routing_activation, args.prepare_only)), flush=True)
        elif args.recover_outbound_activation:
            if any(value for key, value in vars(args).items() if key not in {'recover_outbound_activation', 'prepare_only', 'live_root', 'revision', 'no_pull'}):
                raise RuntimeError('Outbound recovery only accepts its pinned controller and reviewed plan')
            from recover_outbound_activation import execute
            print(json.dumps(execute(args.recover_outbound_activation, args.prepare_only)), flush=True)
        elif args.recover_office_activation:
            if any(value for key, value in vars(args).items() if key not in {'recover_office_activation', 'prepare_only', 'live_root', 'revision', 'no_pull', 'include_singapore'}):
                raise RuntimeError('Office recovery only accepts its pinned controller and reviewed plan')
            require_singapore(args.include_singapore, '历史办公室激活后的色块路由及静态站恢复')
            from recover_office_activation import execute
            if marker('publish-current').get('recovery', {}).get('phase') == 'outbound-activate':
                from recover_release_completion import execute
            print(json.dumps(execute(args.recover_office_activation, args.prepare_only)), flush=True)
        elif args.finalize_release:
            if any(value for key, value in vars(args).items() if key not in {'finalize_release', 'prepare_only', 'include_singapore'}):
                raise RuntimeError('Release finalization only accepts --prepare-only and --include-singapore')
            require_singapore(args.include_singapore, '历史色块路由及静态站发布收尾')
            from release_finalize_dispatch import execute
            execute(args.finalize_release, args.prepare_only)
        elif args.storage_maintenance:
            if any(value for key, value in vars(args).items() if key not in {'storage_maintenance', 'prepare_only', 'include_singapore'}):
                raise RuntimeError('Storage maintenance only accepts --prepare-only and --include-singapore')
            require_singapore(args.include_singapore, 'COS 切换维护窗口')
            from storage_maintenance import execute
            execute(args.storage_maintenance, args.prepare_only)
        elif args.storage_routing_only:
            if any(value for key, value in vars(args).items() if key not in {"storage_routing_only", "prepare_only", "include_singapore"}):
                raise RuntimeError('Storage routing only accepts --prepare-only and --include-singapore')
            from storage_routing import execute
            execute(args.prepare_only, args.storage_routing_only, include_singapore=args.include_singapore)
        elif args.factory_inbound_routing_only:
            if any(value for key, value in vars(args).items() if key not in {"factory_inbound_routing_only", "prepare_only", "include_singapore"}):
                raise RuntimeError("Factory inbound routing only accepts --prepare-only and --include-singapore")
            from voucher_routing import execute
            execute(args.prepare_only, feature="factory-inbound", include_singapore=args.include_singapore)
        elif args.followup_recording_routing_only:
            if any(value for key, value in vars(args).items() if key not in {"followup_recording_routing_only", "prepare_only", "include_singapore"}):
                raise RuntimeError("Follow-up recording routing only accepts --prepare-only and --include-singapore")
            from voucher_routing import execute
            execute(args.prepare_only, feature="followup-recording", include_singapore=args.include_singapore)
        elif args.receipt_routing_only:
            if any(value for key, value in vars(args).items() if key not in {"receipt_routing_only", "prepare_only", "include_singapore"}):
                raise RuntimeError("Receipt routing only accepts --prepare-only and --include-singapore")
            from voucher_routing import execute
            execute(args.prepare_only, feature="receipt", include_singapore=args.include_singapore)
        elif args.okki_outbound_only:
            if any(value for key, value in vars(args).items() if key not in {"okki_outbound_only", "prepare_only"}):
                raise RuntimeError("Outbound-only accepts only --prepare-only")
            from okki_outbound_release import execute
            execute(args.prepare_only)
        elif args.restore_pre151:
            if any(value for key, value in vars(args).items() if key not in {"restore_pre151", "prepare_only"}):
                raise RuntimeError("Restore pre151 only accepts its plan and --prepare-only")
            from restore_152 import execute
            execute(args.restore_pre151, args.prepare_only)
        elif args.office_lan_https:
            if args.shipping_video_routing_only or args.colorwork_routing_only or args.voucher_routing_only or args.migrate_only or args.cloud_only or args.no_pull or args.revision or args.recover_migration_149 or args.recover_migration_151 or args.migration_credentials:
                raise RuntimeError("Office LAN HTTPS only accepts its plan and --prepare-only")
            from office_lan_https import execute
            execute(args.office_lan_https, args.prepare_only)
        elif args.whatsapp_routing_only:
            from voucher_routing import execute
            execute(args.prepare_only, feature="whatsapp", include_singapore=args.include_singapore)
        elif args.shipping_video_routing_only:
            if args.colorwork_routing_only or args.voucher_routing_only or args.migrate_only or args.cloud_only or args.no_pull or args.revision or args.recover_migration_149 or args.recover_migration_151 or args.migration_credentials:
                raise RuntimeError("Shipping video routing only accepts --prepare-only")
            from voucher_routing import execute
            execute(args.prepare_only, feature="shipping-video", include_singapore=args.include_singapore)
        elif args.colorwork_routing_only:
            if args.voucher_routing_only or args.migrate_only or args.cloud_only or args.no_pull or args.revision or args.recover_migration_149 or args.recover_migration_151 or args.migration_credentials:
                raise RuntimeError("Colorwork routing only accepts --prepare-only")
            from colorwork_routing import execute
            execute(args.prepare_only, include_singapore=args.include_singapore)
        elif args.voucher_routing_only:
            if args.migrate_only or args.cloud_only or args.no_pull or args.revision or args.recover_migration_149 or args.recover_migration_151 or args.migration_credentials:
                raise RuntimeError("Voucher routing only accepts --prepare-only")
            from voucher_routing import execute
            execute(args.prepare_only, include_singapore=args.include_singapore)
        elif args.recover_invoice_166:
            if any(value for key, value in vars(args).items()
                   if key not in {"recover_invoice_166", "prepare_only", "migration_credentials"}):
                raise RuntimeError("Invoice 166 recovery accepts only its plan and migration credential")
            from invoice_schema_repair import recover_execute
            recover_execute(args.recover_invoice_166, args.migration_credentials, args.prepare_only)
        elif args.invoice_schema_only:
            if any(value for key, value in vars(args).items()
                   if key not in {"invoice_schema_only", "prepare_only", "migration_credentials"}):
                raise RuntimeError("Invoice schema repair accepts only its plan and migration credential")
            from invoice_schema_repair import execute
            execute(args.invoice_schema_only, args.migration_credentials, args.prepare_only)
        elif args.migrate_only:
            if args.cloud_only or args.no_pull or args.revision or args.recover_migration_149 or args.recover_migration_151:
                raise RuntimeError("Migration-only uses its pinned plan; cloud-only/no-pull/revision do not apply")
            from migration_only import execute
            execute(args.migrate_only, args.migration_credentials, args.prepare_only)
        else:
            publish(args)
    except Exception as error:
        from source_release import ProductionSourceUnresolved
        if getattr(locals().get('args'), 'recover_legacy_audit', False):
            print('RECOVERY FAILED: ' + str(error), file=sys.stderr, flush=True)
            sys.exit(1)
        if isinstance(error, (ScopeSelectionError, ProductionSourceUnresolved)):
            print(str(error), file=sys.stderr, flush=True)
            sys.exit(1)
        if getattr(locals().get('args'), 'whatsapp_connector_only', None):
            print('CONNECTOR RELEASE FAILED: ' + str(error), file=sys.stderr, flush=True)
            sys.exit(1)
        if any(getattr(locals().get('args'), key, None) for key in ['candidate_retention_only', 'static_retention_only', 'okki_sync_only', 'mail_worker_stage', 'colorwork_backup_policy', 'storage_maintenance', 'finalize_release', 'storage_cutover', 'recover_colorwork_start_order']):
            print('STORAGE MAINTENANCE FAILED: ' + str(error), file=sys.stderr, flush=True)
            sys.exit(1)
        if not getattr(locals().get("args"), "teamrouter_chat_route", None) and not getattr(locals().get("args"), "factory_inbound_routing_only", False) and not getattr(locals().get("args"), "followup_recording_routing_only", False) and not getattr(locals().get("args"), "office_beijing_ingress", None) and not getattr(locals().get("args"), "whatsapp_routing_only", False) and not getattr(locals().get("args"), "storage_routing_only", None) and not getattr(locals().get("args"), "receipt_routing_only", False) and not getattr(locals().get("args"), "okki_outbound_only", False) and STATE.exists() and not getattr(locals().get("args"), "restore_pre151", None) and not getattr(locals().get("args"), "office_lan_https", None) and not getattr(locals().get("args"), "migrate_only", None) and not getattr(locals().get("args"), "invoice_schema_only", None) and not getattr(locals().get("args"), "recover_invoice_166", None) and not getattr(locals().get("args"), "voucher_routing_only", False) and not getattr(locals().get("args"), "colorwork_routing_only", False) and not getattr(locals().get("args"), "shipping_video_routing_only", False):
            journal = marker("publish-current")
            if journal.get('status') != 'succeeded':
                journal.update(status="failed", error_type=type(error).__name__)
            atomic_json(STATE / "publish-current.json", journal)
        print("DEPLOY FAILED: " + str(error), file=sys.stderr, flush=True)
        sys.exit(1)
