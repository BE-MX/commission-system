"""内贸工序进度 —— 展开、口径计算、状态回算

被 order_service（下单/改量/发货）和 report_service（报工/撤销）共用，
放在这里两边都不用互相 import，避免循环依赖。

核心口径（全系统唯一定义处）：
    可报数量(第N道) = 累计完成(第N-1道) − 累计完成(第N道)
    首道的上游 = 明细下单数量
不存冗余的「待做数量」字段：推导值永远自洽，冗余字段必然漂移。
"""

from collections import defaultdict

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.domestic import constants as C
from app.domestic import route_rule_service, routing_service
from app.domestic.models import (
    DomesticItemProgress,
    DomesticItemUnit,
    DomesticOrder,
    DomesticOrderItem,
    DomesticReportLog,
    DomesticSkipLog,
)
from app.domestic.product_service import get_route_steps
from app.production.models import Process


def init_item_progress(db: Session, item: DomesticOrderItem, route_id: int | None = None) -> int:
    """按工艺路线把明细展开成逐工序进度行。返回展开的工序数。

    有过报工痕迹（哪怕已全部撤销）就拒绝重建：进度行是报工流水的 FK 父，
    删掉会连带级联抹掉撤销记录，审计断档。
    """
    rid = route_id or item.route_id
    if not rid:
        return 0
    steps = get_route_steps(db, rid)
    if not steps:
        return 0

    log_count = db.query(func.count(DomesticReportLog.id)).filter(
        DomesticReportLog.item_id == item.id
    ).scalar() or 0
    if log_count:
        raise ValueError(f"该明细已有 {log_count} 条报工记录，不能重建工序进度")
    skip_count = db.query(func.count(DomesticSkipLog.id)).filter(
        DomesticSkipLog.item_id == item.id
    ).scalar() or 0
    if skip_count:
        raise ValueError(f"该明细已有 {skip_count} 条跳过记录，不能重建工序进度")

    existing = db.query(DomesticItemProgress).filter(DomesticItemProgress.item_id == item.id).all()
    if any(p.completed_qty > 0 for p in existing):
        raise ValueError("该明细已有报工数量，不能重建工序进度")
    for p in existing:
        db.delete(p)
    db.flush()

    # 序号自己按位置重排，不沿用路线表的 step_order —— 全部数量口径都建立在
    # 「相邻序号 = 上下游」上，路线侧一旦出现跳号（那是另一个域的实现细节），
    # 上游就会算错。这里重排等于把这个假设焊死在自己域内。
    for idx, step in enumerate(steps, start=1):
        db.add(DomesticItemProgress(
            item_id=item.id,
            route_id=rid,
            process_id=step.process_id,
            step_order=idx,
            completed_qty=0,
            status=0,
        ))
    item.route_id = rid
    db.flush()
    return len(steps)


def build_progress_view(
    db: Session,
    item: DomesticOrderItem,
    *,
    public_only: bool = False,
) -> list[dict]:
    """逐工序视图，带每道的可报数量。"""
    progress = progress_rows_by_item(db, [item.id])
    if item.id not in progress:
        return []
    units = routing_service.active_units(db, item)
    view = build_progress_views(db, [item], progress, {item.id: units})[item.id]
    return [row for row in view if row["show_in_domestic_track"]] if public_only else view


def progress_rows_by_item(db: Session, item_ids: list[int]) -> dict[int, list[DomesticItemProgress]]:
    if not item_ids:
        return {}
    grouped = defaultdict(list)
    for row in db.query(DomesticItemProgress).filter(DomesticItemProgress.item_id.in_(item_ids)).order_by(
        DomesticItemProgress.item_id, DomesticItemProgress.step_order,
    ):
        grouped[row.item_id].append(row)
    return grouped


def build_progress_views(
    db: Session,
    items: list[DomesticOrderItem],
    progress_by_item: dict[int, list[DomesticItemProgress]],
    units_by_item: dict[int, list[DomesticItemUnit]],
) -> dict[int, list[dict]]:
    """批量装配订单明细的工序进度，沿用单条明细的通行口径。"""
    if not progress_by_item:
        return {}
    process_ids = {row.process_id for rows in progress_by_item.values() for row in rows}
    process_meta = {
        process_id: (name, bool(show_in_track))
        for process_id, name, show_in_track in db.query(
            Process.id, Process.name, Process.show_in_domestic_track,
        ).filter(Process.id.in_(process_ids))
    }
    routed_items = [item for item in items if item.id in progress_by_item]
    item_ids = [item.id for item in routed_items]
    last_by_item = _last_reporters_by_item(db, item_ids)
    states = routing_service.passage_states_by_item(db, item_ids)
    rules_by_route = routing_service.runtime_rule_maps(db, {item.route_id for item in routed_items if item.route_id})
    return {
        item.id: _render_progress(
            item, progress_by_item[item.id], process_meta, last_by_item.get(item.id, {}),
            {unit.id for unit in units_by_item.get(item.id, [])}, states[item.id], rules_by_route.get(item.route_id, {}),
        )
        for item in routed_items
    }


