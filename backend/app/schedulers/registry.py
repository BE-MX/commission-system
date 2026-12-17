"""APScheduler 任务注册与生命周期管理"""

import asyncio
import logging
import socket
import sys
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Optional

from apscheduler.events import (
    EVENT_JOB_ERROR,
    EVENT_JOB_EXECUTED,
    EVENT_JOB_MAX_INSTANCES,
    EVENT_JOB_MISSED,
    EVENT_JOB_SUBMITTED,
    JobSubmissionEvent,
)
from apscheduler.executors.base import MaxInstancesReachedError
from apscheduler.schedulers.asyncio import AsyncIOScheduler

from app.core.time import beijing_now_aware, utc_now

from app.core.config import get_settings
from app.core.database import SessionLocal

logger = logging.getLogger("commission")

_active_scheduler: Optional[AsyncIOScheduler] = None
_job_runtime: dict[str, dict] = {}
_job_active_run_keys: dict[str, set[str]] = {}
_job_completed_before_submission: dict[str, set[str]] = {}
_job_runtime_lock = threading.Lock()
_job_event_persist_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="job-run-writer")
_job_event_persist_slots = threading.BoundedSemaphore(100)

# 任务 ID 常量,避免散落字符串
JOB_DESIGN_SHOOT_REMINDER = "design_shoot_reminder"
JOB_SHIPPING_DAILY_REPORT = "shipping_daily_report"
JOB_STAGING_SCAN = "staging_scan"
JOB_INSIGHT_INDUSTRY_DAILY = "insight_industry_daily"
JOB_INSIGHT_AI_TOOLS = "insight_ai_tools"
JOB_INSIGHT_INTELLIGENCE = "insight_intelligence_overview"
JOB_STOCK_DAILY_REPORT = "stock_daily_report"
JOB_TRACKING_POLL_ACTIVE = "tracking_poll_active"
JOB_COLOR_SOCIAL_EXTRACT = "color_social_extract"
JOB_COLOR_SALES_AGGREGATE = "color_sales_aggregate"
JOB_WHATSAPP_AUTO_SYNC = "whatsapp_auto_sync"
JOB_WHATSAPP_EVENT_SYNC = "whatsapp_event_sync"
JOB_AFTERSALES_NOTIFICATION_RETRY = "aftersales_notification_retry"
JOB_FESTIVAL_EVENT_MONITOR = "festival_event_monitor"
JOB_FESTIVAL_DAILY_REPORT = "festival_daily_report"
JOB_DESIGN_IMAGE_QUEUE = "design_image_queue"
JOB_CUSTOMER_IMAGE_QUEUE = "customer_image_queue"
JOB_CUSTOMER_IMAGE_CLEANUP = "customer_image_cleanup"
JOB_SALES_PUBLIC_POOL_DAILY = "sales_public_pool_daily"
JOB_RUNTIME_HEARTBEAT_MONITOR = "runtime_heartbeat_monitor"
JOB_OPERATIONS_HISTORY_CLEANUP = "operations_history_cleanup"
JOB_KNOWLEDGE_AI_QUEUE = "knowledge_ai_queue"
JOB_KNOWLEDGE_IMAGE_CLEANUP = "knowledge_image_cleanup"
JOB_KNOWLEDGE_SECTION_BACKFILL = "knowledge_section_backfill"
JOB_AGENT_REPURCHASE_ENQUEUE = "agent_repurchase_enqueue"
JOB_AGENT_LEASE_RECONCILE = "agent_lease_reconcile"
JOB_AGENT_RAW_EVENT_REDACTION = "agent_raw_event_redaction"
JOB_DINGTALK_GMV_DAILY = "dingtalk_gmv_daily"
JOB_BATTLE_POSTERS_NOON = "battle_posters_noon"
JOB_BATTLE_POSTERS_AFTERNOON = "battle_posters_afternoon"
JOB_BATTLE_AWARDS = "battle_awards"
JOB_BATTLE_PK = "battle_pk"
JOB_PERF_SNAPSHOT_DAILY = "perf_snapshot_daily"
JOB_PERF_REPORT_PUSH = "perf_report_push"
JOB_PERF_REPORT_PUSH_RETRY_05 = "perf_report_push_retry_05"
JOB_PERF_REPORT_PUSH_RETRY_15 = "perf_report_push_retry_15"
JOB_WHATSAPP_TRANSLATION_PAIRING_CLEANUP = "whatsapp_translation_pairing_cleanup"
JOB_DOMESTIC_PUBLIC_SEA_DAILY = "domestic_public_sea_daily"
JOB_PCW_DAILY_EVALUATION = "pcw_daily_evaluation"
JOB_CUSTOMER_DELEGATION_ENQUEUE = "customer_delegation_enqueue"
JOB_CUSTOMER_SOURCE_RECONCILE = "customer_source_reconcile"
JOB_OKKI_PRIVATE_CUSTOMER_SYNC = "okki_private_customer_sync"
JOB_OKKI_OUTBOUND_RECONCILE = "okki_outbound_reconcile"
JOB_OKKI_OUTBOUND_DELETE_RECONCILE = "okki_outbound_delete_reconcile"
JOB_PORTAL_AUTH_MAIL = "portal_auth_mail"
JOB_PORTAL_AUTH_CLEANUP = "portal_auth_cleanup"
JOB_PORTAL_NOTIFICATIONS = "portal_notifications"
JOB_PORTAL_DINGTALK = "portal_dingtalk_notices"
JOB_PORTAL_SALES_NOTICES = "portal_sales_notices"
JOB_PORTAL_OUTBOUND = "portal_outbound"
JOB_INVOICE_LINKED_PENDING = "invoice_linked_pending"
JOB_INVOICE_ORDER_PENDING = "invoice_order_pending"


