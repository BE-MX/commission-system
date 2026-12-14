"""Customer-only reconciliation may carry evidence, never waive a real recheck."""
from copy import deepcopy
from datetime import datetime
from hashlib import sha256
import logging

from app.core.time import beijing_now
from app.shipping_inspection import audit_service, outbound_recheck, outbound_sync_service
from app.shipping_inspection.outbound_sync_plan import canonical_identity, digest, index, number, physical

LINE_FIELDS = ('outbound_record_id', 'order_id', 'order_record_id', 'product_id', 'sku_id',
               'sku_code', 'product_name', 'product_cn_name', 'product_model', 'product_unit', 'outbound_count')
INSPECTION_FIELDS = ('id', 'status', 'edit_version', 'submitted_by', 'submitted_at', 'photo_count', 'remark')
logger = logging.getLogger(__name__)


def text_hash(value):
    return sha256(str(value or '').strip().encode()).hexdigest()


def stamp(value):
    return value.isoformat(sep=' ', timespec='microseconds') if hasattr(value, 'isoformat') else value


def media_snapshot(photos):
    return [{'id': str(p.id), 'item_id': str(p.item_id) if p.item_id is not None else None,
             'media_type': p.media_type, 'sort': p.sort, 'created_by': p.created_by,
             'created_at': stamp(p.created_at),
             'file_hash': sha256(p.file_path.encode()).hexdigest()} for p in photos]


def conditions(invoice):
    return {'invoice_id': str(invoice.id), 'inspection_requirement': invoice.inspection_requirement,
            'packaging_quantity': invoice.packaging_quantity, 'remark_hash': text_hash(invoice.remark)}


def _inspection_snapshot(inspection):
    original = {key: stamp(getattr(inspection, key)) for key in INSPECTION_FIELDS if key != 'remark'}
    return {**original, 'remark_hash': text_hash(inspection.remark)}


def _submission_digest(proof, verified, original):
    # A later customer correction must still prove the last confirmed submission.
    # Mirror catch-up can change remote photo keys to local ones, never the order line.
    aliases = {str(row['local_item_id']): str(row['remote_item_id']) for row in proof['item_links']}
    lines = {str(row['outbound_record_id']): str(row['order_record_id']) for row in proof['record_list']}
    media = deepcopy(proof['media'])
    for photo in media:
        key = photo['item_id']
        if key is not None:
            photo['item_id'] = lines[key[5:] if key.startswith('okki:') else aliases[key]]
    # JS round-trips integral floats as integers.
    items = [{**row, 'qty': str(number(row['qty']).normalize())} for row in verified['items']]
    return digest([original, proof['conditions'], media, {**verified, 'items': items}])


def baseline(invoice, header, links, inspection, photos, event):
    """Current submitted mirror proof, read while holding the inspection mutex."""
    updated = header.get('update_time')
    if not updated or not inspection.submitted_at:
        return None
    if (datetime.fromisoformat(str(updated)).replace(microsecond=0) >= inspection.submitted_at.replace(microsecond=0)
            and not (event.result or {}).get('reconciled_submission')):
        return None
    safe_header = {key: value for key, value in header.items() if key != 'remark'}
    safe_header['remark_hash'] = text_hash(header.get('remark'))
    original = _inspection_snapshot(inspection)
    return {'version': 2, 'header': safe_header,
            'record_list': [{key: row[key] for key in LINE_FIELDS if key in row} for row in links],
            'item_links': [{'local_item_id': str(row['local_item_id']),
                            'remote_item_id': str(row['remote_item_id'])} for row in links],
            'inspection': original,
            'media': media_snapshot(photos), 'conditions': conditions(invoice),
            'previous_result': {key: (event.result or {}).get(key, []) for key in ('stale_media_ids', 'required_recheck_ids')}}


def _unit(value):
    # The existing outbound planner and renderer use Piece for an empty unit.
    value = str(value or 'Piece').strip().casefold()
    return 'piece' if value in {'piece', '件', ''} else value


def same_goods(before, after):
    old, new = index(before, 'order_record_id'), index(after, 'order_record_id')
    index(before, 'outbound_record_id'); index(after, 'outbound_record_id')
    if not old or set(old) != set(new):
        return False
    for identity, row in old.items():
        other = new[identity]
        for field in ('order_id', 'product_id', 'sku_id'):
            if canonical_identity(row.get(field)) != canonical_identity(other.get(field)):
                return False
        # Missing old descriptive keys cannot prove unchanged inspection conditions.
        for field in ('sku_code', 'product_name', 'product_cn_name', 'product_model', 'product_unit'):
            if field not in row or field not in other:
                return False
            if field == 'product_unit':
                if _unit(row[field]) != _unit(other[field]):
                    return False
            elif str(row[field] or '').strip() != str(other[field] or '').strip():
                return False
        if number(row.get('outbound_count')) <= 0 or number(row['outbound_count']) != number(other.get('outbound_count')):
            return False
    return True


