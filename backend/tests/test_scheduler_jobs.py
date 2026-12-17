"""定时任务 smoke tests

每个 job 测试只验证"能跑完且对的下游被调用",不验证业务正确性。
目的:挡每天 08:30 静默失败 / refactor 把 import 撞坏 / SessionLocal 没注入。

约定:
  - `SessionLocal` 在每个 job 模块顶层 import,monkeypatch 必须 patch 模块导入点
    (e.g., `app.design.scheduler.SessionLocal`),不是 `app.core.database.SessionLocal`
  - insight / stock job 用 `except Exception: logger.exception(...)` 吞异常,
    smoke test 靠 mock call count 判断,不靠 raise
  - stock job 走 `anyio.to_thread.run_sync`,inner sync 在线程跑,
    monkeypatch 进程级生效 OK
"""

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy.orm import sessionmaker


def test_scheduler_failure_console_message_is_gbk_safe(monkeypatch, capsys):
    from app.schedulers import registry

    class Event:
        job_id = "festival_daily_report"
        exception = RuntimeError("screenshot failed")
        traceback = "traceback detail"

    class Sender:
        async def send_markdown(self, *_args, **_kwargs):
            return None

    monkeypatch.setattr(
        "app.dingtalk.webhook.get_webhook_sender", lambda: Sender())

    def close_coroutine(coro, _loop):
        coro.close()

    monkeypatch.setattr(registry.asyncio, "run_coroutine_threadsafe", close_coroutine)
    listener = registry._make_job_event_listener(object())
    listener(Event())

    output = capsys.readouterr().out
    output.encode("gbk")
    assert "定时任务失败" in output


def test_console_safe_escapes_characters_missing_from_gbk():
    from app.schedulers import registry

    output = registry._console_safe("⚠️ 截图失败", encoding="gbk")

    output.encode("gbk")
    assert "截图失败" in output
    assert "\\u26a0" in output


# ── 共用 fixture ────────────────────────────────────

@pytest.fixture
def session_factory(engine):
    """返回绑定到 in-memory engine 的 sessionmaker,可作 SessionLocal 替身"""
    return sessionmaker(bind=engine, expire_on_commit=False)


# ── 注册测试 ─────────────────────────────────────────

def test_okki_private_sync_registration(monkeypatch):
    from apscheduler.schedulers.asyncio import AsyncIOScheduler
    from apscheduler.util import iscoroutinefunction_partial
    from app.schedulers import registry

    settings = registry.get_settings()
    monkeypatch.setattr(settings, "OKKI_PRIVATE_CUSTOMER_SYNC_ENABLED", False)
    disabled_scheduler = AsyncIOScheduler()
    registry._register_jobs(disabled_scheduler, outbound_mode="legacy")
    assert disabled_scheduler.get_job(registry.JOB_OKKI_PRIVATE_CUSTOMER_SYNC) is None
    monkeypatch.setattr(settings, "OKKI_PRIVATE_CUSTOMER_SYNC_ENABLED", True)
    scheduler = AsyncIOScheduler()
    registry._register_jobs(scheduler, outbound_mode="legacy")
    job = scheduler.get_job(registry.JOB_OKKI_PRIVATE_CUSTOMER_SYNC)
    assert job.trigger.interval.total_seconds() == 300
    assert job.max_instances == 1
    assert job.coalesce is True
    assert job.misfire_grace_time == 300
    assert not iscoroutinefunction_partial(job.func)


def test_okki_private_sync_calls_service_and_reports_counts(monkeypatch, capsys):
    from app.schedulers import okki_private_sync

    counts = {"created": 2, "updated": 1, "conflicts": 3}
    service = MagicMock(return_value=counts)
    factory = object()
    monkeypatch.setattr(okki_private_sync, "SessionLocal", factory)
    monkeypatch.setattr(okki_private_sync, "sync_private_customers", service)
    assert okki_private_sync.sync_okki_private_customers() == counts
    service.assert_called_once_with(factory)
    assert "'conflicts': 3" in capsys.readouterr().out


