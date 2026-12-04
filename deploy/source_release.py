"""Prepare source without modifying the running office checkout."""

import os
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import time


SHA = re.compile(r"[0-9a-f]{40}")
SHA256 = re.compile(r"[0-9a-f]{64}")


class ProductionSourceUnresolved(RuntimeError):
    """No candidate may be prepared until the production source is known."""


def receipt(state, name):
    try:
        value = json.loads((state / (name + '.json')).read_text(encoding='utf-8-sig'))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise ProductionSourceUnresolved(f'Production source unresolved: unreadable {name} receipt') from error
    if not isinstance(value, dict):
        raise ProductionSourceUnresolved(f'Production source unresolved: invalid {name} receipt')
    return value


def target_names(config, scope, include_singapore, *, candidate=False):
    from release_scope import targets_for_scope

    if scope == 'office-whatsapp-connector':
        return {'office'}
    if not isinstance(config, dict) or scope not in {'office-and-cloud', 'cloud-only'}:
        raise ValueError('Invalid managed release inventory or scope')
    targets = {'beijing-backend', 'singapore-outbound'}  # Existing journal key for the outbound worker.
    if scope == 'office-and-cloud':
        targets.add('office')
    if any(item['name'] == 'ark-mail-outreach' for item in config.get('external_services', [])):
        targets.add('beijing-mail-worker')
    targets.update(f"{item['host']}:{item['root']}" for item in targets_for_scope(
        config['static_targets'], include_singapore, 'static', config=config, log=False))
    routing = config.get('routing_targets')
    if routing is None and candidate:
        from release_scope import inventory
        routing = inventory(Path(__file__).resolve().parent)['routing_targets']
    if routing is not None:
        targets.update('colorwork-routing:' + item['region'] for item in targets_for_scope(
            routing['colorwork'], include_singapore, 'routing', config=config, log=False))
    return targets


def verified_targets(state, git):
    success = receipt(state, 'publish-success')
    revisions = successful_targets(success, git)
    observations = target_receipts(state)
    targets = {target: row['revision'] for target, row in observations.items()}
    summary = state / 'publish-success.json'
    if success and 'source_revisions' not in success:
        # Fixed recovery entry points can finish a historical controller's
        # release. Its newer receipt supersedes the ledger only for its targets.
        recorded = summary.stat().st_mtime_ns
        revisions.update({target: sha for target, sha in targets.items()
                          if target not in revisions or observations[target]['recorded_ns'] > recorded})
    else:
        revisions.update(targets)
    # Legacy single-target operations had no source attestation. A newer
    # activation receipt can invalidate an older global version, never supply it.
    for name, key in (('outbound/current', 'singapore-outbound'), ('colorwork-routing', None)):
        path = state / (name + '.json')
        if not path.exists() or (summary.exists() and path.stat().st_mtime_ns <= summary.stat().st_mtime_ns):
            continue
        scoped = receipt(state, name)
        if key and scoped.get('status') in {'enabled', 'verified'}:
            previous = success.get('outbound') or {}
            if key not in targets and scoped.get('digest') != previous.get('digest'):
                revisions[key] = None
        elif not key and scoped.get('status') in {'activated', 'failed'}:
            for item in scoped.get('prepared', []):
                target = 'colorwork-routing:' + item['payload']['region']
                if target not in targets:
                    revisions[target] = None
    return revisions


