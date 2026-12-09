"""月度战报周期规则、三类角色分层内容、共享钉钉工作通知、AI 成功/降级、投递状态机、台账 API 与补发。"""
from collections import Counter
from datetime import date, datetime

import httpx
import pytest

from app.auth.models import ArkRole, ArkUserRole
from app.core.config import get_settings
from app.dingtalk.client import DingTalkError
from app.perf_goal import jobs, report_ai, snapshots
from app.perf_goal.delivery import deliver_report
from app.perf_goal.report_notice import ReportNotice
from app.perf_goal.models import PerfGoal, PerfReport, PerfReportDelivery
from tests.perf_goal.conftest import TODAY, become

FORBIDDEN_JARGON = ("USD", "pp", "delta_pp", "new_sign", "repeat_customers", "repeat_amount", "外推")


class FakeSender:
    """替代 WebhookSender：记录调用，可按需抛错。"""

    calls = []
    error = None

    def __init__(self, *args, **kwargs):
        pass

    async def send_markdown(self, title, text, at_mobiles=None, is_at_all=False):
        type(self).calls.append({"title": title, "at_mobiles": at_mobiles, "text": text})
        if type(self).error is not None:
            raise type(self).error
        return {"errcode": 0}


class _SessionCtx:
    def __init__(self, session):
        self._session = session

    def __enter__(self):
        return self._session

    def __exit__(self, *args):
        return False


def _seed_jan_monthly_targets(perf):
    """给 2026 年 1 月补齐月度新签与 GMV 目标，便于验证月度目标/完成百分比展示。"""
    s = perf
    rows = [
        (s.users[1].id, "gmv", "2000"),
        (s.users[1].id, "new_sign", "4"),
        (s.users[2].id, "gmv", "1000"),
        (s.users[2].id, "new_sign", "2"),
        (s.users[3].id, "gmv", "4000"),
        (s.users[3].id, "new_sign", "5"),
    ]
    for user_id, metric, value in rows:
        s.db.add(PerfGoal(
            period_id=s.period.id, user_id=user_id, metric=metric,
            granularity="month", quarter=1, month=1,
            target_value=value, updated_by=s.users[0].id, updated_at=TODAY,
        ))
    s.db.commit()


@pytest.fixture(autouse=True)
def _isolate_dingtalk_settings(monkeypatch):
    """隔离本地 backend/.env 中的真实钉钉凭据，避免测试受环境影响或触发外网请求。"""
    settings = get_settings()
    monkeypatch.setattr(settings, "DINGTALK_APP_KEY", "")
    monkeypatch.setattr(settings, "DINGTALK_APP_SECRET", "")
    monkeypatch.setattr(settings, "DINGTALK_AGENT_ID", "")


@pytest.fixture
def pushed(perf, monkeypatch, shared_worknotice):
    _seed_jan_monthly_targets(perf)
    FakeSender.calls = []
    FakeSender.error = None
    monkeypatch.setattr("app.dingtalk.webhook.WebhookSender", FakeSender)
    for index, user in enumerate(perf.users):
        user.dingtalk_id = f"dt-u{index}"
    perf.db.commit()

    def _chat_raises(*args, **kwargs):
        raise ValueError("Preset 'perf_report_analyst' 不存在")

    monkeypatch.setattr("app.perf_goal.report_ai.chat", _chat_raises)
    monkeypatch.setattr("app.perf_goal.jobs.SessionLocal", lambda: _SessionCtx(perf.db))
    monkeypatch.setattr("app.perf_goal.jobs.beijing_today", lambda: date(2026, 2, 1))
    return perf


@pytest.fixture
def shared_worknotice(monkeypatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "DINGTALK_APP_KEY", "test-key")
    monkeypatch.setattr(settings, "DINGTALK_APP_SECRET", "test-secret")
    monkeypatch.setattr(settings, "DINGTALK_AGENT_ID", "123")

    class Client:
        def __init__(self):
            self.calls = []
            self.outcome = {"task_id": 42}

        async def get_access_token(self):
            return "test-token"

        async def post(self, endpoint, *, json_data):
            self.calls.append((endpoint, json_data))
            if isinstance(self.outcome, Exception):
                raise self.outcome
            return self.outcome

    client = Client()
    monkeypatch.setattr("app.perf_goal.delivery.prepare_notice", lambda db, report: ReportNotice(
        "@test-image", f"https://leshine.cloud/invoice/perf-goals/reports/{report.id}/board", "隔离测试摘要"))
    monkeypatch.setattr("app.dingtalk.work_notify.get_dingtalk_client", lambda: client)
    return client


def test_new_slot_uses_shared_worknotice_without_sending_previous_slot(pushed, shared_worknotice):
    s = pushed
    prior = PerfReport(slot=date(2026, 1, 20), scope="person", user_id=s.users[1].id,
                       status="generated", content_md="历史报告")
    s.db.add(prior)
    s.db.flush()
    prior_delivery = PerfReportDelivery(report_id=prior.id, channel="webhook_at",
                                        destination="historical", status="failed", attempts=3)
    s.db.add(prior_delivery)
    for i, user in enumerate(s.users):
        user.dingtalk_id = f"dt-u{i}"
    s.db.commit()

    jobs.perf_report_push_job()
    assert not FakeSender.calls
    notified = Counter()
    for endpoint, payload in shared_worknotice.calls:
        assert endpoint == "topapi/message/corpconversation/asyncsend_v2"
        assert str(payload["agent_id"]) == "123"
        assert payload["msg"]["msgtype"] == "oa"
        assert payload["msg"]["oa"]["body"]["image"] == "@test-image"
        assert payload["msg"]["oa"]["message_url"].startswith("https://leshine.cloud/invoice/perf-goals/reports/")
        assert "2026-02-01" in payload["msg"]["oa"]["body"]["title"]
        notified[payload["userid_list"]] += 1
    # 队长只收一份含个人+战队的 leader 报告，不再重复发 person 报告
    assert notified == {"dt-u0": 1, "dt-u1": 1, "dt-u2": 1, "dt-u3": 1}
    current = s.db.query(PerfReportDelivery).filter(PerfReportDelivery.id != prior_delivery.id).all()
    assert len(current) == 4
    assert {(row.channel, row.status, row.attempts) for row in current} == {("worknotice", "sent", 1)}
    assert (prior_delivery.channel, prior_delivery.destination, prior_delivery.status,
            prior_delivery.attempts) == ("webhook_at", "historical", "failed", 3)
    assert s.client.get(f"{s.url}/config").json()["data"]["worknotice_enabled"] is True

    jobs.perf_report_push_job()
    assert len(shared_worknotice.calls) == 4 and not FakeSender.calls