def test_okki_private_sync_propagates_failure(monkeypatch):
    from app.schedulers import okki_private_sync

    monkeypatch.setattr(okki_private_sync, "sync_private_customers", MagicMock(side_effect=RuntimeError("sync failed")))
    with pytest.raises(RuntimeError, match="sync failed"):
        okki_private_sync.sync_okki_private_customers()


class TestSchedulerRegistration:
    @pytest.mark.parametrize("sandbox", [True, False])
    def test_only_production_schedules_label_receipt_timeout(self, monkeypatch, sandbox):
        from apscheduler.schedulers.asyncio import AsyncIOScheduler
        from app.core.config import get_settings
        from app.invoice_shipping.print_queue import expire_unconfirmed
        from app.schedulers.registry import _register_jobs

        monkeypatch.setattr(get_settings(), "SHIPPING_SANDBOX", sandbox)
        scheduler = AsyncIOScheduler()
        _register_jobs(scheduler, outbound_mode="legacy")
        from app.invoice_shipping.print_queue import expire_center_labels
        center = scheduler.get_job("print_center_test_timeout")
        assert center.func is expire_center_labels and center.trigger.interval.total_seconds() == 60
        timeout = scheduler.get_job("invoice_shipping_print_timeout")
        assert scheduler.get_job("invoice_shipping_print") is None
        if sandbox:
            assert timeout is None
        else:
            assert timeout.func is expire_unconfirmed
            assert timeout.trigger.interval.total_seconds() == 60

    def test_domestic_public_sea_runs_daily_at_beijing_0010(self):
        from datetime import timedelta, timezone
        from apscheduler.schedulers.asyncio import AsyncIOScheduler
        from app.schedulers.registry import _register_jobs, JOB_DOMESTIC_PUBLIC_SEA_DAILY

        scheduler = AsyncIOScheduler(timezone="UTC")
        _register_jobs(scheduler, outbound_mode="legacy")
        trigger = scheduler.get_job(JOB_DOMESTIC_PUBLIC_SEA_DAILY).trigger
        before_midnight = datetime(2026, 12, 2, 15, 59, tzinfo=timezone.utc)
        first = trigger.get_next_fire_time(None, before_midnight)
        assert first == datetime(2026, 12, 2, 16, 10, tzinfo=timezone.utc)
        assert trigger.get_next_fire_time(first, first) == first + timedelta(days=1)

    def test_runtime_heartbeat_monitor_uses_scheduler_worker(self):
        from apscheduler.schedulers.asyncio import AsyncIOScheduler
        from apscheduler.util import iscoroutinefunction_partial
        from app.schedulers.registry import _register_jobs, JOB_RUNTIME_HEARTBEAT_MONITOR

        scheduler = AsyncIOScheduler()
        _register_jobs(scheduler, outbound_mode="legacy")
        # AsyncIOExecutor runs synchronous jobs in its worker pool.
        assert not iscoroutinefunction_partial(scheduler.get_job(JOB_RUNTIME_HEARTBEAT_MONITOR).func)

    async def test_start_scheduler_registers_jobs(self, monkeypatch):
        """start_scheduler 应注册全部固定 job 且 id 命名约定一致"""
        from app.core.config import get_settings

        # 强制开启 scheduler
        real_settings = get_settings()
        monkeypatch.setattr(real_settings, "SHIPPING_SANDBOX", True)
        monkeypatch.setattr(real_settings, "SCHEDULER_ENABLED", True)
        monkeypatch.setattr(real_settings, "SCHEDULER_TIMEZONE", "Asia/Shanghai")
        monkeypatch.setattr(real_settings, "WHATSAPP_AUTO_SYNC_ENABLED", True)
        monkeypatch.setattr(real_settings, "OKKI_CLIENT_ID", "test-only")
        monkeypatch.setattr(real_settings, "OKKI_CLIENT_SECRET", "test-only")

        from app.schedulers.registry import start_scheduler, shutdown_scheduler
        recovery = MagicMock()
        policies = MagicMock()
        monkeypatch.setattr("app.operations.observability.recover_stale_job_runs", recovery)
        monkeypatch.setattr("app.schedulers.registry._apply_persisted_job_policies", policies)
        scheduler = start_scheduler(outbound_mode="legacy")
        try:
            assert scheduler is not None
            recovery.assert_called_once()
            policies.assert_called_once_with(scheduler)
            ids = {j.id for j in scheduler.get_jobs()}
            assert ids == {
                "print_center_test_timeout",
                "design_shoot_reminder",
                "shipping_daily_report",
                "staging_scan",
                "tracking_poll_active",
                "insight_industry_daily",
                "insight_ai_tools",
                "insight_intelligence_overview",
                "stock_daily_report",
                "color_social_extract",
                "color_sales_aggregate",
                "whatsapp_auto_sync",
                "whatsapp_event_sync",
                "aftersales_notification_retry",
                "festival_event_monitor",
                "festival_daily_report",
                "design_image_queue",
                "customer_image_queue",
                "customer_image_cleanup",
                "knowledge_ai_queue",
                "knowledge_image_cleanup",
                "knowledge_section_backfill",
                "runtime_heartbeat_monitor",
                "operations_history_cleanup",
                "agent_raw_event_redaction",
                "dingtalk_gmv_daily",
                "battle_posters_noon",
                "battle_posters_afternoon",
                "battle_awards",
                "battle_pk",
                "perf_snapshot_daily",
                "perf_report_push",
                "perf_report_push_retry_05",
                "perf_report_push_retry_15",
                "announcement_dispatch",
                "announcement_weekly",
                "task_daily_brief",
                "domestic_followup_daily",
                "domestic_followup_daily_retry_05",
                "domestic_followup_daily_retry_15",
                "domestic_followup_urgent",
                "domestic_followup_maintenance",
                "local_trade_projection",
                "whatsapp_translation_pairing_cleanup",
                "domestic_public_sea_daily",
                "okki_outbound_reconcile",
                "receipt_delivery",
                "receipt_index_refresh",
                "invoice_order_query_recovery",
                "okki_outbound_delete_reconcile",
                "invoice_linked_pending",
                "invoice_order_pending",
                "alibaba_feed_worker",
                "domestic_followup_insight_weekly",
                "domestic_followup_insight_daily",
                "domestic_followup_insight_resume",
                "waybill_photo_cleanup",
                "domestic_adjustment_voucher_cleanup",
            }
            backfill_job = scheduler.get_job("knowledge_section_backfill")
            assert backfill_job.max_instances == 1
            assert backfill_job.coalesce is True
            assert backfill_job.misfire_grace_time == 3600
            backfill_fields = {field.name: str(field) for field in backfill_job.trigger.fields}
            assert backfill_fields["hour"] == "3"
            assert backfill_fields["minute"] == "40"
            whatsapp_events = scheduler.get_job('whatsapp_event_sync')
            linked_queue = scheduler.get_job('invoice_linked_pending')
            ordinary_queue = scheduler.get_job('invoice_order_pending')
            assert ordinary_queue.trigger.interval.total_seconds() == 15
            assert ordinary_queue.max_instances == 1 and ordinary_queue.coalesce is True
            assert linked_queue.trigger.interval.total_seconds() == 15
            assert linked_queue.max_instances == 1 and linked_queue.coalesce is True
            assert whatsapp_events.trigger.interval.total_seconds() == real_settings.WHATSAPP_EVENT_SYNC_INTERVAL_SECONDS
            assert whatsapp_events.max_instances == 1 and whatsapp_events.coalesce is True
            task_brief = scheduler.get_job("task_daily_brief")
            task_brief_fields = {field.name: str(field) for field in task_brief.trigger.fields}
            assert task_brief_fields["hour"] == "8"
            assert task_brief_fields["minute"] == "53"
            assert task_brief.max_instances == 1
            design_image = scheduler.get_job("design_image_queue")
            assert design_image.max_instances == 1
            assert design_image.coalesce is True
            assert str(design_image.trigger).startswith("interval[")
            customer_image = scheduler.get_job("customer_image_queue")
            assert customer_image.max_instances == 1
            assert customer_image.coalesce is True
            assert str(customer_image.trigger).startswith("interval[")
            customer_cleanup = scheduler.get_job("customer_image_cleanup")
            assert customer_cleanup.max_instances == 1
            assert customer_cleanup.coalesce is True
            cleanup_fields = {field.name: str(field) for field in customer_cleanup.trigger.fields}
            pairing_cleanup = scheduler.get_job("whatsapp_translation_pairing_cleanup")
            assert pairing_cleanup.max_instances == 1
            assert pairing_cleanup.coalesce is True
            pairing_cleanup_fields = {
                field.name: str(field) for field in pairing_cleanup.trigger.fields
            }
            assert pairing_cleanup_fields["hour"] == "3"
            assert pairing_cleanup_fields["minute"] == "15"
            assert cleanup_fields["hour"] == "3"
            assert cleanup_fields["minute"] == "30"
            agent_cleanup = scheduler.get_job("agent_raw_event_redaction")
            agent_cleanup_fields = {field.name: str(field) for field in agent_cleanup.trigger.fields}
            assert agent_cleanup_fields["hour"] == "3"
            assert agent_cleanup_fields["minute"] == "50"
            daily = scheduler.get_job("festival_daily_report")
            daily_fields = {field.name: str(field) for field in daily.trigger.fields}
            assert daily_fields["hour"] == "17"
            assert daily_fields["minute"] == "0"
            assert daily.kwargs == {}
            festival_monitor = scheduler.get_job("festival_event_monitor")
            assert festival_monitor.misfire_grace_time == 60
            gmv_daily = scheduler.get_job("dingtalk_gmv_daily")
            gmv_daily_fields = {field.name: str(field) for field in gmv_daily.trigger.fields}
            assert gmv_daily_fields["hour"] == "8"
            assert gmv_daily_fields["minute"] == "0,5,15,30"
            assert gmv_daily.max_instances == 1
            awards = scheduler.get_job('battle_awards')
            award_fields = {field.name: str(field) for field in awards.trigger.fields}
            assert award_fields['hour'] == '9,16' and award_fields['minute'] == '0,5,15'
            assert award_fields['day_of_week'] == 'mon-fri'
            assert str(awards.trigger.timezone) == 'Asia/Shanghai'
            assert awards.max_instances == 1 and awards.misfire_grace_time == 60
            assert awards.kwargs == {'award_kind': 'annual_repurchase'}
            pk = scheduler.get_job('battle_pk')
            pk_fields = {field.name: str(field) for field in pk.trigger.fields}
            assert pk_fields['hour'] == '9,16' and pk_fields['minute'] == '1,6,16'
            assert pk_fields['day_of_week'] == 'mon-fri'
            assert str(pk.trigger.timezone) == 'Asia/Shanghai'
            assert pk.max_instances == 1 and pk.misfire_grace_time == 60
            assert pk.kwargs == {'award_kind': 'new_sign_pk'}
            assert pk.id != awards.id  # Per-job concurrency limits cannot skip the other award.
            for job_id, hour, minutes in [('battle_posters_noon', '13', '0,5,15'), ('battle_posters_afternoon', '17', '1,6,16')]:
                poster = scheduler.get_job(job_id)
                fields = {field.name: str(field) for field in poster.trigger.fields}
                assert fields['hour'] == hour and fields['minute'] == minutes
                assert str(poster.trigger.timezone) == 'Asia/Shanghai'
                assert poster.max_instances == 1
            snapshot = scheduler.get_job('perf_snapshot_daily')
            snapshot_fields = {field.name: str(field) for field in snapshot.trigger.fields}
            assert snapshot_fields['hour'] == '6' and snapshot_fields['minute'] == '30'
            assert str(snapshot.trigger.timezone) == 'Asia/Shanghai'
            assert snapshot.max_instances == 1 and snapshot.coalesce is True
            for job_id, minute in [('perf_report_push', '0'), ('perf_report_push_retry_05', '5'),
                                   ('perf_report_push_retry_15', '15')]:
                push = scheduler.get_job(job_id)
                fields = {field.name: str(field) for field in push.trigger.fields}
                assert fields['day'] == '1,10,20' and fields['hour'] == '9' and fields['minute'] == minute
                assert str(push.trigger.timezone) == 'Asia/Shanghai'
                assert push.max_instances == 1 and push.coalesce is True
        finally:
            shutdown_scheduler(scheduler)

    async def test_start_scheduler_disabled_returns_none(self, monkeypatch):
        from app.core.config import get_settings
        real_settings = get_settings()
        monkeypatch.setattr(real_settings, "SCHEDULER_ENABLED", False)

        from app.schedulers.registry import start_scheduler
        assert start_scheduler(outbound_mode="legacy") is None