def successful_targets(success, git):
    if not success:
        return {}
    revision = success.get('revision')
    scope = success.get('scope')
    include_singapore = success.get('include_singapore', True)
    if (not isinstance(revision, str) or not SHA.fullmatch(revision)
            or scope not in {'office-and-cloud', 'cloud-only'} or type(include_singapore) is not bool):
        raise ProductionSourceUnresolved('Production source unresolved: invalid successful release scope or revision')
    if 'source_revisions' in success:
        revisions = success['source_revisions']
        if not isinstance(revisions, dict):
            raise ProductionSourceUnresolved('Production source unresolved: invalid successful release target map')
        return dict(revisions)

    # Earlier successful receipts predate the target map. Use the inventory
    # from that receipt's commit and its exact scope, never today's inventory.
    try:
        config = json.loads(git('show', revision + ':deploy/platforms.json').lstrip('\ufeff'))
        targets = target_names(config, scope, include_singapore)
    except (subprocess.CalledProcessError, ValueError, KeyError, TypeError) as error:
        raise ProductionSourceUnresolved(f'Production source unresolved: inventory at {revision} unavailable') from error
    deferred = success.get('deferred', [])
    if not isinstance(deferred, list) or any(not isinstance(note, str) for note in deferred):
        raise ProductionSourceUnresolved('Production source unresolved: invalid deferred target list')
    for item in config['static_targets']:
        if any(note.startswith(item['domain'] + ':') for note in deferred):
            targets.discard(f"{item['host']}:{item['root']}")
    revisions = dict.fromkeys(targets, revision)
    for target, key, status in (('singapore-outbound', 'outbound', 'verified'), ('beijing-mail-worker', 'mail_worker', 'verify')):
        if target in revisions:
            component = success.get(key)
            revisions[target] = component.get('revision') if isinstance(component, dict) and component.get('status') == status else None
    return revisions


def record_target(state, target, revision):
    """Persist a verified revision, or null while the outcome of an activation is unknown."""
    from publish import atomic_json

    targets = target_receipts(state)
    targets[target] = {'revision': revision, 'recorded_ns': time.time_ns()}
    atomic_json(state / 'source-targets.json', targets)


def target_receipts(state):
    targets = receipt(state, 'source-targets')
    if any(not isinstance(row, dict) or 'revision' not in row
           or (row['revision'] is not None and not valid_sha(row['revision']))
           or type(row.get('recorded_ns')) is not int for row in targets.values()):
        raise ProductionSourceUnresolved('Production source unresolved: invalid source-targets receipt')
    return targets


def recorded_revisions(state):
    return {target: row['revision'] for target, row in target_receipts(state).items()}


def verify_static_confirmation(git, revision, target, digest):
    from static_sync import remote

    if not isinstance(digest, str) or not SHA256.fullmatch(digest):
        raise ProductionSourceUnresolved(f'Production source unresolved: {target} requires a full artifact SHA-256')
    try:
        inventory = json.loads(git('show', revision + ':deploy/platforms.json').lstrip('\ufeff'))
        static = next(item for item in inventory['static_targets'] if f"{item['host']}:{item['root']}" == target)
        active = remote(static['host'], {'action': 'active-artifact', 'root': static['root']})
        if active['artifact_sha256'] != digest:
            raise ValueError(f"active artifact changed to {active['artifact_sha256']}")
    except (OSError, ValueError, KeyError, StopIteration, RuntimeError, subprocess.SubprocessError) as error:
        raise ProductionSourceUnresolved(f'Production source unresolved: {target} static evidence could not be verified '
                                         f'({type(error).__name__}: {error})') from error