def _verified_matches(verified, header, lines):
    """Require the same version and line bindings before using the raw mirror as proof."""
    if (not isinstance(verified, dict) or verified['update_time'] != header['update_time']
            or verified['serial_id'] != header['serial_id']
            or text_hash(verified['remark']) != header['remark_hash']
            or str(verified['warehouse_id']) != str(header['warehouse_id'])):
        return False
    rows = []
    for item in verified['items']:
        key = item['item_id']
        if not isinstance(key, str) or not key.startswith('okki:'):
            return False
        rows.append({'outbound_record_id': key[5:], 'order_id': item['order_id'],
                     'order_record_id': item['order_record_id'], 'product_id': item['product_id'],
                     'sku_id': item['sku_id'], 'sku_code': item['sku'], 'product_name': item['product_name'],
                     'product_cn_name': item['product_cn_name'], 'product_model': item['spec'],
                     'product_unit': item['unit'], 'outbound_count': item['qty']})
    return _same_bindings(lines, rows)


def _same_bindings(links, records):
    remote = {str(row['order_record_id']): str(row['outbound_record_id']) for row in records}
    return same_goods(links, records) and all(
        str(row['outbound_record_id']) == remote[str(row['order_record_id'])]
        for row in links)


def _media_matches(proof, photos, mappings, aliases):
    saved = deepcopy(proof['media'])
    by_id = {row['id']: row for row in saved}
    for move in mappings:
        row = by_id[str(move['photo_id'])]
        if row['item_id'] != move['before'] or move['before'] != 'okki:' + aliases[move['after']]:
            return False
        row['item_id'] = move['after']
    return bool(saved) and saved == media_snapshot(photos)


def _plan(invoice, header, links, inspection, photos, event, history, outbound):
    result = {'mode': 'recheck', 'message': '旧证据不足，保留照片并继续复验', 'moves': [], 'baseline_event_id': None}
    if inspection is None:
        return {**result, 'mode': 'none', 'message': '尚无验货照片'}
    previous = event.result or {}
    restoring = inspection.status == 'draft'
    proof = None
    mirrored = (history and history.scope == 'mirror-sync' and history.operator_user_id == 0
                and history.inspection_id == inspection.id and history.edit_version == inspection.edit_version)
    verified = previous.get('verified')
    mappings = []
    if inspection.status == 'submitted':
        if previous.get('stale_media_ids') or previous.get('required_recheck_ids'):
            return result
        proof = baseline(invoice, header, links, inspection, photos, event)
    elif not restoring or verified is not None or inspection.recalled_by != 0 or inspection.updated_by != 0:
        return result
    if mirrored and history.action == ('mirror_recheck' if restoring else 'mirror_link'):
        payload = history.payload or {}
        if restoring or payload.get('company_id') == str(outbound['company_info']['id']):
            if (payload.get('previous_company_id') != str(invoice.customer_id)
                    or payload.get('company_id') != str(outbound['company_info']['id'])
                    or payload.get('outbound_invoice_id') != str(outbound['outbound_invoice_id'])
                    or payload.get('update_time') != header.get('update_time')
                    or payload.get('update_time') != outbound.get('update_time')
                    or payload.get('whole_changed') is not False or payload.get('material_changed') != restoring
                    or history.result != {key: previous.get(key, []) for key in ('stale_media_ids', 'required_recheck_ids')}
                    or not _same_bindings(links, outbound['record_list'])):
                return result
            proof = payload.get('customer_reconcile_baseline')
            previous_verified = payload.get('previous_verified')
            if not restoring and previous_verified is not None:
                if verified != {**previous_verified, 'update_time': payload['update_time']}:
                    return result
            elif verified is not None:
                return result
            verified = previous_verified
            mappings = payload.get('mappings', [])
            result['baseline_event_id'] = history.id
    # Version 1 filled missing keys with NULL; its completeness is unprovable.
    if not isinstance(proof, dict) or proof.get('version') != 2:
        return result
    original = proof.get('inspection') or {}
    prior = proof.get('previous_result') or {}
    if (original.get('status') != 'submitted' or not original.get('submitted_at') or not original.get('submitted_by')
            or prior.get('stale_media_ids') != [] or prior.get('required_recheck_ids') != []
            or proof.get('conditions') != conditions(invoice)):
        return result
    if (str(original.get('id')) != str(inspection.id)
            or original.get('edit_version') != inspection.edit_version - int(restoring)
            or original.get('submitted_by') != inspection.submitted_by
            or original.get('submitted_at') != stamp(inspection.submitted_at)
            or original.get('photo_count') != inspection.photo_count
            or original.get('remark_hash') != text_hash(inspection.remark)):
        return result
    old_header = proof.get('header') or {}
    old = proof.get('record_list')
    if verified is not None and not _verified_matches(verified, old_header, old):
        return result
    if datetime.fromisoformat(old_header['update_time']).replace(microsecond=0) >= inspection.submitted_at.replace(microsecond=0):
        if not verified or previous.get('reconciled_submission') != _submission_digest(proof, verified, original):
            return result
    if (str(old_header.get('outbound_invoice_id')) != str(outbound['outbound_invoice_id'])
            or old_header.get('serial_id') != outbound.get('serial_id')
            or old_header.get('remark_hash') != text_hash(outbound.get('remark'))
            or not old_header.get('warehouse_id')
            or str(old_header['warehouse_id']) != str(outbound['invoice_warehouse_info']['id'])):
        return {**result, 'message': '仓库、备注或原单证据变化，仍需复验'}
    if not same_goods(old, outbound['record_list']):
        return {**result, 'message': '商品、数量或验货条件变化，仍需复验'}
    aliases = {str(row['local_item_id']): str(row['remote_item_id']) for row in proof.get('item_links', [])}
    old_by_remote = index(old, 'outbound_record_id')
    if (len(proof['item_links']) != len(old) or len(aliases) != len(old)
            or set(aliases.values()) != set(old_by_remote)):
        return result
    if not _media_matches(proof, photos, mappings, aliases):
        return {**result, 'message': '照片已有新操作，保留当前复验状态'}
    photographed = set()
    for photo in photos:
        if photo.item_id is None:
            continue
        remote_id = str(photo.item_id)[5:] if str(photo.item_id).startswith('okki:') else aliases.get(str(photo.item_id))
        if remote_id not in old_by_remote:
            return result
        if photo.media_type == 'image':
            photographed.add(remote_id)
    if not any(p.item_id is None and p.media_type == 'image' for p in photos):
        return result
    if invoice.inspection_requirement == 'detail' and any(
            str(row['outbound_record_id']) not in photographed for row in old if physical(row)):
        return result
    # The generic carry helper moves bindings. Its loose product-only matcher is
    # intentionally not used: same_goods requires the original order-line ID and
    # every physical condition before constructing these one-to-one pairs.
    pairs = {str(row['order_record_id']): str(row['order_record_id']) for row in old}
    carry_plan = {'before': {'record_list': old}, 'item_links': proof['item_links']}
    simulated = deepcopy(photos)
    # Use current local IDs only when the raw mirror has exactly the live goods
    # and remote identities. Otherwise the existing okki: overlay bridge applies.
    usable_links = links if _same_bindings(links, outbound['record_list']) else []
    moves = outbound_recheck.carry_media(carry_plan, outbound, usable_links, simulated, pairs)
    details = index(verified['items'], 'order_record_id') if verified else {}
    source_items = []
    for row in outbound['record_list']:
        key = str(row['order_record_id'])
        detail = details.get(key, {})
        source_items.append({'unique_id': key, 'model': detail.get('model') or row.get('product_model'),
                             'size': detail.get('size'), 'color': detail.get('color')})
    return {**result, 'mode': 'restore' if restoring else 'preserve',
            'message': '仅客户变更，恢复原验货和照片，无需补验' if restoring else '仅客户变更，保留原验货和照片，无需补验',
            'moves': moves, 'proof': proof, 'source_items': source_items}