def test_battle_award_cron_starts_after_order_sync():
    from apscheduler.schedulers.asyncio import AsyncIOScheduler

    from app.schedulers.registry import _register_jobs

    scheduler = AsyncIOScheduler(timezone="Asia/Shanghai")
    _register_jobs(scheduler, outbound_mode="legacy")
    awards = scheduler.get_job("battle_awards").trigger
    pk = scheduler.get_job("battle_pk").trigger
    for hour in (9, 16):
        start = datetime.fromisoformat(f"2026-11-17T{hour:02d}:00:00+08:00")
        previous = None
        now = start
        for minute in (0, 5, 15):
            fire = awards.get_next_fire_time(previous, now)
            assert fire == start.replace(minute=minute, second=30)
            previous = now = fire
        assert pk.get_next_fire_time(None, start) == start.replace(minute=1)


# ── 单 job smoke tests ───────────────────────────────

class TestDingtalkGmvDaily:
    @staticmethod
    def _session_factory():
        class SessionContext:
            def __enter__(self):
                return object()

            def __exit__(self, *_args):
                return None

        return SessionContext()

    async def test_job_calls_daily_report_service(self, monkeypatch):
        from app.dingtalk import gmv_daily_scheduler

        monkeypatch.setattr(gmv_daily_scheduler, "SessionLocal", self._session_factory)
        sender = AsyncMock(return_value={"status": "completed", "deliveries": []})
        monkeypatch.setattr(gmv_daily_scheduler, "send_daily_report", sender)

        await gmv_daily_scheduler.send_gmv_daily_report_job()

        sender.assert_awaited_once()

    async def test_job_marks_partial_delivery_as_failed(self, monkeypatch):
        from app.dingtalk import gmv_daily_scheduler

        monkeypatch.setattr(gmv_daily_scheduler, "SessionLocal", self._session_factory)
        monkeypatch.setattr(gmv_daily_scheduler, "send_daily_report", AsyncMock(return_value={
            "status": "partial_failure",
            "deliveries": [{"recipient": "队长甲", "status": "failed"}],
        }))

        with pytest.raises(RuntimeError, match="1 个接收人"):
            await gmv_daily_scheduler.send_gmv_daily_report_job()