def confirm_sources(state, git, previous, revision, scope, include_singapore, required, revisions, current):
    unknown = {target for target in required if not valid_sha(revisions.get(target))}
    if not unknown:
        return {}
    supplied = receipt(state, 'source-confirmations')
    retry = (current.get('status') != 'succeeded' and current.get('revision') == revision and current.get('scope') == scope
             and current.get('include_singapore', True) is include_singapore)
    decisions = {target: row for target, row in current.get('source_confirmations', {}).items()
                 if retry and target in unknown}
    for target, row in decisions.items():
        if 'artifact_sha256' in row:
            verify_static_confirmation(git, revision, target, row['artifact_sha256'])
        if valid_sha(row.get('revision')):
            revisions[target] = row['revision']
    if (supplied.get('candidate') == revision and supplied.get('scope') == scope
            and supplied.get('include_singapore') is include_singapore):
        rows = supplied.get('targets')
        if not isinstance(rows, dict):
            raise ProductionSourceUnresolved('Production source unresolved: source-confirmations.json requires a targets object')
        journal = state / 'publish-current.json'
        journal_sha = hashlib.sha256(journal.read_bytes()).hexdigest() if journal.exists() else None
        applicable = (unknown - decisions.keys()) & rows.keys()
        if applicable and supplied.get('journal_sha256') != journal_sha:
            raise ProductionSourceUnresolved('Production source unresolved: release journal changed; refresh source-confirmations.json')
        for target in sorted(applicable):
            row = rows[target]
            if (not isinstance(row, dict) or not all(isinstance(row.get(key), str) and row[key].strip()
                    for key in ('reviewed_by', 'evidence'))):
                raise ProductionSourceUnresolved(f'Production source unresolved: {target} confirmation requires reviewer and evidence')
            source = row.get('revision')
            artifact = 'artifact_sha256' in row
            if artifact:
                if row.get('first_release') or (source is not None and not valid_sha(source)):
                    raise ProductionSourceUnresolved(f'Production source unresolved: conflicting static evidence for {target}')
                verify_static_confirmation(git, revision, target, row['artifact_sha256'])
            if valid_sha(source):
                if row.get('first_release'):
                    raise ProductionSourceUnresolved(f'Production source unresolved: conflicting source evidence for {target}')
                if target == 'office' and source != previous:
                    raise ProductionSourceUnresolved('Production source unresolved: office confirmation must match running checkout')
                revisions[target] = source
            elif not artifact and row.get('first_release') is True and source is None and target not in {'office', 'beijing-backend'}:
                published = receipt(state, 'publish-success').get('revision')
                try:
                    if published:
                        inventory = json.loads(git('show', published + ':deploy/platforms.json').lstrip('\ufeff'))
                        if target in target_names(inventory, 'office-and-cloud', True, candidate=True):
                            raise ValueError('target was already registered')
                except (subprocess.CalledProcessError, ValueError, KeyError, TypeError) as error:
                    raise ProductionSourceUnresolved(f'Production source unresolved: {target} cannot be confirmed as a first release') from error
                if valid_sha(recorded_revisions(state).get(target)) or target in current.get('completed', []):
                    raise ProductionSourceUnresolved(f'Production source unresolved: {target} already has activation history')
            elif not artifact:
                raise ProductionSourceUnresolved(f'Production source unresolved: {target} needs a full revision, static artifact or genuine first release')
            decisions[target] = {
                **{key: row[key] for key in ('revision', 'first_release', 'artifact_sha256', 'reviewed_by', 'evidence') if key in row},
                'journal_sha256': journal_sha,
            }
    missing = sorted(unknown - decisions.keys())
    if missing:
        raise ProductionSourceUnresolved('Production source unresolved: missing verified receipt for ' + ', '.join(missing)
                                         + '; see deploy/README.md and .deploy_state/source-confirmations.json')
    return decisions


def valid_sha(value):
    return isinstance(value, str) and bool(SHA.fullmatch(value))


def clean_revision(source):
    if subprocess.check_output(['git', 'status', '--porcelain', '--untracked-files=normal'], cwd=source):
        raise ProductionSourceUnresolved('Commit reviewed source before the scoped release; checkout must be clean')
    return subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=source, encoding='utf-8').strip()


def activation_in_progress(journal):
    outbound = journal.get('outbound')
    return journal.get('status') != 'succeeded' and (
        journal.get('activation_started') or journal.get('completed') or journal.get('status') == 'activating'
        or (isinstance(outbound, dict) and outbound.get('status') in {'frozen', 'installed_paused', 'enabled', 'verified'}))