def plan(*args):
    try:
        return _plan(*args)
    except (ValueError, KeyError, TypeError):
        logger.warning('Customer reconciliation photo baseline incomplete')
        print('[customer-reconcile] incomplete photo baseline; recheck retained', flush=True)
        return {'mode': 'recheck', 'message': '旧证据不足，保留照片并继续复验', 'moves': [], 'baseline_event_id': None}


def apply(db, invoice, inspection, photos, event, outcome, outbound, actor):
    if inspection is None:
        return
    inspection.customer_name = invoice.customer_name
    if outcome['mode'] in {'restore', 'preserve'}:
        by_id = {photo.id: photo for photo in photos}
        for move in outcome['moves']:
            by_id[move['media_id']].item_id = move['to']
        # Never manufacture a submitter/date. These fields were compared with the
        # original audit above and remain untouched, as does the recall history.
        inspection.status = 'submitted'
        inspection.edit_version += 1
        inspection.updated_by = actor
        event.action = 'sync_done'
        event.result = {**(event.result or {}), 'stale_media_ids': [], 'required_recheck_ids': [],
                        'verified': outbound_sync_service._snapshot(outcome, outbound),
                        'message': outcome['message'], 'customer_reconciled_at': str(beijing_now())}
        event.result['reconciled_submission'] = _submission_digest(
            outcome['proof'], event.result['verified'], _inspection_snapshot(inspection))
        event.result.pop('print_before_recheck', None)
    else:
        # If the live read outran the mirror, invalidate now, without discarding
        # any existing evidence or unresolved recheck requirement.
        previous = event.result or {}
        event.result = {**previous,
                        'stale_media_ids': sorted(set(previous.get('stale_media_ids') or []) | {p.id for p in photos}),
                        'required_recheck_ids': sorted(set(previous.get('required_recheck_ids') or []) | {'__whole__'})}
        if inspection.status == 'submitted':
            inspection.status = 'draft'
            inspection.edit_version += 1
            inspection.recalled_at, inspection.recalled_by = beijing_now(), actor
            inspection.updated_by = actor
    audit_service.record(db, 'customer_reconcile', actor, inspection.outbound_record_id, inspection=inspection,
        context={'scope': 'customer-reconcile', 'source': 'pc'},
        payload={'invoice_id': invoice.id, 'baseline_event_id': outcome['baseline_event_id']},
        result={'mode': outcome['mode'], 'moves': outcome['moves'], 'media_ids': [p.id for p in photos]})