class TestDesignShootReminder:
    async def test_empty_db_skips_silently(self, session_factory, monkeypatch):
        """空 DB 应直接返回,不应调钉钉"""
        monkeypatch.setattr("app.design.scheduler.SessionLocal", session_factory)

        # 即使没人调钉钉,defensive 也 patch 一下以防 import 链断
        mock_notifier = MagicMock(send_to_users=AsyncMock())
        monkeypatch.setattr("app.dingtalk.work_notify.get_work_notifier",
                            lambda: mock_notifier)

        from app.design.scheduler import check_today_shoot_reminders
        await check_today_shoot_reminders()

        mock_notifier.send_to_users.assert_not_called()

    @staticmethod
    def _seed_scheduled_task(session, *, designer_dingtalk_id):
        """预填充：一条今天开始的已排期任务 + 被指派设计师。

        request 不留任何字典 code(避免 dict 表依赖)、salesperson_id 指向
        不存在的 ArkUser(申请人无钉钉)、无 design_staff 角色成员——
        收件人只可能来自被指派设计师本人。
        """
        from datetime import date, timedelta
        from app.design.models import (
            DesignDesigner, DesignScheduleRequest, DesignScheduleTask,
        )

        today = date.today()
        designer = DesignDesigner(name="测试设计师", dingtalk_id=designer_dingtalk_id)
        session.add(designer)
        session.flush()

        req = DesignScheduleRequest(
            request_no="DSR-TEST-0001",
            customer_name="客户X",
            salesperson_id=99999,   # 不存在的 ArkUser → 申请人拿不到钉钉ID
            salesperson_name="业务员X",
            shoot_type="",
            expect_start_date=today - timedelta(days=8),
            expect_end_date=today - timedelta(days=8),
            status="scheduled",
        )
        session.add(req)
        session.flush()

        task = DesignScheduleTask(
            request_id=req.id,
            task_no="DST-TEST-0001",
            designer_id=designer.id,
            status="scheduled",
            plan_start_date=today,
            plan_end_date=today,
            plan_start_period="am",
            plan_end_period="pm",
        )
        session.add(task)
        session.commit()
        return today

    async def test_scheduled_task_pushes_to_assigned_designer(
        self, session_factory, monkeypatch,
    ):
        """回归(2026-07-14 李辉漏推)：已排期任务必须直达被指派设计师本人,
        且提醒内容用任务计划日期而非预约单过时的期望日期"""
        from datetime import timedelta

        session = session_factory()
        today = self._seed_scheduled_task(session, designer_dingtalk_id="dd_designer_001")
        session.close()

        monkeypatch.setattr("app.design.scheduler.SessionLocal", session_factory)
        mock_notifier = MagicMock(send_to_users=AsyncMock())
        monkeypatch.setattr("app.dingtalk.work_notify.get_work_notifier",
                            lambda: mock_notifier)

        from app.design.scheduler import check_today_shoot_reminders
        await check_today_shoot_reminders()

        mock_notifier.send_to_users.assert_called_once()
        kwargs = mock_notifier.send_to_users.call_args.kwargs
        assert "dd_designer_001" in kwargs["user_ids"]

        md = kwargs["markdown_text"]
        assert str(today) in md                            # 任务计划日期
        assert str(today - timedelta(days=8)) not in md    # 不再是过时的期望日期
        assert "设计师：测试设计师" in md

    async def test_designer_without_dingtalk_no_recipient_skips(
        self, session_factory, monkeypatch,
    ):
        """设计师未绑定钉钉且无其他收件人时,跳过发送(不炸、不空发)"""
        session = session_factory()
        self._seed_scheduled_task(session, designer_dingtalk_id=None)
        session.close()

        monkeypatch.setattr("app.design.scheduler.SessionLocal", session_factory)
        mock_notifier = MagicMock(send_to_users=AsyncMock())
        monkeypatch.setattr("app.dingtalk.work_notify.get_work_notifier",
                            lambda: mock_notifier)

        from app.design.scheduler import check_today_shoot_reminders
        await check_today_shoot_reminders()

        mock_notifier.send_to_users.assert_not_called()

    async def test_pending_request_still_uses_expect_date(
        self, session_factory, monkeypatch,
    ):
        """待确认预约单(无排期任务)仍按期望日期提醒,推给申请人"""
        from datetime import date
        from app.auth.models import ArkUser
        from app.design.models import DesignScheduleRequest

        today = date.today()
        session = session_factory()
        applicant = ArkUser(
            username="tester_sp", password_hash="x", real_name="业务员X",
            dingtalk_id="dd_applicant_001",
        )
        session.add(applicant)
        session.flush()
        session.add(DesignScheduleRequest(
            request_no="DSR-TEST-0002",
            customer_name="客户Y",
            salesperson_id=applicant.id,
            salesperson_name="业务员X",
            shoot_type="",
            expect_start_date=today,
            expect_end_date=today,
            status="pending_design",
        ))
        session.commit()
        session.close()

        monkeypatch.setattr("app.design.scheduler.SessionLocal", session_factory)
        mock_notifier = MagicMock(send_to_users=AsyncMock())
        monkeypatch.setattr("app.dingtalk.work_notify.get_work_notifier",
                            lambda: mock_notifier)

        from app.design.scheduler import check_today_shoot_reminders
        await check_today_shoot_reminders()

        mock_notifier.send_to_users.assert_called_once()
        kwargs = mock_notifier.send_to_users.call_args.kwargs
        assert kwargs["user_ids"] == ["dd_applicant_001"]
        assert str(today) in kwargs["markdown_text"]
        assert "今日有预约待处理" in kwargs["markdown_text"]