def production_sources(state, git, previous, revision, required, *, scope='office-and-cloud', include_singapore=False):
    revisions = verified_targets(state, git) if required - {'office'} else {}
    current = receipt(state, 'publish-current')
    outbound = current.get('outbound')
    retry = (current.get('revision') == revision and current.get('scope') == scope
             and current.get('include_singapore', True) is include_singapore)
    interrupted = activation_in_progress(current)
    if interrupted:
        completed = dict.fromkeys(current.get('completed', []), current.get('revision'))
        if 'singapore-outbound' in completed:
            completed['singapore-outbound'] = outbound.get('revision') if isinstance(outbound, dict) else None
        revisions.update(completed)
        revisions.update(recorded_revisions(state))
        # Older controllers did not identify the in-flight target. Only their
        # verified completions are evidence when switching to a new candidate.
        if not retry and (current.get('legacy_sources_unresolved') or 'pending_sources' not in current):
            for target in required - completed.keys():
                revisions[target] = None
        if retry:
            for target in current.get('pending_sources', []):
                if target in required and not valid_sha(revisions.get(target)):
                    # Check the last known source as well as the bound retry.
                    revisions[target] = current.get('source_revisions', {}).get(target)
    if 'office' in required:
        office = receipt(state, 'office-success')
        connector = receipt(state, 'whatsapp-connector-release')
        if office.get('revision') == previous:
            revisions['office'] = previous
        elif (connector.get('status') == 'succeeded' and connector.get('revision') == previous
              and isinstance(connector.get('activation'), dict) and connector['activation'].get('revision') == previous):
            revisions['office'] = previous
        else:
            revisions.pop('office', None)
    if 'beijing-backend' in required:
        from cloud_backend import active_source
        try:
            revisions['beijing-backend'] = active_source(resume_revision=revision if retry and interrupted else None)
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            raise ProductionSourceUnresolved('Production source unresolved: Beijing success receipt and checkout could not be verified '
                                             f'({type(error).__name__}: {error})') from error
    decisions = confirm_sources(state, git, previous, revision, scope, include_singapore, required, revisions, current)
    return revisions, decisions


def first_production_merge_base(git, candidate, production):
    """Recover the common base before production entered the first-parent history."""
    if production == candidate or git('merge-base', production, candidate) != production:
        return None
    merges = git('rev-list', '--first-parent', '--merges', '--parents', f'{production}..{candidate}')
    for row in merges.splitlines():
        merge, first_parent, *_ = row.split()
        if git('merge-base', production, merge) != production or git('merge-base', production, first_parent) == production:
            continue
        bases = git('merge-base', '--all', production, first_parent).splitlines()
        if len(bases) != 1:
            raise ProductionSourceUnresolved('Production source unresolved: production merge has multiple common bases')
        return bases[0]
    return None


def merge_tree(live, candidate, production, base):
    options = ['--merge-base=' + base] if base else []
    result = subprocess.run(
        ['git', 'merge-tree', '--write-tree', '--name-only', '-z', *options, candidate, production],
        cwd=live, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60,
    )
    fields = result.stdout.decode('utf-8', errors='replace').split('\0')
    tree = fields[0].strip()
    if result.returncode not in {0, 1} or not valid_sha(tree):
        raise ProductionSourceUnresolved(f'Production source unresolved: cannot compare {production}; check Git history and Git version')
    if result.returncode == 1:
        conflicts = fields[1:fields.index('', 1)] if '' in fields[1:] else fields[1:]
        if not conflicts:
            raise ProductionSourceUnresolved(f'Production source unresolved: Git reported a conflict in {production}')
        return tree, conflicts
    return tree, []


def registered_bases(live, git, revision, production, ledger):
    for entry in ledger:
        old, replacement = entry['production'], entry['replacement']
        if git('merge-base', old, production) != old or git('merge-base', replacement, revision) != replacement:
            continue
        proof, conflicts = merge_tree(live, replacement, old, first_production_merge_base(git, replacement, old))
        if conflicts or proof != git('rev-parse', replacement + '^{tree}'):
            raise ProductionSourceUnresolved(f'Invalid hotfix registration: {replacement} does not preserve {old}')
        yield entry


def hotfix_ledger(git, revision):
    path = 'deploy/hotfix-ledger.json'
    try:
        if not git('ls-tree', revision, '--', path):
            return []
        records = json.loads(git('show', revision + ':' + path))
    except (ValueError, OSError, subprocess.SubprocessError) as error:
        raise ProductionSourceUnresolved(f'Production source unresolved: unreadable {path}') from error
    if not isinstance(records, list) or any(not isinstance(row, dict)
            or not all(valid_sha(row.get(key)) for key in ('production', 'replacement'))
            or not isinstance(row.get('evidence'), str) or not row['evidence'].strip() for row in records):
        raise ProductionSourceUnresolved('Production source unresolved: invalid deploy/hotfix-ledger.json')
    return records


