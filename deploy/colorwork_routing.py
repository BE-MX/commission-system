"""Route both public Ark sites to the single Beijing workbench owner."""

import json
from pathlib import Path

from static_sync import remote_python
from release_scope import routing_targets

HERE = Path(__file__).resolve().parent


def remote(host, request, source=HERE):
    result = remote_python(host, source / "colorwork_routing_remote.py", request, sudo=True)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "Colorwork routing failed")
    return json.loads(result.stdout)


def prepare(source=HERE, *, include_singapore=False):
    prepared = []
    for target in routing_targets(source, 'colorwork', include_singapore, '色块路由'):
        region, host = target['region'], target['host']
        snippet = (source / "nginx" / f"colorwork-{region}.conf").read_text()
        payload = {"region": region, "snippet": snippet, "action": "prepare"}
        result = remote(host, payload, source)
        prepared.append({"host": host, "payload": {**payload, **result}})
    return prepared


def activate(item, source=HERE):
    return remote(item["host"], {**item["payload"], "action": "activate"}, source)


def execute(prepare_only, *, include_singapore=False):
    import publish
    from source_release import clean_revision, record_target

    with publish.deployment_lock():
        revision = clean_revision(HERE.parent) if not prepare_only else None
        journal = {"status": "preparing", "completed": []}
        record = publish.STATE / ("colorwork-routing-prepare.json" if prepare_only else "colorwork-routing.json")
        publish.atomic_json(record, journal)
        try:
            prepared = prepare(include_singapore=include_singapore)
            journal.update(status="prepared", prepared=prepared)
            publish.atomic_json(record, journal)
            if not prepare_only:
                for item in prepared:
                    region = item['payload']['region']
                    target = 'colorwork-routing:' + region
                    record_target(publish.STATE, target, None)
                    result = activate(item)
                    if result['region'] != region:
                        raise RuntimeError('Colorwork route activation returned a different region')
                    record_target(publish.STATE, target, revision)
                    journal['completed'].append(result)
                    publish.atomic_json(record, journal)
                journal["status"] = "activated"
                publish.atomic_json(record, journal)
        except Exception:
            journal["status"] = "failed"
            publish.atomic_json(record, journal)
            raise
        print(json.dumps(journal))