@pytest.mark.parametrize(("outcome", "expected", "attempts"), [
    (DingTalkError(60011, "access denied"), "failed", 2),
    (DingTalkError(130101, "系统繁忙"), "uncertain", 1),
    (httpx.ConnectError("isolated"), "failed", 2),
    (httpx.ReadTimeout("isolated"), "uncertain", 1),
    ({}, "uncertain", 1),
])
def test_shared_worknotice_preserves_retry_safety(pushed, shared_worknotice, outcome, expected, attempts):
    s = pushed
    shared_worknotice.outcome = outcome
    report = PerfReport(slot=date(2026, 2, 1), scope="person", user_id=s.users[1].id,
                        status="generated", content_md="测试报告")
    s.db.add(report)
    s.db.commit()

    deliver_report(s.db, report, "测试")
    row = deliver_report(s.db, report, "测试")
    assert (row.channel, row.status, row.attempts) == ("worknotice", expected, attempts)
    assert len(shared_worknotice.calls) == attempts and not FakeSender.calls


def test_company_report_includes_active_hr_and_deduplicates_overlapping_roles(pushed):
    s = pushed
    supervisor, hr_only, inactive, deleted = (s.users[i] for i in (0, 4, 5, 2))
    hr = ArkRole(name="hr", label="人资行政")
    s.db.add(hr)
    s.db.flush()
    for user in (supervisor, hr_only, inactive, deleted):
        s.db.add(ArkUserRole(user_id=user.id, role_id=hr.id))
    inactive.is_active = False
    deleted.deleted_at = datetime(2026, 1, 31)
    s.db.commit()

    slot = date(2026, 2, 1)
    jobs.run_push(s.db, s.period, slot)

    reports = s.db.query(PerfReport).filter_by(slot=slot, scope="company").all()
    assert Counter(report.user_id for report in reports) == {supervisor.id: 1, hr_only.id: 1}
    assert all("公司整体" in report.content_md for report in reports)


def test_report_period_for_slot_rules():
    # 10 号、20 号统计当月
    p10 = snapshots.report_period_for_slot(date(2026, 1, 10))
    assert (p10["year"], p10["quarter"], p10["month"]) == (2026, 1, 1)
    assert p10["as_of"] == date(2026, 1, 10) and p10["is_full_month"] is False
    p20 = snapshots.report_period_for_slot(date(2026, 1, 20))
    assert (p20["year"], p20["quarter"], p20["month"]) == (2026, 1, 1)
    assert p20["as_of"] == date(2026, 1, 20) and p20["is_full_month"] is False
    # 1 号统计前一个月全月（含跨年与闰年 2 月）
    p1 = snapshots.report_period_for_slot(date(2026, 2, 1))
    assert (p1["year"], p1["quarter"], p1["month"]) == (2026, 1, 1)
    assert p1["start"] == date(2026, 1, 1) and p1["end"] == date(2026, 1, 31)
    assert p1["as_of"] == date(2026, 1, 31) and p1["is_full_month"] is True
    p_jan1 = snapshots.report_period_for_slot(date(2027, 1, 1))
    assert (p_jan1["year"], p_jan1["quarter"], p_jan1["month"]) == (2026, 4, 12)
    assert p_jan1["as_of"] == date(2026, 12, 31) and p_jan1["is_full_month"] is True
    p_leap = snapshots.report_period_for_slot(date(2028, 3, 1))
    assert (p_leap["year"], p_leap["month"], p_leap["as_of"]) == (2028, 2, date(2028, 2, 29))


