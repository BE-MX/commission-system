"""公海激活工作台定时任务：每日把超期未打卡的轮次挂牌延误。"""

import logging

from app.core.database import SessionLocal

logger = logging.getLogger("commission.public_reactivation")


def overdue_job():
    from app.public_reactivation.service import mark_overdue

    with SessionLocal() as db:
        try:
            changed = mark_overdue(db)
            db.commit()
            print(f"[PUBLIC_REACTIVATION] overdue marked={changed}", flush=True)
        except Exception as exc:
            db.rollback()
            logger.warning("Public reactivation overdue scan failed: %s", type(exc).__name__)
            print(f"[PUBLIC_REACTIVATION] overdue scan failed: {type(exc).__name__}", flush=True)