class TestShippingDailyReport:
    async def test_empty_db_returns_zero_counts(self, session_factory, monkeypatch):
        """空 DB:无运单 → 无用户 → 早期返回 total=0"""
        monkeypatch.setattr("app.tracking.daily_report_service.SessionLocal",
                            session_factory)

        from app.tracking.daily_report_service import generate_daily_reports
        result = await generate_daily_reports()

        assert result == {"total": 0, "generated": 0, "pushed": 0}


class TestStagingScan:
    async def test_empty_staging_processes_zero(self, db):
        """暂存表空时 scan_staging 应安全跳过"""
        from app.tracking.staging_service import scan_staging
        stats = await scan_staging(db)

        assert stats["processed"] == 0
        assert stats["success"] == 0
        assert stats["duplicate"] == 0
        assert stats["error"] == 0


class TestTrackingPollActive:
    async def test_empty_db_returns_zero_counts(self, db):
        """无活跃运单时 poll_active_shipments 应安全返回零计数"""
        from app.tracking.polling_service import poll_active_shipments
        stats = await poll_active_shipments(db)

        assert stats == {"total": 0, "ok": 0, "error": 0, "skipped": 0}


class TestInsightIndustryDaily:
    async def test_invokes_underlying_generate_function(self, session_factory, monkeypatch):
        """scheduler wrapper 应调 generate_industry_daily_report;失败时吞异常不抛"""
        monkeypatch.setattr("app.insight.scheduler.SessionLocal", session_factory)

        fake_report = MagicMock(id=42, report_date="2026-05-17")
        mock_generate = MagicMock(return_value=fake_report)
        # patch service facade(scheduler 通过 facade 调)
        monkeypatch.setattr("app.insight.service.generate_industry_daily_report",
                            mock_generate)

        from app.insight.scheduler import generate_industry_daily
        generate_industry_daily()

        mock_generate.assert_called_once()

    async def test_swallows_exception(self, session_factory, monkeypatch):
        """generate_report 抛错时不应让 APScheduler 看到异常"""
        monkeypatch.setattr("app.insight.scheduler.SessionLocal", session_factory)
        monkeypatch.setattr("app.insight.service.generate_industry_daily_report",
                            MagicMock(side_effect=RuntimeError("AI provider down")))

        from app.insight.scheduler import generate_industry_daily
        generate_industry_daily()  # 不应 raise