def _render_progress(item, rows, process_meta, last_by, active_unit_ids, state, rules) -> list[dict]:
    upstream_by_progress, effective_skipped, effective_passed = routing_service.effective_passage_maps(
        rows, state, active_unit_ids, rules,
    )

    view = []
    for r in rows:
        last = last_by.get(r.step_order) or {}
        process_name, show_in_track = process_meta.get(
            r.process_id, (f"工序{r.process_id}", True)
        )
        upstream_ids = upstream_by_progress[r.id]
        reported = state.reported_by_progress.get(r.id, set()) & active_unit_ids
        skipped = effective_skipped[r.id]
        passed = effective_passed[r.id]
        rule = rules.get(r.process_id)
        outcome_options = []
        if rule and rule["rule_type"] == route_rule_service.RULE_DECISION:
            outcome_options = [
                {"code": option["code"], "label": option["label"]}
                for option in rule["config"]["options"]
            ]
        view.append({
            "progress_id": r.id,
            "step_order": r.step_order,
            "process_id": r.process_id,
            "process_name": process_name,
            "show_in_domestic_track": show_in_track,
            "order_qty": item.order_qty,
            "upstream_qty": len(upstream_ids),
            "completed_qty": len(reported),
            "skipped_qty": len(skipped),
            "passed_qty": len(passed),
            "required_qty": max(0, len(upstream_ids) - len(skipped)),
            "reportable_qty": 0 if item.status == C.ITEM_TERMINATED else len(upstream_ids - reported - skipped),
            "rule_type": rule["rule_type"] if rule else route_rule_service.RULE_REQUIRED,
            "outcome_options": outcome_options,
            "status": r.status,
            "first_reported_at": r.first_reported_at,
            "last_reported_at": r.last_reported_at,
            # 最近一次有效报工是谁、什么时候 —— 车间查进度时最想知道的两件事
            "last_reported_by": last.get("name"),
            "last_report_qty": last.get("qty"),
        })
    return view


def _last_reporters_by_item(db: Session, item_ids: list[int]) -> dict[int, dict[int, dict]]:
    logs = db.query(
        DomesticReportLog.item_id, DomesticReportLog.step_order,
        DomesticReportLog.reported_by_name, DomesticReportLog.report_qty,
    ).filter(DomesticReportLog.item_id.in_(item_ids), DomesticReportLog.revoked == 0).order_by(
        DomesticReportLog.item_id, DomesticReportLog.reported_at, DomesticReportLog.id,
    )
    out = defaultdict(dict)
    for item_id, step_order, name, qty in logs:
        out[item_id][step_order] = {"name": name, "qty": qty}
    return out


def _get_step(db: Session, item_id: int, step_order: int, lock: bool = False):
    """取某道工序进度行。

    lock=True 走锁定读：MySQL 默认 REPEATABLE READ 下，普通 SELECT 读的是事务
    开头建立的快照（鉴权那次查库就已经建好了），拿着行锁也照样读到旧值。
    跨行的守恒校验必须用锁定读，否则上下游同时写会读到过期的邻道数量。
    """
    q = db.query(DomesticItemProgress).filter(
        DomesticItemProgress.item_id == item_id,
        DomesticItemProgress.step_order == step_order,
    )
    if lock:
        q = q.with_for_update()
    return q.first()


def reportable_qty(
    db: Session, progress: DomesticItemProgress, item: DomesticOrderItem, lock: bool = False
) -> int:
    """按具体单件通行事实计算可报数量。"""
    rows_query = db.query(DomesticItemProgress).filter(
        DomesticItemProgress.item_id == item.id,
    ).order_by(DomesticItemProgress.step_order.asc())
    if lock:
        rows_query = rows_query.with_for_update()
    rows = rows_query.all()
    units = routing_service.active_units(db, item)
    state = routing_service.load_passage_state(db, item)
    rules = routing_service.runtime_rule_map(db, item.route_id)
    return len(routing_service.eligible_unit_ids(
        item, progress, rows, state, {unit.id for unit in units}, rules,
    ))