def _console_safe(value: object, encoding: str | None = None) -> str:
    """把服务日志文本转换为当前控制台可编码形式，避免告警监听器二次失败。"""
    target_encoding = encoding or getattr(sys.stdout, "encoding", None) or "utf-8"
    text = str(value)
    try:
        return text.encode(target_encoding, errors="backslashreplace").decode(target_encoding)
    except LookupError:
        return text.encode("utf-8", errors="backslashreplace").decode("utf-8")


def _portal_sales_notices_enabled(settings):
    from app.portal.dingtalk_notice import sales_enabled
    return settings.PORTAL_ENABLED and settings.PORTAL_WRITES_ENABLED and sales_enabled(settings)


def _register_portal_sales_notices(scheduler):
    from app.schedulers.portal_notifications import deliver_portal_sales_notices
    scheduler.add_job(deliver_portal_sales_notices, trigger="interval", seconds=10,
        id=JOB_PORTAL_SALES_NOTICES, replace_existing=True,
        max_instances=1, coalesce=True, misfire_grace_time=30)


def _register_jobs(scheduler: AsyncIOScheduler, *, outbound_mode: str) -> None:
    """注册所有定时任务。新增任务时在此追加。"""
    from app.design.scheduler import check_today_shoot_reminders
    from app.tracking.daily_report_service import generate_daily_reports
    from app.tracking.polling_service import poll_active_shipments
    from app.tracking.staging_service import scan_staging
    from app.insight.scheduler import generate_industry_daily, generate_ai_tools, generate_intelligence_overview
    from app.project_radar.scheduler import scan_job as project_radar_scan_job
    from app.project_radar.scheduler import digest_job as project_radar_digest_job
    from app.project_radar.scheduler import outbox_job as project_radar_outbox_job
    from app.project_radar.scheduler import ingest_retry_job as project_radar_ingest_retry_job
    from app.stock.scheduler import generate_stock_daily_report
    from app.color.social_extract_service import extract_social_colors, aggregate_sales_by_color
    from app.whatsapp.scheduler import sync_whatsapp_accounts_job, sync_whatsapp_events_job
    from app.aftersales.notification_service import process_due_notifications
    from app.aftersales.ai_service import recover_stale_analyses
    from app.festival.notification_service import (
        monitor_festival_and_recover_daily,
        send_daily_report_if_due,
    )
    from app.design_image.worker import process_design_image_queue
    from app.customer_image.worker import (
        process_customer_image_cleanup,
        process_customer_image_queue,
    )
    from app.sales_automation.scheduler import generate_public_pool_daily_batch
    from app.operations.observability import clear_old_job_runs, monitor_runtime_heartbeats
    from app.knowledge.ai_worker import process_queue as process_knowledge_ai_queue
    from app.knowledge.asset_service import cleanup_expired_images
    from app.agent_runtime.orchestration import enqueue_repurchase_job
    from app.agent_runtime.maintenance import redact_expired_raw_events_job
    from app.agent_runtime.worker_service import reconcile_expired_runs_job
    from app.dingtalk.gmv_daily_scheduler import send_gmv_daily_report_job
    from app.battle_report.poster_scheduler import send_battle_posters_job
    from app.whatsapp_translation.pairing_service import prune_unconsumed_pairings
    from app.domestic.customer_service import release_stale_private_customers
    from app.customer.pcw_evaluation_service import run_scheduled_evaluation
    from app.customer.delegation_service import enqueue_waiting_delegations_job
    from app.customer.work_item_source_service import reconcile_sources_job
    from app.schedulers.okki_private_sync import sync_okki_private_customers

    settings = get_settings()
    if settings.OKKI_PRIVATE_CUSTOMER_SYNC_ENABLED:
        scheduler.add_job(sync_okki_private_customers, trigger="interval", minutes=5,
            id=JOB_OKKI_PRIVATE_CUSTOMER_SYNC, replace_existing=True, max_instances=1,
            coalesce=True, misfire_grace_time=300)
    from app.trade.scheduler import refresh_orders_job
    # The job re-reads persistent phase before scanning. Registering it also
    # supports a controlled phase change without relying on a process env flag.
    scheduler.add_job(refresh_orders_job, trigger="interval", seconds=30,
                      id="local_trade_projection", replace_existing=True, max_instances=1, coalesce=True)
    worker_enabled = settings.PORTAL_ENABLED and settings.PORTAL_OUTBOUND_WORKER_ENABLED
    if outbound_mode not in {'legacy', 'outbound-worker-v1'} or (worker_enabled and outbound_mode == 'legacy'):
        raise RuntimeError('Outbound mode must be confirmed before scheduler registration')

    if settings.PORTAL_ENABLED:
        from app.schedulers.portal_auth_cleanup import cleanup_portal_auth_secrets
        scheduler.add_job(cleanup_portal_auth_secrets, trigger="interval", minutes=1,
            id=JOB_PORTAL_AUTH_CLEANUP, replace_existing=True, max_instances=1, coalesce=True)
    # Invitation and activation-code mail for approved access requests; password login never needs it.
    if settings.PORTAL_ENABLED and settings.PORTAL_MAIL_ENABLED:
        from app.schedulers.portal_auth_cleanup import deliver_portal_auth_mail
        scheduler.add_job(deliver_portal_auth_mail, trigger="interval", seconds=5,
            id=JOB_PORTAL_AUTH_MAIL, replace_existing=True, max_instances=1, coalesce=True,
            misfire_grace_time=30)
    if settings.PORTAL_ENABLED and settings.PORTAL_NOTIFICATION_ENABLED:
        from app.schedulers.portal_notifications import deliver_portal_notifications
        scheduler.add_job(deliver_portal_notifications, trigger="interval", seconds=5,
            id=JOB_PORTAL_NOTIFICATIONS, replace_existing=True,
            max_instances=1, coalesce=True, misfire_grace_time=30)
    if _portal_sales_notices_enabled(settings):
        _register_portal_sales_notices(scheduler)
    if settings.PORTAL_ENABLED and settings.PORTAL_DINGTALK_WEBHOOK_URL:
        from app.schedulers.portal_notifications import deliver_portal_dingtalk_notices
        scheduler.add_job(deliver_portal_dingtalk_notices, trigger="interval", seconds=10,
            id=JOB_PORTAL_DINGTALK, replace_existing=True,
            max_instances=1, coalesce=True, misfire_grace_time=30)
    if worker_enabled:
        from app.schedulers.portal_outbound import process_portal_outbound
        scheduler.add_job(process_portal_outbound, trigger="interval", seconds=30,
            id=JOB_PORTAL_OUTBOUND, replace_existing=True, max_instances=1, coalesce=True,
            misfire_grace_time=30)
    if settings.OKKI_CLIENT_ID and settings.OKKI_CLIENT_SECRET:
        from app.invoice.order_sync_queue import start_workers
        start_workers()
        from app.schedulers.invoice_linked import process_pending_ordinary_order_syncs
        scheduler.add_job(process_pending_ordinary_order_syncs, trigger='interval', seconds=15,
            id=JOB_INVOICE_ORDER_PENDING, replace_existing=True, max_instances=1, coalesce=True,
            misfire_grace_time=30)
        from app.schedulers.invoice_linked import process_pending_invoice_syncs
        scheduler.add_job(process_pending_invoice_syncs, trigger='interval', seconds=15,
            id=JOB_INVOICE_LINKED_PENDING, replace_existing=True, max_instances=1, coalesce=True,
            misfire_grace_time=30)
    from app.receipt.scheduler import process_receipts, refresh_receipt_index
    if settings.INVOICE_ORDER_QUERY_RECOVERY_ENABLED:
        from app.schedulers.invoice_query import recover_uncertain_orders
        scheduler.add_job(recover_uncertain_orders, trigger='interval', seconds=60,
            id='invoice_order_query_recovery', replace_existing=True, max_instances=1, coalesce=True)
    scheduler.add_job(process_receipts, trigger="interval", seconds=30,
                      id="receipt_delivery", replace_existing=True, max_instances=1, coalesce=True)
    scheduler.add_job(refresh_receipt_index, trigger="interval", seconds=30,
                      id="receipt_index_refresh", replace_existing=True, max_instances=1, coalesce=True)

    from app.task.scheduler import send_task_briefs_job
    scheduler.add_job(send_task_briefs_job, trigger="cron", hour=8, minute=53, timezone="Asia/Shanghai",
                      id="task_daily_brief", replace_existing=True, max_instances=1, coalesce=True,
                      misfire_grace_time=1800)
    from app.domestic_followup.scheduler import (
        generate_daily_insights_job, generate_weekly_insights_job, maintenance_job, resume_insights_job,
        send_daily_digest_job, send_urgent_job,
    )
    scheduler.add_job(send_daily_digest_job, trigger="cron", day_of_week="mon-sat", hour=9, minute=0,
                      timezone="Asia/Shanghai", id="domestic_followup_daily", replace_existing=True,
                      max_instances=1, coalesce=True, misfire_grace_time=1800)
    scheduler.add_job(generate_weekly_insights_job, trigger="cron", day_of_week="mon", hour=7, minute=30,
                      timezone="Asia/Shanghai", id="domestic_followup_insight_weekly", replace_existing=True,
                      max_instances=1, coalesce=True, misfire_grace_time=1800)
    scheduler.add_job(generate_daily_insights_job, trigger="cron", day_of_week="tue-sun", hour=7, minute=30,
                      timezone="Asia/Shanghai", id="domestic_followup_insight_daily", replace_existing=True,
                      max_instances=1, coalesce=True, misfire_grace_time=1800)
    scheduler.add_job(resume_insights_job, trigger="interval", minutes=1,
                      id="domestic_followup_insight_resume", replace_existing=True, max_instances=1, coalesce=True)
    for minute in (5, 15):  # 09:00 钉钉抖动时当天汇总不丢；发件箱唯一键保证不重复
        scheduler.add_job(send_daily_digest_job, trigger="cron", day_of_week="mon-sat", hour=9, minute=minute,
                          timezone="Asia/Shanghai", id=f"domestic_followup_daily_retry_{minute:02d}",
                          replace_existing=True, max_instances=1, coalesce=True, misfire_grace_time=600)
    scheduler.add_job(send_urgent_job, trigger="interval", seconds=60, id="domestic_followup_urgent",
                      replace_existing=True, max_instances=1, coalesce=True)
    scheduler.add_job(maintenance_job, trigger="cron", hour=2, minute=10, timezone="Asia/Shanghai",
                      id="domestic_followup_maintenance", replace_existing=True, max_instances=1,
                      coalesce=True, misfire_grace_time=3600)
    if settings.ANNOUNCEMENT_WORKER_ENABLED:
        from app.announcement.scheduler import dispatch_announcements, generate_announcement_weekly
        scheduler.add_job(dispatch_announcements, 'interval', seconds=10, id='announcement_dispatch',
                          max_instances=1, coalesce=True, misfire_grace_time=60)
        scheduler.add_job(generate_announcement_weekly, 'interval', minutes=1, id='announcement_weekly',
                          max_instances=1, coalesce=True, misfire_grace_time=120)

    from app.invoice_shipping.print_queue import expire_unconfirmed, expire_center_labels
    scheduler.add_job(expire_center_labels, trigger="interval", minutes=1,
                      id="print_center_test_timeout", replace_existing=True, max_instances=1, coalesce=True)
    if getattr(settings, "FEDEX_DECLARATION_ENABLED", False):
        from app.invoice_shipping.declaration_poll import poll_receipts
        scheduler.add_job(poll_receipts, trigger="interval", minutes=1, id="invoice_declaration_receipts",
                          replace_existing=True, max_instances=1, coalesce=True)

    if not settings.SHIPPING_SANDBOX:
        scheduler.add_job(expire_unconfirmed, trigger="interval", minutes=1,
                          id="invoice_shipping_print_timeout", replace_existing=True, max_instances=1, coalesce=True)

    async def _scan_staging_job():
        with SessionLocal() as db:
            await scan_staging(db)

    async def _poll_active_job():
        with SessionLocal() as db:
            await poll_active_shipments(db)

    async def _aftersales_notification_retry_job():
        with SessionLocal() as db:
            recover_stale_analyses(db)
            db.commit()
            await process_due_notifications(db)

    def _knowledge_image_cleanup_job():
        with SessionLocal() as db:
            cleanup_expired_images(db)

    def _knowledge_section_backfill_job():
        from app.knowledge import sections as knowledge_sections
        knowledge_sections.backfill_missing_published_sections()

    def _whatsapp_translation_pairing_cleanup_job():
        with SessionLocal() as db:
            prune_unconsumed_pairings(db)
            from app.whatsapp_translation.reply_memory import purge_expired_inquiries
            purge_expired_inquiries(db)

    def _domestic_public_sea_daily_job():
        with SessionLocal() as db:
            release_stale_private_customers(db)

    scheduler.add_job(
        check_today_shoot_reminders,
        trigger="cron", hour=8, minute=30,
        id=JOB_DESIGN_SHOOT_REMINDER, replace_existing=True,
    )
    scheduler.add_job(
        generate_daily_reports,
        trigger="cron", hour=8, minute=30,
        id=JOB_SHIPPING_DAILY_REPORT, replace_existing=True,
    )
    scheduler.add_job(
        _scan_staging_job,
        trigger="interval", minutes=2,
        id=JOB_STAGING_SCAN, replace_existing=True,
    )
    scheduler.add_job(
        _poll_active_job,
        trigger="interval", hours=3,
        id=JOB_TRACKING_POLL_ACTIVE, replace_existing=True,
    )
    scheduler.add_job(
        _aftersales_notification_retry_job,
        trigger="interval", minutes=1,
        id=JOB_AFTERSALES_NOTIFICATION_RETRY, replace_existing=True,
        max_instances=1, coalesce=True,
    )
    scheduler.add_job(
        monitor_festival_and_recover_daily,
        trigger="interval", minutes=1,
        id=JOB_FESTIVAL_EVENT_MONITOR, replace_existing=True,
        max_instances=1, coalesce=True, misfire_grace_time=60,
    )
    scheduler.add_job(
        send_daily_report_if_due,
        trigger="cron", hour=17, minute=0,
        id=JOB_FESTIVAL_DAILY_REPORT, replace_existing=True,
        max_instances=1, coalesce=True, misfire_grace_time=3600,
    )
    scheduler.add_job(
        process_design_image_queue,
        trigger="interval",
        seconds=settings.DESIGN_IMAGE_WORKER_INTERVAL_SECONDS,
        id=JOB_DESIGN_IMAGE_QUEUE,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        process_knowledge_ai_queue,
        trigger="interval",
        seconds=settings.KNOWLEDGE_AI_WORKER_INTERVAL_SECONDS,
        id=JOB_KNOWLEDGE_AI_QUEUE,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        _knowledge_image_cleanup_job,
        trigger="cron",
        hour=3,
        minute=45,
        id=JOB_KNOWLEDGE_IMAGE_CLEANUP,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    scheduler.add_job(
        _knowledge_section_backfill_job,
        trigger="cron",
        hour=3,
        minute=40,
        timezone="Asia/Shanghai",
        id=JOB_KNOWLEDGE_SECTION_BACKFILL,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    scheduler.add_job(
        _domestic_public_sea_daily_job,
        trigger="cron", hour=0, minute=10, timezone="Asia/Shanghai",
        id=JOB_DOMESTIC_PUBLIC_SEA_DAILY, replace_existing=True,
        max_instances=1, coalesce=True, misfire_grace_time=3600,
    )
    if settings.PCW_EVALUATION_ENABLED:
        scheduler.add_job(reconcile_sources_job, trigger="interval", minutes=5,
            id=JOB_CUSTOMER_SOURCE_RECONCILE, replace_existing=True, max_instances=1, coalesce=True,
            misfire_grace_time=300)
        scheduler.add_job(
            run_scheduled_evaluation,
            trigger="cron",
            hour=settings.PCW_EVALUATION_HOUR,
            minute=0,
            timezone="Asia/Shanghai",
            id=JOB_PCW_DAILY_EVALUATION,
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
        )
    if settings.AGENT_RUNTIME_ENABLED:
        scheduler.add_job(enqueue_waiting_delegations_job, trigger="interval", minutes=5,
            id=JOB_CUSTOMER_DELEGATION_ENQUEUE, replace_existing=True, max_instances=1, coalesce=True,
            misfire_grace_time=300)
    scheduler.add_job(
        process_customer_image_queue,
        trigger="interval",
        seconds=settings.DESIGN_IMAGE_WORKER_INTERVAL_SECONDS,
        id=JOB_CUSTOMER_IMAGE_QUEUE,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
    scheduler.add_job(
        process_customer_image_cleanup,
        trigger="cron",
        hour=3,
        minute=30,
        id=JOB_CUSTOMER_IMAGE_CLEANUP,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    scheduler.add_job(
        generate_industry_daily,
        trigger="cron", hour=8, minute=30,
        id=JOB_INSIGHT_INDUSTRY_DAILY, replace_existing=True,
    )
    scheduler.add_job(
        generate_ai_tools,
        trigger="cron", hour=8, minute=35,
        id=JOB_INSIGHT_AI_TOOLS, replace_existing=True,
    )
    scheduler.add_job(
        generate_intelligence_overview,
        trigger="cron", hour=8, minute=40,
        id=JOB_INSIGHT_INTELLIGENCE, replace_existing=True,
    )
    if settings.PROJECT_RADAR_ENABLED:
        scheduler.add_job(project_radar_scan_job, trigger="interval", minutes=1,
                          id="project_radar_scan", replace_existing=True, max_instances=1,
                          coalesce=True, misfire_grace_time=3600)
        scheduler.add_job(project_radar_digest_job, trigger="interval", minutes=1,
                          id="project_radar_digest", replace_existing=True, max_instances=1,
                          coalesce=True, misfire_grace_time=600)
        scheduler.add_job(project_radar_outbox_job, trigger="interval", seconds=10,
                          id="project_radar_outbox", replace_existing=True, max_instances=1,
                          coalesce=True, misfire_grace_time=60)
        scheduler.add_job(project_radar_ingest_retry_job, trigger="interval", minutes=5,
                          id="project_radar_ingest_retry", replace_existing=True, max_instances=1,
                          coalesce=True, misfire_grace_time=300)
    scheduler.add_job(
        generate_stock_daily_report,
        trigger="cron", hour=8, minute=30,
        id=JOB_STOCK_DAILY_REPORT, replace_existing=True,
    )
    scheduler.add_job(
        send_gmv_daily_report_job,
        trigger="cron", hour=8, minute="0,5,15,30",
        id=JOB_DINGTALK_GMV_DAILY, replace_existing=True,
        max_instances=1, coalesce=True, misfire_grace_time=3600,
    )

    # Two independent slots; retries only touch definitively failed/pending images.
    scheduler.add_job(send_battle_posters_job, trigger="cron", hour=13, minute="0,5,15",
                      timezone="Asia/Shanghai", id=JOB_BATTLE_POSTERS_NOON, replace_existing=True,
                      max_instances=1, coalesce=True, misfire_grace_time=60)
    scheduler.add_job(send_battle_posters_job, trigger="cron", hour=17, minute="1,6,16",
                      timezone="Asia/Shanghai", id=JOB_BATTLE_POSTERS_AFTERNOON, replace_existing=True,
                      max_instances=1, coalesce=True, misfire_grace_time=60)
    # Let the top-of-hour order sync commit before the annual poster reads its snapshot.
    scheduler.add_job(send_battle_posters_job, trigger="cron", day_of_week="mon-fri", hour="9,16", minute="0,5,15",
                      second=30, kwargs={"award_kind": "annual_repurchase"},
                      timezone="Asia/Shanghai", id=JOB_BATTLE_AWARDS, replace_existing=True,
                      max_instances=1, coalesce=True, misfire_grace_time=60)
    scheduler.add_job(send_battle_posters_job, trigger="cron", day_of_week="mon-fri", hour="9,16", minute="1,6,16",
                      kwargs={"award_kind": "new_sign_pk"},
                      timezone="Asia/Shanghai", id=JOB_BATTLE_PK, replace_existing=True,
                      max_instances=1, coalesce=True, misfire_grace_time=60)

    # ── 绩效目标管理：每日快照 + 每月 1/10/20 报告推送（09:00 主发，09:05/09:15 补发重试）──
    from app.perf_goal.jobs import perf_report_push_job, perf_snapshot_daily_job
    scheduler.add_job(perf_snapshot_daily_job, trigger="cron", hour=6, minute=30,
                      timezone="Asia/Shanghai", id=JOB_PERF_SNAPSHOT_DAILY, replace_existing=True,
                      max_instances=1, coalesce=True, misfire_grace_time=3600)
    scheduler.add_job(perf_report_push_job, trigger="cron", day="1,10,20", hour=9, minute=0,
                      timezone="Asia/Shanghai", id=JOB_PERF_REPORT_PUSH, replace_existing=True,
                      max_instances=1, coalesce=True, misfire_grace_time=300)
    scheduler.add_job(perf_report_push_job, trigger="cron", day="1,10,20", hour=9, minute=5,
                      timezone="Asia/Shanghai", id=JOB_PERF_REPORT_PUSH_RETRY_05, replace_existing=True,
                      max_instances=1, coalesce=True, misfire_grace_time=300)
    scheduler.add_job(perf_report_push_job, trigger="cron", day="1,10,20", hour=9, minute=15,
                      timezone="Asia/Shanghai", id=JOB_PERF_REPORT_PUSH_RETRY_15, replace_existing=True,
                      max_instances=1, coalesce=True, misfire_grace_time=300)

    # ── 色彩趋势 ──────────────────────────────────────────
    # 注意：这两个管线是纯同步（HTTP + OpenCV），注册为同步函数让
    # AsyncIOScheduler 放线程池执行，不许写成 async def（会阻塞事件循环，B-1/S3）
    def _color_social_extract_job():
        with SessionLocal() as db:
            extract_social_colors(db)

    def _color_sales_aggregate_job():
        with SessionLocal() as db:
            from app.trade.service import formal_projection_enabled
            if formal_projection_enabled(db):
                from app.color.local_sales_service import refresh_sales_history
                return refresh_sales_history(db)
            return aggregate_sales_by_color(db)

    scheduler.add_job(
        _color_social_extract_job,
        trigger="cron", hour=8, minute=0,
        id=JOB_COLOR_SOCIAL_EXTRACT, replace_existing=True,
    )
    scheduler.add_job(
        _color_sales_aggregate_job,
        trigger="cron", day_of_week="*", hour=6, minute=0,
        id=JOB_COLOR_SALES_AGGREGATE, replace_existing=True,
    )
    from app.schedulers.alibaba_feed import worker_job as feed_worker_job
    scheduler.add_job(feed_worker_job, trigger="interval", seconds=15,
        id="alibaba_feed_worker", replace_existing=True, max_instances=1, coalesce=True)
    if settings.PUBLIC_REACTIVATION_ENABLED:
        from app.schedulers.public_reactivation import overdue_job as public_reactivation_overdue_job
        scheduler.add_job(public_reactivation_overdue_job, trigger="cron", hour=6, minute=50,
            timezone="Asia/Shanghai", id="public_reactivation_overdue", replace_existing=True,
            max_instances=1, coalesce=True)
    if settings.CLIENT_DESK_ENABLED:
        from app.schedulers.client_desk import candidates_job, worker_job, report_job
        scheduler.add_job(candidates_job, trigger="cron", hour=6, minute=30,
            timezone="Asia/Shanghai", id="client_desk_candidates", replace_existing=True,
            max_instances=1, coalesce=True)
        scheduler.add_job(worker_job, trigger="interval", minutes=1,
            id="client_desk_worker", replace_existing=True, max_instances=1, coalesce=True)
        unlinked_tm = settings.CLIENT_DESK_UNLINKED_ENABLED and settings.CLIENT_DESK_UNLINKED_TM_ENABLED
        unlinked_wa = settings.CLIENT_DESK_UNLINKED_ENABLED and settings.CLIENT_DESK_UNLINKED_WA_ENABLED
        if unlinked_tm or unlinked_wa:
            from app.schedulers.client_desk import (
                unlinked_scan_job, unlinked_wa_scan_job, unlinked_worker_job, unlinked_weekly_job,
            )
            if unlinked_tm:
                scheduler.add_job(unlinked_scan_job, trigger="cron", hour=6, minute=45,
                    timezone="Asia/Shanghai", id="client_desk_unlinked_scan", replace_existing=True,
                    max_instances=1, coalesce=True)
            if unlinked_wa:
                # WhatsApp chats arrive all day; scan hourly in working hours within the daily quota.
                scheduler.add_job(unlinked_wa_scan_job, trigger="cron", hour="7-22", minute=15,
                    timezone="Asia/Shanghai", id="client_desk_unlinked_wa_scan", replace_existing=True,
                    max_instances=1, coalesce=True)
            scheduler.add_job(unlinked_worker_job, trigger="interval", minutes=2,
                id="client_desk_unlinked_worker", replace_existing=True, max_instances=1, coalesce=True)
            if settings.CLIENT_DESK_UNLINKED_WEEKLY_REPORT_ENABLED:
                scheduler.add_job(unlinked_weekly_job, trigger="cron", day_of_week="mon", hour=8, minute=25,
                    timezone="Asia/Shanghai", id="client_desk_unlinked_weekly", replace_existing=True,
                    max_instances=1, coalesce=True)
        if settings.CLIENT_DESK_REPORT_ENABLED:
            scheduler.add_job(report_job, trigger="cron", hour=8, minute=40,
                timezone="Asia/Shanghai", id="client_desk_report", replace_existing=True,
                max_instances=1, coalesce=True)
    if settings.WHATSAPP_AUTO_SYNC_ENABLED:
        scheduler.add_job(
            sync_whatsapp_events_job,
            trigger="interval", seconds=settings.WHATSAPP_EVENT_SYNC_INTERVAL_SECONDS,
            id=JOB_WHATSAPP_EVENT_SYNC, replace_existing=True, max_instances=1, coalesce=True,
        )
        scheduler.add_job(
            sync_whatsapp_accounts_job,
            trigger="interval", minutes=settings.WHATSAPP_AUTO_SYNC_INTERVAL_MINUTES,
            id=JOB_WHATSAPP_AUTO_SYNC, replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
    if settings.SALES_PUBLIC_POOL_AUTO_BATCH_ENABLED:
        scheduler.add_job(
            generate_public_pool_daily_batch,
            trigger="cron",
            hour=settings.SALES_PUBLIC_POOL_BATCH_HOUR,
            minute=settings.SALES_PUBLIC_POOL_BATCH_MINUTE,
            id=JOB_SALES_PUBLIC_POOL_DAILY,
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=3600,
        )
    if settings.AGENT_RUNTIME_REPURCHASE_ENABLED:
        scheduler.add_job(
            enqueue_repurchase_job,
            trigger="interval",
            minutes=10,
            id=JOB_AGENT_REPURCHASE_ENQUEUE,
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=300,
        )
    if settings.AGENT_RUNTIME_ENABLED:
        scheduler.add_job(
            reconcile_expired_runs_job,
            trigger="interval",
            minutes=1,
            id=JOB_AGENT_LEASE_RECONCILE,
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=60,
        )
    from app.schedulers.waybill_photos import cleanup_waybill_photos
    scheduler.add_job(cleanup_waybill_photos, trigger="interval", hours=1,
                      id="waybill_photo_cleanup", replace_existing=True, max_instances=1, coalesce=True)
    from app.schedulers.domestic_adjustment_vouchers import cleanup_domestic_adjustment_vouchers
    scheduler.add_job(cleanup_domestic_adjustment_vouchers, trigger="interval", hours=1,
                      id="domestic_adjustment_voucher_cleanup", replace_existing=True, max_instances=1, coalesce=True)
    scheduler.add_job(
        redact_expired_raw_events_job,
        trigger="cron",
        hour=3,
        minute=50,
        id=JOB_AGENT_RAW_EVENT_REDACTION,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    scheduler.add_job(
        monitor_runtime_heartbeats,
        trigger="interval",
        seconds=settings.OPERATIONS_HEARTBEAT_INTERVAL_SECONDS,
        id=JOB_RUNTIME_HEARTBEAT_MONITOR,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=60,
    )
    scheduler.add_job(
        clear_old_job_runs,
        trigger="cron",
        hour=3,
        minute=45,
        id=JOB_OPERATIONS_HISTORY_CLEANUP,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )
    scheduler.add_job(
        _whatsapp_translation_pairing_cleanup_job,
        trigger="cron",
        hour=3,
        minute=15,
        id=JOB_WHATSAPP_TRANSLATION_PAIRING_CLEANUP,
        replace_existing=True,
        max_instances=1,
        coalesce=True,
        misfire_grace_time=3600,
    )

    def _okki_outbound_delete_reconcile_job():
        from app.shipping_inspection.outbound_reconcile_service import reconcile_deleted_outbounds
        with SessionLocal() as db:
            reconcile_deleted_outbounds(db)

    # Deletion sync is independent of the automatic-creation switch.
    if settings.OKKI_CLIENT_ID and settings.OKKI_CLIENT_SECRET:
        scheduler.add_job(
            _okki_outbound_delete_reconcile_job,
            trigger="interval", minutes=15, id=JOB_OKKI_OUTBOUND_DELETE_RECONCILE,
            replace_existing=True, max_instances=1, coalesce=True, misfire_grace_time=300,
        )

    # ── OKKI 出库单自动生成：对账补入队 ─────────────────────
    # 同步钩子是主路径，本 job 只补「首推成功但任务行缺失」的缝隙（入队异常等）
    def _okki_outbound_reconcile_job():
        from app.invoice.outbound_mode import reconcile_legacy
        return reconcile_legacy(SessionLocal)

    if settings.OKKI_OUTBOUND_AUTO_ENABLED and not worker_enabled and outbound_mode == 'legacy':
        scheduler.add_job(
            _okki_outbound_reconcile_job,
            trigger="interval", minutes=30,
            id=JOB_OKKI_OUTBOUND_RECONCILE,
            replace_existing=True,
            max_instances=1,
            coalesce=True,
            misfire_grace_time=300,
        )


def _make_job_event_listener(loop: asyncio.AbstractEventLoop):
    """job 失败/错过执行 → 日志 + service.log + 钉钉群告警（B-1）。

    listener 可能在执行器线程回调，钉钉发送（async）用 run_coroutine_threadsafe
    排回主事件循环——直接调用只会得到一个从未 await 的 coroutine（静默失败）。
    """

    def _on_job_event(event):
        if getattr(event, "exception", None):
            detail = getattr(event, "traceback", "") or ""
            msg = f"定时任务失败: {event.job_id}\n{event.exception}"
            logger.error("%s\n%s", msg, detail)
            print(_console_safe(f"{msg}\n{detail}"), flush=True)  # NSSM service.log 只认 print
        else:
            msg = f"定时任务错过执行(missed): {event.job_id}"
            logger.error(msg)
            print(_console_safe(msg), flush=True)
        try:
            from app.dingtalk.webhook import get_webhook_sender

            coro = get_webhook_sender().send_markdown("定时任务告警", msg)
            asyncio.run_coroutine_threadsafe(coro, loop)
        except Exception:
            logger.exception("job alert dingtalk notify failed")
            print("job alert dingtalk notify failed", flush=True)

    return _on_job_event


def _persist_job_event_background(event) -> None:
    try:
        from app.operations.observability import record_job_event

        record_job_event(event, triggered_by=getattr(event, "triggered_by", None))
    except Exception as exc:
        job_id = getattr(event, "job_id", "unknown")
        logger.error("job run listener failed job=%s (%s)", job_id, type(exc).__name__)
        print(f"job run listener failed job={job_id} ({type(exc).__name__})", flush=True)
    finally:
        _job_event_persist_slots.release()


def _queue_job_event_persistence(event) -> None:
    if not _job_event_persist_slots.acquire(blocking=False):
        logger.error("job run persistence queue full job=%s", getattr(event, "job_id", "unknown"))
        print(f"job run persistence queue full job={getattr(event, 'job_id', 'unknown')}", flush=True)
        return
    _job_event_persist_executor.submit(_persist_job_event_background, event)


def _record_job_event(event) -> None:
    """Record in-memory facts immediately and persist via a bounded writer queue."""
    job_id = getattr(event, "job_id", None)
    if not job_id:
        return
    _queue_job_event_persistence(event)

    now = utc_now().isoformat()
    with _job_runtime_lock:
        state = _job_runtime.setdefault(job_id, {"running_instances": 0})
        if event.code == EVENT_JOB_SUBMITTED:
            run_times = list(getattr(event, "scheduled_run_times", []) or [now])
            active_keys = _job_active_run_keys.setdefault(job_id, set())
            completed_early = _job_completed_before_submission.setdefault(job_id, set())
            for run_time in run_times:
                run_key = str(run_time)
                if run_key in completed_early:
                    completed_early.discard(run_key)
                else:
                    active_keys.add(run_key)
            state["last_started_at"] = now
            if active_keys:
                state["last_status"] = "running"
            state["running_instances"] = len(active_keys)
            return

        if event.code in (EVENT_JOB_EXECUTED, EVENT_JOB_ERROR):
            run_key = str(getattr(event, "scheduled_run_time", now))
            active_keys = _job_active_run_keys.setdefault(job_id, set())
            if run_key in active_keys:
                active_keys.discard(run_key)
            else:
                completed_early = _job_completed_before_submission.setdefault(job_id, set())
                completed_early.add(run_key)
                if len(completed_early) > 100:
                    completed_early.pop()
            state["running_instances"] = len(active_keys)
            state["last_finished_at"] = now
            state["last_status"] = "failed" if event.code == EVENT_JOB_ERROR else "success"
            exception = getattr(event, "exception", None)
            state["last_error"] = (
                f"任务执行失败（{type(exception).__name__}）" if exception else None
            )
            return

        if event.code == EVENT_JOB_MISSED:
            # Executor emits one MISSED event for each scheduled run time submitted.
            run_key = str(getattr(event, "scheduled_run_time", now))
            active_keys = _job_active_run_keys.setdefault(job_id, set())
            if run_key in active_keys:
                active_keys.discard(run_key)
            elif active_keys:
                active_keys.pop()
            state["running_instances"] = len(active_keys)
            state["last_finished_at"] = now
            state["last_status"] = "missed"
            state["last_error"] = "任务错过计划执行时间"
            return

        if event.code == EVENT_JOB_MAX_INSTANCES:
            state["last_finished_at"] = now
            state["last_status"] = "skipped"
            state["last_error"] = "达到任务最大并发数，未提交执行"


def get_active_scheduler() -> Optional[AsyncIOScheduler]:
    """Return the scheduler owned by this process, if it is enabled and running."""
    return _active_scheduler


def get_job_runtime_snapshot() -> dict[str, dict]:
    """Return a copy so API serialization never races with scheduler callbacks."""
    with _job_runtime_lock:
        return {job_id: dict(state) for job_id, state in _job_runtime.items()}


def submit_job_now(scheduler: AsyncIOScheduler, job_id: str, triggered_by: str = "operator") -> None:
    """Submit once on the scheduler event-loop thread without changing its trigger."""
    result: Future[None] = Future()

    def _submit() -> None:
        if result.cancelled():
            return
        try:
            job = scheduler.get_job(job_id)
            if job is None:
                raise ValueError("任务不存在")
            run_time = beijing_now_aware()
            jobstore_alias = getattr(job, "_jobstore_alias", "default")
            executor = scheduler._lookup_executor(job.executor)
            try:
                executor.submit_job(job, [run_time])
            except MaxInstancesReachedError as exc:
                skipped_event = JobSubmissionEvent(
                    EVENT_JOB_MAX_INSTANCES, job.id, jobstore_alias, [run_time],
                )
                skipped_event.triggered_by = triggered_by[:80]
                scheduler._dispatch_event(skipped_event)
                raise ValueError("任务已达到最大并发数，本次没有提交执行") from exc
            submitted_event = JobSubmissionEvent(
                EVENT_JOB_SUBMITTED, job.id, jobstore_alias, [run_time],
            )
            submitted_event.triggered_by = triggered_by[:80]
            scheduler._dispatch_event(submitted_event)
            if not result.cancelled():
                result.set_result(None)
        except Exception as exc:
            if not result.cancelled():
                result.set_exception(exc)

    event_loop = getattr(scheduler, "_eventloop", None)
    try:
        running_loop = asyncio.get_running_loop()
    except RuntimeError:
        running_loop = None
    if event_loop and event_loop.is_running() and running_loop is not event_loop:
        event_loop.call_soon_threadsafe(_submit)
        try:
            result.result(timeout=5)
        except TimeoutError as exc:
            result.cancel()
            raise ValueError("任务提交超时，请检查调度器状态") from exc
    else:
        _submit()
        result.result()


def _apply_persisted_job_policies(scheduler: AsyncIOScheduler) -> None:
    """Reapply pause policies after process restarts; failure must not stop startup."""
    try:
        from app.operations.db_models import SchedulerJobPolicy

        with SessionLocal() as db:
            policies = {
                row.job_id: bool(row.paused)
                for row in db.query(SchedulerJobPolicy).filter(
                    SchedulerJobPolicy.instance_id == socket.gethostname(),
                ).all()
            }
        # The former combined award job's pause also covered PK. Preserve it
        # until operations explicitly sets a policy for the newly split job.
        if JOB_BATTLE_PK not in policies and policies.get(JOB_BATTLE_AWARDS):
            policies[JOB_BATTLE_PK] = True
        paused_ids = {job_id for job_id, paused in policies.items() if paused}
        for job_id in paused_ids:
            if scheduler.get_job(job_id):
                scheduler.pause_job(job_id)
    except Exception as exc:
        logger.warning("scheduler policies unavailable (%s)", type(exc).__name__)
        print(f"scheduler policies unavailable ({type(exc).__name__})", flush=True)


def start_scheduler(*, outbound_mode: str | None = None) -> Optional[AsyncIOScheduler]:
    """启动全站任务，或门户写入实例上独立的业务员个人通知任务。"""
    settings = get_settings()
    if outbound_mode is None:
        from app.bootstrap.portal_outbound import initialize_portal_outbound
        outbound_mode = initialize_portal_outbound()
    worker_enabled = settings.PORTAL_ENABLED and settings.PORTAL_OUTBOUND_WORKER_ENABLED
    if outbound_mode not in {'legacy', 'outbound-worker-v1'} or (worker_enabled and outbound_mode == 'legacy'):
        raise RuntimeError('Outbound mode must be confirmed before scheduler startup')
    portal_only = not settings.SCHEDULER_ENABLED
    if portal_only and not _portal_sales_notices_enabled(settings):
        logger.info("APScheduler disabled (SCHEDULER_ENABLED=false)")
        return None

    scheduler = AsyncIOScheduler(timezone=settings.SCHEDULER_TIMEZONE)
    if portal_only:
        # This instance does not own global scheduling, job policies or run audits.
        _register_portal_sales_notices(scheduler)
        scheduler.start()
        logger.info("Portal personal notice scheduler started")
        return scheduler
    global _active_scheduler, _job_runtime, _job_active_run_keys, _job_completed_before_submission
    with _job_runtime_lock:
        _job_runtime = {}
        _job_active_run_keys = {}
        _job_completed_before_submission = {}
    _register_jobs(scheduler, outbound_mode=outbound_mode)
    try:
        from app.operations.observability import recover_stale_job_runs

        recover_stale_job_runs()
    except Exception as exc:
        logger.error("stale job run recovery unavailable (%s)", type(exc).__name__)
    _apply_persisted_job_policies(scheduler)
    scheduler.add_listener(
        _make_job_event_listener(asyncio.get_event_loop()),
        EVENT_JOB_ERROR | EVENT_JOB_MISSED,
    )
    scheduler.add_listener(
        _record_job_event,
        EVENT_JOB_SUBMITTED | EVENT_JOB_EXECUTED | EVENT_JOB_ERROR | EVENT_JOB_MISSED
        | EVENT_JOB_MAX_INSTANCES,
    )
    try:
        scheduler.start()
        _active_scheduler = scheduler
        job_ids = [job.id for job in scheduler.get_jobs()]
        logger.info(
            "APScheduler started (timezone=%s, %d jobs): %s",
            settings.SCHEDULER_TIMEZONE, len(job_ids), ", ".join(job_ids),
        )
        return scheduler
    except BaseException:
        # Cleanup must not depend on diagnostic logging or a writable stdout.
        try:
            if scheduler.running:
                scheduler.shutdown(wait=False)
        finally:
            if _active_scheduler is scheduler:
                _active_scheduler = None
        raise


def shutdown_scheduler(scheduler: Optional[AsyncIOScheduler]) -> None:
    """关闭 APScheduler。None 时直接跳过。"""
    if scheduler is None:
        return
    global _active_scheduler
    scheduler.shutdown(wait=False)
    from app.invoice.order_sync_queue import shutdown_workers
    shutdown_workers()
    if _active_scheduler is scheduler:
        _active_scheduler = None
    logger.info("APScheduler shutdown")