class TestInsightAiTools:
    async def test_invokes_underlying_generate_function(self, session_factory, monkeypatch):
        monkeypatch.setattr("app.insight.scheduler.SessionLocal", session_factory)

        fake_report = MagicMock(id=99, report_date="2026-05-17")
        mock_generate = MagicMock(return_value=fake_report)
        monkeypatch.setattr("app.insight.service.generate_ai_tools_report",
                            mock_generate)

        from app.insight.scheduler import generate_ai_tools
        generate_ai_tools()

        mock_generate.assert_called_once()


class TestStockDailyReport:
    async def test_invokes_sync_generator_in_thread(self, session_factory, monkeypatch):
        """async wrapper → anyio.to_thread → generate_stock_daily_report_sync"""
        monkeypatch.setattr("app.stock.scheduler.SessionLocal", session_factory)

        mock_sync = MagicMock(return_value=None)
        monkeypatch.setattr("app.stock.scheduler.generate_stock_daily_report_sync",
                            mock_sync)

        from app.stock.scheduler import generate_stock_daily_report
        await generate_stock_daily_report()

        mock_sync.assert_called_once()
        # 验证关键 kwargs:push_dingtalk=True(prod 行为)
        _, kwargs = mock_sync.call_args
        assert kwargs.get("push_dingtalk") is True