def test_run_push_monthly_tiered_content_and_idempotency(pushed):
    s = pushed
    # 2026-02-01 推送 → 统计 2026 年 1 月全月（不含 2/3 月订单）
    stats_ = jobs.run_push(s.db, s.period, date(2026, 2, 1))
    # 1 个非队长业务员（代晴玉）+ 2 个队长（毕晓珍、尹德魁）+ 1 个管理层 = 4 份报告
    assert stats_["reports"] == 4 and stats_["generated"] == 4
    assert stats_["sent"] == 4 and stats_["failed"] == 0
    assert stats_["degraded"] == 0

    reports = s.db.query(PerfReport).filter_by(slot=date(2026, 2, 1)).all()
    assert {r.scope for r in reports} == {"person", "leader", "company"}

    # 1. 业务员报告（代晴玉：1月仅订单1003=新签1/2 50%，GMV 800/1000 80%，复购0；不含3月订单1004）
    person = next(r for r in reports if r.scope == "person" and r.user_id == s.users[2].id)
    assert person.status == "generated" and person.content_json["degraded"] is True
    md_p = person.content_md
    assert "2026年1月（全月汇总）" in md_p
    assert "#### 一、1月目标完成情况" in md_p
    assert "新签客户" in md_p and "1个" in md_p and "2个" in md_p and "50%" in md_p
    assert "GMV" in md_p and "800美元" in md_p and "1,000美元" in md_p and "80%" in md_p
    assert "复购客户" in md_p and "复购金额" in md_p
    assert "#### 二、AI 评估与建议" in md_p
    assert "1,100" not in md_p  # 3月订单 300 不计入 1 月
    # 看板冻结了年度上下文：1 月新签 1/2 为红色强提醒，业绩 80% 为黄色
    progress = person.content_json["board"]["root"]["progress"]
    january = progress["months"][-1]
    assert [row["month"] for row in progress["months"]] == [1] and january["complete"] is True
    assert january["metrics"]["new_sign"] == {"target": 2, "achieved": 1, "rate": 0.5, "level": "red"}
    assert january["metrics"]["gmv"]["level"] == "amber"
    assert set(progress["metrics"]) == {"new_sign", "repeat_customers", "gmv"}
    assert "新签客户本月只完成 50%，低于 80%" in [row["text"] for row in progress["alerts"]]
    leader = next(r for r in reports if r.scope == "leader")
    team_people = leader.content_json["board"]["root"]["people"]
    assert team_people and all("progress" in row for row in team_people if row["metrics"]["gmv"]["target"] is not None)
    for bad in FORBIDDEN_JARGON:
        assert bad not in md_p

    # 2. 组长报告（毕晓珍 - 阿尔法队：不另发 person 报告；包含个人+战队+成员明细+AI 四部分）
    assert not any(r.scope == "person" and r.user_id == s.users[1].id for r in reports)
    leader = next(r for r in reports if r.scope == "leader" and r.department_id == 101)
    md_l = leader.content_md
    assert "#### 一、个人1月目标完成情况" in md_l
    assert "#### 二、阿尔法队整体完成情况" in md_l
    assert "#### 三、战队成员完成明细" in md_l
    assert "#### 四、AI 评估与建议" in md_l
    # 毕晓珍 1 月仅 1001（1000美元，新签1个），不含 2 月复购 1002（500美元）
    assert "1,000美元" in md_l and "2,000美元" in md_l
    # 阿尔法队 1 月合计：GMV 1,800 / 3,000（60%），新签 2 / 6（33.3%）
    assert "1,800美元" in md_l and "3,000美元" in md_l and "60%" in md_l
    assert "毕晓珍" in md_l and "代晴玉" in md_l and "尹德魁" not in md_l
    for bad in FORBIDDEN_JARGON:
        assert bad not in md_l

    # 3. 管理层报告（公司整体 + 各战队 + 全员个人明细 + AI 四部分）
    company = next(r for r in reports if r.scope == "company" and r.user_id == s.users[0].id)
    md_c = company.content_md
    assert "#### 一、公司整体1月完成情况" in md_c
    assert "#### 二、各战队完成情况" in md_c
    assert "#### 三、有目标人员完成明细" in md_c
    assert "#### 四、AI 评估与建议" in md_c
    # 1月公司 listed 合计 GMV: 1000+800+2000 = 3800 / 7000; 复购客户 1个 / 复购金额 2,000美元（1005）
    assert "3,800美元" in md_c and "7,000美元" in md_c
    assert "阿尔法队" in md_c and "贝塔队" in md_c
    assert "毕晓珍" in md_c and "代晴玉" in md_c and "尹德魁" in md_c and "罗馨瑜" not in md_c
    for bad in FORBIDDEN_JARGON:
        assert bad not in md_c

    # 幂等：同 slot 重跑不新增报告，已 sent 不重发
    again = jobs.run_push(s.db, s.period, date(2026, 2, 1))
    assert again["reports"] == 4 and again["sent"] == 4
    assert s.db.query(PerfReport).filter_by(slot=date(2026, 2, 1)).count() == 4
    person_delivery = s.db.query(PerfReportDelivery).filter_by(report_id=person.id).one()
    assert person_delivery.attempts == 1


def test_run_push_mid_month_cutoff_on_10th_and_20th(pushed):
    s = pushed
    # 2026-01-10 推送：只统计 1月1日~1月10日（毕晓珍 1001 在 1月10日计入；代晴玉 1003 在 1月20日尚未发生）
    jobs.run_push(s.db, s.period, date(2026, 1, 10))
    person_10 = s.db.query(PerfReport).filter_by(
        slot=date(2026, 1, 10), scope="person", user_id=s.users[2].id
    ).one()
    assert "2026年1月（截至1月10日" in person_10.content_md
    assert "#### 一、本月目标完成情况" in person_10.content_md
    assert "已完成 **0美元**" in person_10.content_md

    # 2026-01-20 推送：统计 1月1日~1月20日（代晴玉 1003 在 1月20日计入；尹德魁 1005 在 1月25日尚未发生）
    jobs.run_push(s.db, s.period, date(2026, 1, 20))
    person_20 = s.db.query(PerfReport).filter_by(
        slot=date(2026, 1, 20), scope="person", user_id=s.users[2].id
    ).one()
    assert "2026年1月（截至1月20日" in person_20.content_md
    assert "已完成 **800美元**" in person_20.content_md
    company_20 = s.db.query(PerfReport).filter_by(
        slot=date(2026, 1, 20), scope="company", user_id=s.users[0].id
    ).one()
    assert "1,800美元" in company_20.content_md  # 1000 + 800，不含 1月25日 2000


def test_ai_success_and_parse_paths(db, perf, monkeypatch):
    payload = {
        "report_scope": "person",
        "scope": "person",
        "scope_name": "测试业务员",
        "period_label": "2026年6月",
        "month": 6,
        "as_of": "2026-06-20",
        "is_full_month": False,
        "time_progress": 0.65,
        "metrics": {
            "new_sign": {"target": 10, "achieved": 6, "rate": 0.6, "delta_pp": -5.0, "unit": "个"},
            "gmv": {"target": 10000, "achieved": 7000, "rate": 0.7, "delta_pp": 5.0, "unit": "USD"},
            "repeat_customers": {"target": None, "achieved": 2, "rate": None, "delta_pp": None, "unit": "个"},
            "repeat_amount": {"target": None, "achieved": 3000, "rate": None, "delta_pp": None, "unit": "USD"},
        },
        "people": [],
        "warnings": [],
    }
    monkeypatch.setattr(report_ai, "chat", lambda *a, **k: {
        "content": '```json\n{"summary": "本月整体推进顺利", "highlights": ["GMV 进度领先"], '
                   '"risks": ["新签还差 4 个"], "suggestions": ["重点跟进意向新客"]}\n```'})
    content_md, content_json = report_ai.generate_content(db, payload, "perf_report_analyst")
    assert "degraded" not in content_json and content_json["summary"] == "本月整体推进顺利"
    assert "#### 一、本月目标完成情况" in content_md
    assert "#### 二、AI 评估与建议" in content_md
    assert "本月整体推进顺利" in content_md and "新签还差 4 个" in content_md
    for bad in ("not json at all", '{"summary": 1}', '{"summary": "x"}',
                '{"summary": "x", "highlights": [], "risks": ["r"], "suggestions": ["s"]}'):
        monkeypatch.setattr(report_ai, "chat", lambda *a, **k: {"content": bad})
        md_fallback, degraded = report_ai.generate_content(db, payload, "perf_report_analyst")
        assert degraded["degraded"] is True
        assert "#### 一、本月目标完成情况" in md_fallback
        assert "#### 二、AI 评估与建议" in md_fallback
        for jargon in FORBIDDEN_JARGON:
            assert jargon not in md_fallback


