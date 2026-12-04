"""Prepare source without modifying the running office checkout."""

import os
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess


SHA = re.compile(r"[0-9a-f]{40}")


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


def production_sources(state, git, previous, revision, required, *, scope='office-and-cloud', include_singapore=False):
    revisions = verified_targets(state, git) if required - {'office'} else {}
    current = receipt(state, 'publish-current')
    outbound = current.get('outbound')
    install_started = isinstance(outbound, dict) and outbound.get('status') in {'frozen', 'installed_paused', 'enabled', 'verified'}
    if current.get('status') != 'succeeded' and (current.get('activation_started') or current.get('completed')
            or current.get('status') == 'activating' or install_started):
        if (current.get('revision') != revision or current.get('scope') != scope
                or current.get('include_singapore', True) is not include_singapore):
            raise ProductionSourceUnresolved('Production source unresolved: finish the prior activation or inspect its target receipts')
        # An interrupted operation may have activated some targets without
        # writing a completion record. Check the last verified versions and
        # resume only the exact candidate already in the journal.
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
            revisions['beijing-backend'] = active_source()
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as error:
            raise ProductionSourceUnresolved('Production source unresolved: Beijing success receipt and checkout could not be verified') from error
    unknown = sorted(target for target in required
                     if not isinstance(revisions.get(target), str) or not SHA.fullmatch(revisions[target]))
    if unknown:
        raise ProductionSourceUnresolved('Production source unresolved: missing verified receipt for ' + ', '.join(unknown))
    return revisions


def history_only_merge_base(git, candidate, production):
    """Detect a merge that recorded production ancestry without changing its first parent's tree."""
    if production == candidate or git('merge-base', production, candidate) != production:
        return None
    merges = git('rev-list', '--first-parent', '--merges', '--parents', f'{production}..{candidate}')
    for row in merges.splitlines():
        merge, first_parent, *_ = row.split()
        if git('merge-base', production, merge) != production or git('merge-base', production, first_parent) == production:
            continue
        if git('rev-parse', merge + '^{tree}') != git('rev-parse', first_parent + '^{tree}'):
            return None
        bases = git('merge-base', '--all', production, first_parent).splitlines()
        if len(bases) != 1:
            raise ProductionSourceUnresolved('Production source unresolved: history-only merge has multiple common bases')
        return bases[0]
    return None


def ensure_production_retained(live, git, revision, revisions):
    """Apply only the production-side changes to the candidate tree, without a checkout."""
    candidate_tree = git('rev-parse', revision + '^{tree}')
    failures = []
    for production in dict.fromkeys(revisions.values()):
        targets = ', '.join(target for target, sha in revisions.items() if sha == production)
        try:
            git('cat-file', '-e', production + '^{commit}')
            base = history_only_merge_base(git, revision, production)
            options = ['--merge-base=' + base] if base else []
            result = subprocess.run(
                ['git', 'merge-tree', '--write-tree', '--name-only', '-z', *options, revision, production],
                cwd=live, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60,
            )
        except (OSError, subprocess.SubprocessError) as error:
            raise ProductionSourceUnresolved(f'Production source unresolved for {targets}: cannot compare {production}') from error
        fields = result.stdout.decode('utf-8', errors='replace').split('\0')
        tree = fields[0].strip()
        if result.returncode not in {0, 1} or not SHA.fullmatch(tree):
            raise ProductionSourceUnresolved(f'Production source unresolved for {targets}: cannot compare {production}; check Git history and Git version')
        if result.returncode == 1:
            conflicts = fields[1:fields.index('', 1)] if '' in fields[1:] else fields[1:]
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
    observed = production_sources(state, git, previous, revision, required, scope=scope, include_singapore=include_singapore)
    ensure_production_retained(live, git, revision, {target: observed[target] for target in sorted(required)})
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
    return source, revision, previous, observed
