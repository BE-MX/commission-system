"""Select opt-in deployment destinations from the release inventory."""

import json
from pathlib import Path


INCLUDE_SINGAPORE = '--include-singapore'


class ScopeSelectionError(RuntimeError):
    """A requested scope differs from the scope required by the operation."""


def inventory(source):
    return json.loads((source / 'platforms.json').read_text(encoding='utf-8-sig'))


def targets_for_scope(targets, include_singapore, description, *, config, log=True):
    # A reviewed older candidate may predate these fields. Use the current
    # controller's policy for it while preserving its registered targets.
    hosts = config.get('opt_in_hosts') or inventory(Path(__file__).resolve().parent)['opt_in_hosts']
    if include_singapore:
        return list(targets)
    selected, skipped = [], []
    for target in targets:
        if target['host'] in hosts['singapore']:
            skipped.append(target.get('domain', target['host']))
        else:
            selected.append(target)
    if skipped and log:
        print(f'已跳过新加坡：{description} {"、".join(skipped)}（加 {INCLUDE_SINGAPORE} 才更新）', flush=True)
    return selected


def routing_targets(source, kind, include_singapore, description):
    config = inventory(source)
    routing = config.get('routing_targets') or inventory(Path(__file__).resolve().parent)['routing_targets']
    return targets_for_scope(routing[kind], include_singapore, description, config=config)


def require_singapore(include_singapore, description):
    if not include_singapore:
        raise ScopeSelectionError(f'已跳过新加坡：{description}（加 {INCLUDE_SINGAPORE} 才更新）；此专项需要完整范围')