def test_delivery_failure_then_resend(pushed, shared_worknotice):
    s = pushed
    shared_worknotice.outcome = httpx.ConnectError("boom")
    stats_ = jobs.run_push(s.db, s.period, date(2026, 2, 1))
    assert stats_["failed"] == 4 and stats_["sent"] == 0
    report = s.db.query(PerfReport).filter_by(slot=date(2026, 2, 1), scope="leader",
                                              user_id=s.users[1].id).one()
    row = s.db.query(PerfReportDelivery).filter_by(report_id=report.id).one()
    assert row.status == "failed" and row.attempts == 1
    assert row.last_error and "boom" not in row.last_error  # 不落异常原文
    shared_worknotice.outcome = {"task_id": 42}
    response = s.client.post(f"{s.url}/reports/{report.id}/resend")
    assert response.status_code == 200, response.text
    deliveries = response.json()["data"]["deliveries"]
    assert deliveries[0]["status"] == "sent" and deliveries[0]["attempts"] == 1
    # 中断的 sending 不自动重发，标记 uncertain
    row = s.db.query(PerfReportDelivery).filter_by(report_id=report.id).one()
    row.status = "sending"
    row.sent_at = None
    s.db.commit()
    updated = deliver_report(s.db, report, "阿尔法队·毕晓珍")
    assert updated.status == "uncertain" and "中断" in updated.last_error


def test_reports_api_access_and_schedule(pushed):
    s = pushed
    jobs.run_push(s.db, s.period, date(2026, 2, 1))
    rows = s.client.get(f"{s.url}/reports").json()["data"]
    assert rows["total"] == 4 and len(rows["rows"]) == 4
    first = rows["rows"][0]
    assert {"id", "slot", "scope", "user_id", "user_name", "department_id",
            "team_name", "status", "created_at"} <= set(first)
    person = next(r for r in rows["rows"] if r["scope"] == "person" and r["user_id"] == s.users[2].id)
    detail = s.client.get(f"{s.url}/reports/{person['id']}").json()["data"]
    assert detail["content_md"] and detail["content_json"]["degraded"] is True
    assert detail["user_name"] == "代晴玉"
    assert detail["deliveries"][0]["channel"] == "worknotice"
    become(s, 2)
    mine = s.client.get(f"{s.url}/reports").json()["data"]
    assert mine["total"] == 1
    assert s.client.get(f"{s.url}/reports/{person['id']}").status_code == 200
    leader_other = next(r for r in rows["rows"] if r["scope"] == "leader" and r["department_id"] == 101)
    assert s.client.get(f"{s.url}/reports/{leader_other['id']}").status_code == 403
    become(s, 3)  # 102 队长：仅收到一份含个人+战队的 leader 报告
    mine = s.client.get(f"{s.url}/reports").json()["data"]
    assert mine["total"] == 1 and mine["rows"][0]["scope"] == "leader"
    leader_own = next(r for r in rows["rows"] if r["scope"] == "leader" and r["department_id"] == 102)
    leader_detail = s.client.get(f"{s.url}/reports/{leader_own['id']}").json()["data"]
    assert leader_detail["team_name"] == "贝塔队" and leader_detail["user_name"] == "尹德魁"
    assert s.client.post(f"{s.url}/reports/{leader_own['id']}/resend").status_code == 403
    become(s, 0)
    schedule = s.client.get(f"{s.url}/reports-schedule").json()["data"]
    assert schedule["cron"] == "0 9 1,10,20 * *" and schedule["next_run_at"]
    slot = next(item for item in schedule["recent_slots"] if item["slot"] == "2026-02-01")
    assert slot == {"slot": "2026-02-01", "total": 4, "sent": 4, "failed": 0, "degraded": 0}


def test_push_job_wrapper_and_failure_alert(pushed, monkeypatch, shared_worknotice):
    s = pushed
    jobs.perf_report_push_job()  # 全成功不抛错
    assert s.db.query(PerfReport).filter_by(slot=date(2026, 2, 1)).count() == 4
    # 新 slot 全部失败时 job 抛 RuntimeError 供 registry 告警监听
    shared_worknotice.outcome = httpx.ConnectError("boom")
    monkeypatch.setattr(jobs, "beijing_today", lambda: date(2026, 2, 10))
    with pytest.raises(RuntimeError, match="绩效报告存在未完成"):
        jobs.perf_report_push_job()


def test_config_roundtrip(perf):
    s = perf
    config = s.client.get(f"{s.url}/config").json()["data"]
    assert config["ai_preset"] == "perf_report_analyst"
    assert "delivery_channel_mode" not in config
    assert config["metrics_enabled"]["gmv"] is True
    assert config["worknotice_enabled"] is False and "webhook_configured" not in config
    updated = s.client.put(f"{s.url}/config", json={
        "default_factor": "1.1", "ai_preset": "custom_preset",
        "metrics_enabled": {"repeat_amount": False},
        "order_decisions": [{"order_id": "1004", "order_no": "NO4", "company_id": "5003",
                             "owner_id": "90002", "account_date": "2026-03-05",
                             "role": "repeat", "reason": "人工确认"}]})
    assert updated.status_code == 200, updated.text
    data = updated.json()["data"]
    assert data["default_factor"] == "1.1" and data["ai_preset"] == "custom_preset"
    assert data["metrics_enabled"]["repeat_amount"] is False
    assert data["metrics_enabled"]["gmv"] is True
    assert len(data["order_decisions"]) == 1
    again = s.client.get(f"{s.url}/config").json()["data"]
    assert again["ai_preset"] == "custom_preset"
    # 配置的人工裁定即刻生效到统计口径
    overview = s.client.get(f"{s.url}/overview", params={
        "scope": "person", "scope_id": s.users[2].id}).json()["data"]
    assert overview["metrics"]["repeat_customers"]["achieved"] == 1
    assert overview["metrics"]["repeat_amount"]["achieved"] == 300.0
    become(s, 1)
    assert s.client.put(f"{s.url}/config", json={"default_factor": "1.2"}).status_code == 403


