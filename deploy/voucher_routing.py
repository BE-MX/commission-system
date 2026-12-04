"""Publish only the two voucher routes through deploy.bat."""

import json
from pathlib import Path

from static_sync import remote_python
from release_scope import routing_targets

HERE = Path(__file__).resolve().parent


def remote(host, request):
    result = remote_python(host, HERE / "voucher_routing_remote.py", request, sudo=True)
    if result.returncode:
        raise RuntimeError(result.stderr.strip() or "Voucher routing failed")
    return json.loads(result.stdout)


def execute(prepare_only, feature="voucher", *, include_singapore=False):
    import publish

    with publish.deployment_lock():
        journal = {"status": "preparing", "completed": []}
        if feature not in {"voucher", "shipping-video", "receipt", "whatsapp", "factory-inbound", "followup-recording"}:
            raise ValueError("Unknown routing feature")
        record = publish.STATE / f"{feature}-routing.json"
        publish.atomic_json(record, journal)
        try:
            prepared = []
            for target in routing_targets(HERE, 'voucher', include_singapore, feature + ' 路由'):
                region, host = target['region'], target['host']
                prefix = "domestic-voucher" if feature == "voucher" else feature
                snippet = (HERE / "nginx" / f"{prefix}-{region}.conf").read_text()
                payload = {"region": region, "snippet": snippet, "action": "prepare", "feature": feature}
                result = remote(host, payload)
                prepared.append((host, payload, result))
            journal.update(status="prepared", prepared=[item[2] for item in prepared])
            publish.atomic_json(record, journal)
            if not prepare_only:
                # Prepare every selected site before activation.
                for host, payload, result in prepared:
                    activated = remote(host, {**payload, **result, "action": "activate"})
                    journal["completed"].append(activated)
                    publish.atomic_json(record, journal)
                journal["status"] = "activated"
                publish.atomic_json(record, journal)
        except Exception:
            journal["status"] = "failed"
            publish.atomic_json(record, journal)
            raise
        print(json.dumps(journal))
