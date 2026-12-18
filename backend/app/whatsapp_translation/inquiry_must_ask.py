"""Administrator-maintained inquiry questions and their per-reply progress."""

from sqlalchemy.orm import Session

from app.system.models import SysDict
from app.whatsapp_translation.reply_schemas import MustAskProgress, MustAskProgressItem


MUST_ASK_DICT_TYPE = "whatsapp_inquiry_must_ask"


def active_items(db: Session) -> list[dict]:
    """Return the global ordered checklist; inactive rows never reach the model."""
    rows = (
        db.query(SysDict)
        .filter(SysDict.type == MUST_ASK_DICT_TYPE, SysDict.is_active.is_(True))
        .order_by(SysDict.sort.asc(), SysDict.id.asc())
        .all()
    )
    return [
        {
            "key": row.code,
            "label": row.label,
            "sort": row.sort,
            "collected_when": row.remark or "",
        }
        for row in rows
    ]


def _reported_keys(value, field: str) -> set[str] | None:
    if not isinstance(value, dict):
        return None
    items = value.get(field)
    if not isinstance(items, list) or any(not isinstance(item, str) for item in items):
        return None
    return set(items)


def build_progress(items: list[dict], reported) -> MustAskProgress | None:
    """Parse optional model bookkeeping without ever suppressing a usable reply.

    Missing or malformed fields mean every active item is still pending. Unknown
    keys are discarded, and the next question is always the first pending row in
    administrator order.
    """
    if not items:
        return None
    collected = _reported_keys(reported, "collected")
    declined = _reported_keys(reported, "declined")
    if collected is None or declined is None:
        collected, declined = set(), set()
    allowed = {item["key"] for item in items}
    collected &= allowed
    declined &= allowed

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