def test_snapshots_exclude_unlisted_members_and_empty_teams(perf):
    s = perf
    # Leave monthly targets behind: participation requires an annual target row.
    _seed_jan_monthly_targets(s)
    s.db.query(PerfGoal).filter(
        PerfGoal.period_id == s.period.id, PerfGoal.user_id == s.users[3].id,
        PerfGoal.granularity == "year",
    ).delete()
    s.db.commit()
    for period_type, kwargs in [("year", {}), ("month", {"month": 2})]:
        payload = snapshots.build_payload(s.db, s.period, "company", "company", TODAY,
                                          period_type=period_type, **kwargs)
        assert {p["user_id"] for p in payload["people"]} == {s.users[1].id, s.users[2].id}
        assert [t["department_id"] for t in payload["teams"]] == [101]
        assert payload["teams"][0]["member_count"] == 2
        assert "罗馨瑜" not in str(report_ai._numbers(payload))
        assert "尹德魁" not in str(report_ai._numbers(payload))
        assert "included_unlisted" not in payload
    year = snapshots.refresh_year_snapshots(s.db, s.period, TODAY)
    month = snapshots.refresh_month_snapshots(s.db, s.period, date(2026, 3, 1))
    assert year == month == {"company": 1, "team": 1, "person": 2}
    assert snapshots.get_month_snapshot(s.db, 2026, 2, "person", str(s.users[3].id)) is None
    company = snapshots.get_year_snapshot(s.db, 2026, "company", "company")
    assert company.payload["metrics"]["gmv"]["achieved"] == 2600


def test_unlisted_captain_receives_team_only_and_management_still_receives(pushed, monkeypatch):
    s = pushed
    # A captain without an annual goal still manages the other participating member.
    s.db.query(PerfGoal).filter(
        PerfGoal.period_id == s.period.id, PerfGoal.user_id == s.users[1].id,
        PerfGoal.granularity == "year",
    ).delete()
    s.db.commit()
    inputs = []
    def capture_chat(db, preset, messages, **kwargs):
        inputs.append(messages[0]["content"])
        raise ValueError("isolated fallback")
    monkeypatch.setattr(report_ai, "chat", capture_chat)
    result = jobs.run_push(s.db, s.period, date(2026, 2, 1))
    assert result["sent"] == 4
    leader = s.db.query(PerfReport).filter_by(scope="leader", user_id=s.users[1].id).one()
    assert "#### 一、阿尔法队整体完成情况" in leader.content_md
    assert "毕晓珍" not in leader.content_md
    assert "已完成 **1,000美元**" not in leader.content_md
    assert "个人1月目标完成情况" not in leader.content_md
    assert "代晴玉" in leader.content_md
    assert all("毕晓珍" not in value and "罗馨瑜" not in value for value in inputs)
    assert s.db.query(PerfReport).filter_by(scope="person", user_id=s.users[1].id).count() == 0
    assert snapshots.get_month_snapshot(s.db, 2026, 1, "person", str(s.users[1].id)) is None
    company = s.db.query(PerfReport).filter_by(scope="company", user_id=s.users[0].id).one()
    assert "2,800美元" in company.content_md
    assert "毕晓珍" not in company.content_md
    assert s.db.query(PerfReportDelivery).filter_by(report_id=company.id, status="sent").count() == 1


def test_generated_report_stays_frozen_when_snapshot_refreshes(pushed):
    s = pushed
    slot = date(2026, 2, 1)
    jobs.run_push(s.db, s.period, slot)
    report = s.db.query(PerfReport).filter_by(scope="company", slot=slot).one()
    original = report.content_md
    deliveries = [(d.id, d.attempts, d.status) for d in s.db.query(PerfReportDelivery).all()]
    s.db.query(PerfGoal).filter(PerfGoal.user_id == s.users[2].id,
                               PerfGoal.granularity == "year").delete()
    s.db.commit()
    jobs.run_push(s.db, s.period, slot)
    assert report.content_md == original
    assert [(d.id, d.attempts, d.status) for d in s.db.query(PerfReportDelivery).all()] == deliveries
    refreshed = snapshots.get_month_snapshot(s.db, 2026, 1, "company", "company")
    assert s.users[2].id not in {p["user_id"] for p in refreshed.payload["people"]}


def test_no_annual_participants_only_generates_management_report(pushed):
    s = pushed
    s.db.query(PerfGoal).filter(PerfGoal.period_id == s.period.id,
                               PerfGoal.granularity == "year").delete()
    s.db.commit()
    result = jobs.run_push(s.db, s.period, date(2026, 2, 1))
    assert result["snapshots"] == {"company": 1, "team": 0, "person": 0}
    assert result["reports"] == result["sent"] == 1
    report = s.db.query(PerfReport).one()
    assert (report.scope, report.user_id) == ("company", s.users[0].id)
    payload = snapshots.get_month_snapshot(s.db, 2026, 1, "company", "company").payload
    assert payload["people"] == payload["teams"] == payload["warnings"] == []
    assert payload["metrics"]["gmv"]["achieved"] == 0


def test_historical_refund_only_team_keeps_reports_without_transferred_person_details(pushed, monkeypatch):
    import json
    from app.system.models import SysDict
    from app.sales_return.models import ReturnEffect
    s = pushed
    s.db.query(PerfGoal).filter(PerfGoal.user_id == s.users[1].id,
                               PerfGoal.granularity == "year").delete()
    member = s.db.query(SysDict).filter_by(type="dingtalk_gmv_member", code="90002").one()
    member.remark = json.dumps({"department_id": 102})
    s.db.add(ReturnEffect(return_id=9301, effect_kind="activate", order_id="old-9301",
        owner_okki_user_id="90002", customer_id="old", currency="USD", amount=-200,
        amount_usd=-200, effective_date=date(2026, 2, 1), gmv_eligible=1, order_role="repeat",
        departments=[{"department_id": 101, "rate": 100}], snapshot={"order_no": "OLD-9301"}))
    s.db.commit()
    counts = snapshots.refresh_year_snapshots(s.db, s.period, TODAY)
    assert counts == {"company": 1, "team": 2, "person": 2}
    yearly = snapshots.get_year_snapshot(s.db, 2026, "company", "company").payload
    assert yearly["metrics"]["gmv"]["achieved"] == 2900
    assert sum(t["metrics"]["gmv"]["achieved"] for t in yearly["teams"]) == 2900
    old_team = snapshots.get_year_snapshot(s.db, 2026, "team", "101").payload
    assert old_team["metrics"]["gmv"]["achieved"] == -200
    assert old_team["people"] == old_team["warnings"] == []
    captured = []
    def capture_chat(db, preset, messages, **kwargs):
        captured.append(messages[0]["content"])
        raise ValueError("isolated fallback")
    monkeypatch.setattr(report_ai, "chat", capture_chat)
    result = jobs.run_push(s.db, s.period, date(2026, 3, 1))
    assert result["snapshots"] == {"company": 1, "team": 2, "person": 2}
    assert result["sent"] == 4
    leader = s.db.query(PerfReport).filter_by(scope="leader", department_id=101).one()
    assert "-200美元" in leader.content_md and "历史退货扣减" in leader.content_md
    assert "毕晓珍" not in leader.content_md and "代晴玉" not in leader.content_md
    leader_prompt = next(p for p in captured if '"所属战队名称": "阿尔法队"' in p)
    assert "代晴玉" not in leader_prompt and "历史退货扣减" in leader_prompt
    monthly = snapshots.get_month_snapshot(s.db, 2026, 2, "company", "company").payload
    assert monthly["metrics"]["gmv"]["achieved"] == -200
    assert sum(t["metrics"]["gmv"]["achieved"] for t in monthly["teams"]) == -200
    # Outside the refund month, the empty team has no analysis/report audience.
    next_counts = snapshots.refresh_month_snapshots(s.db, s.period, date(2026, 4, 1))
    assert next_counts["team"] == 1