def downstream_completed_qty(db: Session, item_id: int, step_order: int, lock: bool = False) -> int:
    """下一道已完成多少 —— 撤销时不能把本道累计减到低于它。"""
    nxt = _get_step(db, item_id, step_order + 1, lock=lock)
    return nxt.completed_qty if nxt else 0


def recalc_item_status(db: Session, item: DomesticOrderItem) -> None:
    """末道工序数量做齐 = 明细完工。已发货的明细不回退。"""
    if item.status in (C.ITEM_SHIPPED, C.ITEM_TERMINATED):
        return
    db.flush()
    last = (
        db.query(DomesticItemProgress)
        .filter(DomesticItemProgress.item_id == item.id)
        .order_by(DomesticItemProgress.step_order.desc())
        .populate_existing().with_for_update()
        .first()
    )
    state = routing_service.load_passage_state(db, item, lock=True)
    active_ids = {unit.id for unit in routing_service.active_units(db, item, lock=True)}
    # Final reports retain their existing completion meaning. Effective skips also
    # complete production, while shipment eligibility still requires actual reports.
    final_reported = state.reported_by_progress.get(last.id, set()) if last else set()
    rows = db.query(DomesticItemProgress).filter_by(item_id=item.id).order_by(
        DomesticItemProgress.step_order.asc(),
    ).populate_existing().with_for_update().all()
    _upstream, _skipped, passed = routing_service.effective_passage_maps(
        rows, state, active_ids, routing_service.runtime_rule_map(db, item.route_id),
    )
    final_passed = passed.get(last.id, set()) if last else set()
    done = bool(last) and item.order_qty > 0 and (
        len(final_reported & active_ids) >= item.order_qty
        or len(final_passed) >= item.order_qty
    )
    item.status = C.ITEM_DONE if done else C.ITEM_PRODUCING


def sync_progress_statuses(db: Session, item: DomesticOrderItem) -> None:
    """缓存实际工作数量，并以有效通过身份同步各进度状态。"""
    # Include pending report/skip revocations even with autoflush disabled.
    db.flush()
    rows = db.query(DomesticItemProgress).filter(
        DomesticItemProgress.item_id == item.id,
    ).order_by(DomesticItemProgress.step_order.asc()).populate_existing().with_for_update().all()
    state = routing_service.load_passage_state(db, item, lock=True)
    units = routing_service.active_units(db, item, lock=True)
    rules = routing_service.runtime_rule_map(db, item.route_id)
    _upstream, _skipped, passed = routing_service.effective_passage_maps(
        rows, state, {unit.id for unit in units}, rules,
    )
    for row in rows:
        row.completed_qty = len(state.reported_by_progress.get(row.id, set()) & {unit.id for unit in units})
        row.status = 1 if len(passed.get(row.id, set())) >= item.order_qty else 0


def sync_order_status(db: Session, order_id: int) -> None:
    """由明细状态回算订单状态。已终止/待审核/已驳回的订单不受业务动作影响。"""
    # Production sessions disable autoflush: persist the newly computed item
    # status before the scalar aggregate reads it back from the database.
    db.flush()
    order = db.query(DomesticOrder).get(order_id)
    if not order or order.status in (
        C.ORDER_DRAFT, C.ORDER_TERMINATED, C.ORDER_PENDING_REVIEW, C.ORDER_REJECTED,
    ):
        return
    statuses = [
        s for (s,) in db.query(DomesticOrderItem.status)
        .filter(DomesticOrderItem.order_id == order_id).with_for_update().all()
    ]
    if statuses and all(s == C.ITEM_TERMINATED for s in statuses):
        order.status = C.ORDER_TERMINATED
        return
    statuses = [s for s in statuses if s != C.ITEM_TERMINATED]
    if not statuses:
        order.status = C.ORDER_PRODUCING
    elif all(s == C.ITEM_SHIPPED for s in statuses):
        order.status = C.ORDER_SHIPPED
    elif all(s >= C.ITEM_DONE for s in statuses):
        order.status = C.ORDER_DONE
    else:
        order.status = C.ORDER_PRODUCING


def sync_progress_row_status(progress: DomesticItemProgress, order_qty: int) -> None:
    """本道做满下单数量才算这道工序完成。"""
    progress.status = 1 if progress.completed_qty >= order_qty else 0