def ensure_production_retained(live, git, revision, revisions, *, ledger=()):
    """Apply only the production-side changes to the candidate tree, without a checkout."""
    candidate_tree = git('rev-parse', revision + '^{tree}')
    failures = []
    for production in dict.fromkeys(sha for sha in revisions.values() if sha is not None):
        targets = ', '.join(target for target, sha in revisions.items() if sha == production)
        try:
            git('cat-file', '-e', production + '^{commit}')
            base = first_production_merge_base(git, revision, production)
            tree, conflicts = merge_tree(live, revision, production, base)
            if tree != candidate_tree or conflicts:
                for registered in registered_bases(live, git, revision, production, ledger):
                    checked_tree, checked_conflicts = merge_tree(live, revision, production, registered['production'])
                    if checked_tree == candidate_tree and not checked_conflicts:
                        print(f"{targets}: verified hotfix {registered['production']} via "
                              f"{registered['replacement']} ({registered['evidence']})", flush=True)
                        tree, conflicts = checked_tree, checked_conflicts
                        break
        except (OSError, subprocess.SubprocessError) as error:
            raise ProductionSourceUnresolved(f'Production source unresolved for {targets}: cannot compare {production}') from error
        if conflicts:
            failures.append(f'{targets} ({production}): conflicting paths: ' + ', '.join(conflicts))
        elif tree != candidate_tree:
            paths = git('-c', 'core.quotePath=false', 'diff', '--name-status', candidate_tree, tree, '--')
            failures.append(f'{targets} ({production}): candidate lacks production changes:\n{paths}')
    if failures:
        raise ProductionSourceUnresolved('Production hotfix check blocked candidate ' + revision + '\n' + '\n'.join(failures))


def prepare(live, state, pull, pinned_revision=None, *, scope='office-and-cloud', include_singapore=False):
    if pinned_revision and not re.fullmatch(r"[0-9a-f]{40}", pinned_revision):
        raise ValueError("Pinned release requires a full commit SHA")

    def git(*args):
        return subprocess.check_output(["git", *args], cwd=live, encoding='utf-8').strip()

    previous = git("rev-parse", "HEAD")
    if git("status", "--porcelain", "--untracked-files=normal"):
        raise RuntimeError("Commit reviewed source before publishing; checkout must be clean")
    revision = previous
    if pull:
        git("fetch", "--prune")
    if pinned_revision:
        revision = git("rev-parse", pinned_revision + "^{commit}")
        if git("merge-base", previous, revision) != previous:
            raise RuntimeError("Pinned deployment is not a fast-forward")
    elif pull:
        upstream = git("rev-parse", "@{upstream}")
        base = git("merge-base", previous, upstream)
        if base == previous:
            revision = upstream
        elif base != upstream:
            raise RuntimeError("Deployment source is not a fast-forward; reconcile Git first")
    try:
        config = json.loads(git('show', revision + ':deploy/platforms.json').lstrip('\ufeff')) if scope != 'office-whatsapp-connector' else {}
        required = target_names(config, scope, include_singapore, candidate=True)
    except (subprocess.CalledProcessError, ValueError, KeyError, TypeError) as error:
        raise ProductionSourceUnresolved('Production source unresolved: candidate inventory unavailable') from error
    observed, decisions = production_sources(state, git, previous, revision, required, scope=scope, include_singapore=include_singapore)
    ensure_production_retained(live, git, revision, {target: observed.get(target) for target in sorted(required)},
                               ledger=hotfix_ledger(git, revision))
    source = state / "sources" / revision
    if not source.exists():
        source.parent.mkdir(parents=True, exist_ok=True)
        git("worktree", "add", "--detach", str(source), revision)
        from candidate_retention import record_created
        record_created(state, source, revision, 'source')
    # Ignored build/runtime settings stay on this machine, never in release archives.
    settings = {}
    for name in ("frontend", "frontend-pm", "backend"):
        for original in (live / name).glob(".env*"):
            if original.name.endswith((".example", ".sample")) or not original.is_file():
                continue
            destination = source / name / original.name
            if name == "backend":
                if original.name != ".env":
                    continue
                if not destination.exists():
                    os.link(original, destination)
            else:
                shutil.copy2(original, destination)
            settings[destination.relative_to(source).as_posix()] = hashlib.sha256(destination.read_bytes()).hexdigest()
    from candidate_retention import record_settings
    record_settings(state, source, settings)
    return source, revision, previous, observed, decisions