@pytest.mark.parametrize("status,attempts", [("failed", 3), ("pending", 0)])
def test_manual_resend_reselects_original_recipient_worknotice(pushed, shared_worknotice, status, attempts):
    s = pushed
    report, _ = _manual_report(s, status=status, attempts=attempts)
    _, other_row = _manual_report(s, user_index=2)
    s.users[1].dingtalk_id = "current-dt-u1"
    s.db.commit()
    response = s.client.post(f"{s.url}/reports/{report.id}/resend")
    assert response.status_code == 200, response.text
    sent = response.json()["data"]["deliveries"][0]
    assert (sent["channel"], sent["destination"], sent["status"], sent["attempts"]) == (
        "worknotice", "current-dt-u1", "sent", 1)
    assert [payload["userid_list"] for _, payload in shared_worknotice.calls] == ["current-dt-u1"]
    assert not FakeSender.calls
    s.db.refresh(other_row)
    assert (other_row.channel, other_row.destination, other_row.status, other_row.attempts) == (
        "webhook_at", "old-recipient", "failed", 3)
    again = s.client.post(f"{s.url}/reports/{report.id}/resend")
    assert again.status_code == 409 and "未重复发送" in again.json()["detail"]
    assert len(shared_worknotice.calls) == 1


def _manual_report(s, *, status="failed", attempts=3, user_index=1):
    report = PerfReport(slot=date(2026, 1, 20), scope="company", user_id=s.users[user_index].id,
                        status="generated", content_md="历史报告")
    s.db.add(report)
    s.db.flush()
    row = PerfReportDelivery(report_id=report.id, channel="webhook_at", destination="old-recipient",
                             status=status, attempts=attempts, last_error="发送失败，将在下一补发窗口重试")
    s.db.add(row)
    s.db.commit()
    return report, row


@pytest.mark.parametrize("status,attempts", [
    ("sent", 1), ("uncertain", 1), ("unknown", 1), ("sending", 1), ("pending", 1),
])
def test_manual_resend_refuses_unsafe_ledger_without_mutation(pushed, shared_worknotice, status, attempts):
    s = pushed
    report, row = _manual_report(s, status=status, attempts=attempts)
    response = s.client.post(f"{s.url}/reports/{report.id}/resend")
    assert response.status_code == 409 and "未" in response.json()["detail"]
    s.db.refresh(row)
    assert (row.status, row.attempts, row.channel, row.destination) == (
        status, attempts, "webhook_at", "old-recipient")
    assert not shared_worknotice.calls and not FakeSender.calls


@pytest.mark.parametrize("invalid", ["inactive", "deleted", "missing"])
def test_manual_resend_refuses_inactive_recipient(pushed, shared_worknotice, invalid):
    s = pushed
    report, row = _manual_report(s)
    if invalid == "inactive":
        s.users[1].is_active = False
    elif invalid == "deleted":
        s.users[1].deleted_at = datetime(2026, 1, 21)
    else:
        report.user_id = None
    s.db.commit()
    response = s.client.post(f"{s.url}/reports/{report.id}/resend")
    assert response.status_code == 409 and "账号" in response.json()["detail"]
    s.db.refresh(row)
    assert (row.status, row.attempts) == ("failed", 3)
    assert not shared_worknotice.calls and not FakeSender.calls


def test_manual_resend_ignores_obsolete_webhook_only_configuration(pushed, shared_worknotice):
    from app.perf_goal.models import PerfGoalConfig
    s = pushed
    report, _ = _manual_report(s)
    s.db.add(PerfGoalConfig(key="main", payload={"delivery_channel_mode": "webhook_only"}))
    s.users[1].phone = "13800000009"
    s.db.commit()
    response = s.client.post(f"{s.url}/reports/{report.id}/resend")
    assert response.status_code == 200, response.text
    assert response.json()["data"]["deliveries"][0]["channel"] == "worknotice"
    assert not FakeSender.calls
    assert len(shared_worknotice.calls) == 1
    assert shared_worknotice.calls[0][1]["userid_list"] == "dt-u1"


def test_manual_resend_uses_scheduler_lock_for_entire_send(pushed, shared_worknotice, monkeypatch):
    from app.perf_goal import delivery
    s = pushed
    report, row = _manual_report(s)
    with delivery.push_lock(s.db) as acquired:
        assert acquired
        response = s.client.post(f"{s.url}/reports/{report.id}/resend")
        assert response.status_code == 409 and "本次未发送" in response.json()["detail"]
    assert not shared_worknotice.calls and not FakeSender.calls
    s.db.refresh(row)
    assert (row.status, row.attempts) == ("failed", 3)
    original_send = delivery._send
    def send_under_lock(*args, **kwargs):
        with delivery.push_lock(s.db) as acquired:
            assert not acquired
        nested = s.client.post(f"{s.url}/reports/{report.id}/resend")
        assert nested.status_code == 409
        original_send(*args, **kwargs)
    monkeypatch.setattr(delivery, "_send", send_under_lock)
    response = s.client.post(f"{s.url}/reports/{report.id}/resend")
    assert response.status_code == 200, response.text
    assert len(shared_worknotice.calls) == 1


