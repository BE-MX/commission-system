"""Administrator-maintained inquiry questions and their per-reply progress."""

from sqlalchemy.orm import Session

from app.system.models import SysDict
from app.whatsapp_translation.reply_schemas import MustAskProgress, MustAskProgressItem


MUST_ASK_DICT_TYPE = "whatsapp_inquiry_must_ask"


def _clean(value) -> str:
    # Python's strip() keeps U+FEFF while the extension's trim() drops it.
    return str(value or "").replace("\ufeff", "").strip()


def active_items(db: Session) -> list[dict]:
    """Return the global ordered checklist; inactive or blank rows never reach the model.

    A blank key or label would fail the response schema and take every reply
    down, so such admin rows are skipped instead.
    """
    rows = (
        db.query(SysDict)
        .filter(SysDict.type == MUST_ASK_DICT_TYPE, SysDict.is_active.is_(True))
        .order_by(SysDict.sort.asc(), SysDict.id.asc())
        .all()
    )
    items: list[dict] = []
    seen: set[str] = set()
    for row in rows:
        key, label = _clean(row.code), _clean(row.label)
        if not key or not label:
            continue
        if key in seen:
            # Two admin codes can collapse to one after cleaning (e.g. a BOM
            # prefix); keep both questions with distinct, stable progress keys.
            suffix = f"#{row.id}"
            key = key[:64 - len(suffix)] + suffix
        seen.add(key)
        items.append({
            "key": key,
            "label": label,
            "sort": row.sort,
            "collected_when": row.remark or "",
        })
    return items


def _reported_keys(value, field: str) -> set[str] | None:
    if not isinstance(value, dict):
        return None
    items = value.get(field, [])
    if not isinstance(items, list) or any(not isinstance(item, str) for item in items):
        return None
    return set(items)


def build_progress(items: list[dict], reported) -> MustAskProgress | None:
    """Parse optional model bookkeeping without ever suppressing a usable reply.

    An omitted list counts as empty; a malformed value means every active item is
    still pending. Unknown keys are ignored, and the next question is always the
    first pending row in administrator order.
    """
    if not items:
        return None
    collected = _reported_keys(reported, "collected")
    declined = _reported_keys(reported, "declined")
    if collected is None or declined is None:
        collected, declined = set(), set()

    progress = []
    next_key = None
    for item in items:
        key = item["key"]
        if key in declined:
            status = "declined"
        elif key in collected:
            status = "collected"
        else:
            status = "pending"
            if next_key is None:
                next_key = key
        progress.append(MustAskProgressItem(key=key, label=item["label"], status=status))
    return MustAskProgress(items=progress, next_key=next_key)