def test_scheduled_retry_reselects_current_binding_and_keeps_budget(pushed, shared_worknotice):
    s = pushed
    report, row = _manual_report(s, attempts=1)
    row.destination = "13800000008"
    s.users[1].dingtalk_id = "current-dt-u1"
    s.db.commit()
    shared_worknotice.outcome = httpx.ConnectError("isolated")
    for _ in range(3):
        deliver_report(s.db, report, "公司整体")
    assert (row.channel, row.destination, row.status, row.attempts) == (
        "worknotice", "current-dt-u1", "failed", 3)
    assert len(shared_worknotice.calls) == 2 and not FakeSender.calls
    assert all(payload["userid_list"] == "current-dt-u1" for _, payload in shared_worknotice.calls)
    assert "下一" not in row.last_error and "手工补发" in row.last_error


@pytest.mark.parametrize("status,expected", [(httpx.ConnectError("isolated"), "failed"),
                                             (httpx.ReadTimeout("isolated"), "uncertain")])
def test_manual_resend_returns_actual_failed_or_uncertain_result(pushed, shared_worknotice, status, expected):
    s = pushed
    report, _ = _manual_report(s)
    shared_worknotice.outcome = status
    response = s.client.post(f"{s.url}/reports/{report.id}/resend")
    assert response.status_code == 200, response.text
    result = response.json()["data"]["deliveries"][0]
    assert (result["status"], result["attempts"], result["sent_at"]) == (expected, 1, None)
    assert "下一" not in result["last_error"]


@pytest.mark.parametrize("case", ["sent_at", "mixed_sent", "multiple_failed", "no_ledger", "ungenerated"])
def test_manual_resend_rejects_inconsistent_or_incomplete_report(pushed, shared_worknotice, case):
    s = pushed
    report, row = _manual_report(s)
    if case == "sent_at":
        row.sent_at = datetime(2026, 1, 20, 9, 0)
    elif case in ("mixed_sent", "multiple_failed"):
        s.db.add(PerfReportDelivery(report_id=report.id, channel="worknotice", destination="old-dt",
                                   status="sent" if case == "mixed_sent" else "failed", attempts=1))
    elif case == "no_ledger":
        s.db.delete(row)
    else:
        report.status = "failed"
    s.db.commit()
    before = [(r.id, r.status, r.attempts, r.destination) for r in s.db.query(PerfReportDelivery).all()]
    response = s.client.post(f"{s.url}/reports/{report.id}/resend")
    assert response.status_code == 409, response.text
    after = [(r.id, r.status, r.attempts, r.destination) for r in s.db.query(PerfReportDelivery).all()]
    assert before == after
    assert not shared_worknotice.calls and not FakeSender.calls


@pytest.mark.parametrize("unavailable", ["binding", "configuration"])
def test_manual_resend_does_not_degrade_private_worknotice_to_group(pushed, shared_worknotice, monkeypatch, unavailable):
    s = pushed
    report, row = _manual_report(s)
    row.channel, row.destination = "worknotice", "old-private-id"
    if unavailable == "binding":
        s.users[1].dingtalk_id = None
    else:
        monkeypatch.setattr(get_settings(), "DINGTALK_AGENT_ID", "")
    s.db.commit()
    response = s.client.post(f"{s.url}/reports/{report.id}/resend")
    assert response.status_code == 200, response.text
    result = response.json()["data"]["deliveries"][0]
    assert (result["channel"], result["status"], result["attempts"]) == ("worknotice", "failed", 0)
    assert ("未绑定钉钉" if unavailable == "binding" else "工作通知未配置") in result["last_error"]
    assert not shared_worknotice.calls and not FakeSender.calls


@pytest.mark.parametrize("stored,expected", [
    ("发送失败，将在下一补发窗口重试", "发送失败，可在战报推送页手工补发"),
    ("上次发送中断；请人工核对后手工补发，系统不会自动重发",
     "上次发送中断，送达结果不确定；请人工核对，系统不会自动重发"),
])
def test_report_detail_retires_old_retry_promises_without_overwriting_history(pushed, stored, expected):
    s = pushed
    report, row = _manual_report(s)
    row.last_error = stored
    s.db.commit()
    response = s.client.get(f"{s.url}/reports/{report.id}")
    assert response.status_code == 200
    assert response.json()["data"]["deliveries"][0]["last_error"] == expected
    s.db.refresh(row)
    assert row.last_error == stored



def test_manual_resend_refuses_duplicate_after_accepted_send_commit_failure(pushed, shared_worknotice, monkeypatch):
    from app.perf_goal import delivery
    s = pushed
    report, row = _manual_report(s)
    report_id = report.id
    original_commit = s.db.commit
    failed_commits = []

    def fail_final_commit():
        if row.status == "sent" and not failed_commits:
            # The external service already accepted the message, but the final
            # transaction never commits. The earlier sending state is durable.
            assert len(shared_worknotice.calls) == 1
            failed_commits.append(True)
            raise RuntimeError("isolated final commit failure")
        original_commit()

    monkeypatch.setattr(s.db, "commit", fail_final_commit)
    with pytest.raises(RuntimeError, match="投递记录保存失败"):
        s.client.post(f"{s.url}/reports/{report_id}/resend")
    s.db.refresh(row)
    assert failed_commits == [True]
    assert (row.status, row.attempts, row.sent_at) == ("sending", 1, None)
    response = s.client.post(f"{s.url}/reports/{report_id}/resend")
    assert response.status_code == 409 and "本次未发送" in response.json()["detail"]

    # Scheduler recovery marks an interrupted send uncertain without sending.
    with delivery.push_lock(s.db) as acquired:
        assert acquired
        recovered = deliver_report(s.db, report, "公司整体")
    assert (recovered.status, recovered.attempts, recovered.sent_at) == ("uncertain", 1, None)
    response = s.client.post(f"{s.url}/reports/{report_id}/resend")
    assert response.status_code == 409 and "送达结果不确定" in response.json()["detail"]
    assert len(shared_worknotice.calls) == 1 and not FakeSender.calls


@pytest.mark.parametrize("missing", ["binding", "configuration"])
def test_scheduled_unavailable_worknotice_is_visible_and_retryable_without_group(pushed, shared_worknotice, monkeypatch, missing):
    from app.perf_goal.models import PerfGoalConfig
    s = pushed
    # Old configuration and old group deliveries cannot reactivate group sends.
    s.db.add(PerfGoalConfig(key="main", payload={"delivery_channel_mode": "webhook_only"}))
    _, prior_row = _manual_report(s)
    if missing == "binding":
        s.users[1].dingtalk_id = ""
        s.db.commit()
    else:
        monkeypatch.setattr(get_settings(), "DINGTALK_AGENT_ID", "")
    jobs.run_push(s.db, s.period, date(2026, 2, 1))
    report = s.db.query(PerfReport).filter_by(slot=date(2026, 2, 1), user_id=s.users[1].id).one()
    row = s.db.query(PerfReportDelivery).filter_by(report_id=report.id).one()
    assert (row.channel, row.status, row.attempts) == ("worknotice", "failed", 0)
    expected_error = "未绑定钉钉" if missing == "binding" else "工作通知未配置"
    assert expected_error in row.last_error
    listing = s.client.get(f"{s.url}/reports", params={"slot": "2026-02-01"}).json()["data"]["rows"]
    listed = next(item for item in listing if item["id"] == report.id)
    assert expected_error in listed["deliveries"][0]["last_error"]
    assert all("destination" not in item for item in listed["deliveries"])
    assert not FakeSender.calls
    # Rechecking an unavailable recipient does not consume the send budget.
    jobs.run_push(s.db, s.period, date(2026, 2, 1))
    s.db.refresh(row)
    assert row.attempts == 0
    calls_before_repair = len(shared_worknotice.calls)
    s.users[1].dingtalk_id = "repaired-current-id"
    s.db.commit()
    monkeypatch.setattr(get_settings(), "DINGTALK_AGENT_ID", "123")
    jobs.run_push(s.db, s.period, date(2026, 2, 1))
    s.db.refresh(row)
    assert (row.channel, row.destination, row.status, row.attempts) == (
        "worknotice", "repaired-current-id", "sent", 1)
    repaired_calls = shared_worknotice.calls[calls_before_repair:]
    assert sum(payload["userid_list"] == "repaired-current-id" for _, payload in repaired_calls) == 1
    assert not FakeSender.calls
    s.db.refresh(prior_row)
    assert (prior_row.channel, prior_row.status, prior_row.attempts) == ("webhook_at", "failed", 3)


def test_unexpected_runtime_error_is_uncertain_and_cannot_be_retried(pushed, shared_worknotice, monkeypatch):
    from app.perf_goal import delivery
    s = pushed
    report, row = _manual_report(s, attempts=0)
    calls = []
    def unknown_send(*args):
        calls.append(True)
        raise RuntimeError("isolated unknown send result")
    monkeypatch.setattr(delivery, "_send", unknown_send)
    deliver_report(s.db, report, "公司整体")
    assert (row.status, row.attempts, row.destination) == ("uncertain", 1, "dt-u1")
    assert "送达结果不确定" in row.last_error
    deliver_report(s.db, report, "公司整体")
    response = s.client.post(f"{s.url}/reports/{report.id}/resend")
    assert response.status_code == 409
    assert calls == [True] and not shared_worknotice.calls and not FakeSender.calls


@pytest.mark.parametrize("status,attempts", [("unknown", 0), ("pending", 1), ("sent", 1), ("uncertain", 1)])
def test_scheduled_retry_never_sends_unsafe_existing_ledger(pushed, shared_worknotice, status, attempts):
    s = pushed
    report, row = _manual_report(s, status=status, attempts=attempts)
    deliver_report(s.db, report, "公司整体")
    s.db.refresh(row)
    assert (row.status, row.attempts, row.destination) == (status, attempts, "old-recipient")
    assert not shared_worknotice.calls and not FakeSender.calls


@pytest.mark.parametrize("error", [ValueError("rendering"), httpx.ReadTimeout("upload")])
def test_image_preparation_failure_is_retryable_without_sending(pushed, shared_worknotice, monkeypatch, error):
    def fail_preparation(db, report):
        raise error
    monkeypatch.setattr("app.perf_goal.delivery.prepare_notice", fail_preparation)
    stats = jobs.run_push(pushed.db, pushed.period, date(2026, 2, 1))
    assert stats["failed"] == 4
    assert shared_worknotice.calls == []
    deliveries = pushed.db.query(PerfReportDelivery).all()
    assert all(row.status == "failed" and row.attempts == 1 for row in deliveries)
    assert all("图片准备失败" in row.last_error for row in deliveries)
    monkeypatch.setattr("app.perf_goal.delivery.prepare_notice", lambda db, report: ReportNotice(
        "@private", f"https://leshine.cloud/invoice/perf-goals/reports/{report.id}/board", "摘要"))
    stats = jobs.run_push(pushed.db, pushed.period, date(2026, 2, 1))
    assert stats["sent"] == 4
    assert len(shared_worknotice.calls) == 4
    assert all(row.status == "sent" and row.attempts == 2 for row in deliveries)


@pytest.mark.parametrize("change", ["rebind", "unbind", "disable", "report_changed", "sent_during_render"])
def test_rechecks_recipient_and_ledger_after_image_preparation(pushed, shared_worknotice, monkeypatch, change):
    user = pushed.users[2]
    report = PerfReport(slot=date(2026, 2, 1), scope="person", user_id=user.id,
                        status="generated", content_md="冻结报告", content_json={"summary": "冻结"})
    pushed.db.add(report)
    pushed.db.commit()
    def prepare(db, current):
        if change == "rebind":
            user.dingtalk_id = "new-binding"
        elif change == "unbind":
            user.dingtalk_id = ""
        elif change == "disable":
            user.is_active = False
        elif change == "report_changed":
            current.content_md = "changed-content"
        else:
            db.query(PerfReportDelivery).filter_by(report_id=current.id).one().status = "sent"
        db.commit()
        return ReportNotice("@private", f"https://leshine.cloud/invoice/perf-goals/reports/{current.id}/board", "摘要")
    monkeypatch.setattr("app.perf_goal.delivery.prepare_notice", prepare)
    row = deliver_report(pushed.db, report, "个人")
    if change == "rebind":
        assert len(shared_worknotice.calls) == 1
        assert shared_worknotice.calls[0][1]["userid_list"] == "new-binding"
        assert row.destination == "new-binding" and row.status == "sent"
    else:
        assert shared_worknotice.calls == []
        assert row.status == ("sent" if change == "sent_during_render" else "failed")
        if change != "sent_during_render":
            assert row.destination == ""
