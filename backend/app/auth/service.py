"""Auth 业务逻辑"""

import json
from datetime import datetime, timedelta
from app.core.time import beijing_now

from sqlalchemy import func, literal, text
from sqlalchemy.orm import Session

from app.auth.models import (
    ArkLoginLog, ArkPermission, ArkRefreshToken, ArkRole,
    ArkRolePermission, ArkUser, ArkUserRole,
)
from app.auth.utils import (
    verify_password, create_access_token, generate_refresh_token,
    hash_token,
)
from app.core.config import get_settings
from app.auth.account_lock_service import get_account_lock_states

settings = get_settings()


def get_user_by_username(db: Session, username: str) -> ArkUser | None:
    """通过用户名查找用户（含 roles + permissions eager load）"""
    return db.query(ArkUser).filter(
        ArkUser.username == literal(username).collate("utf8mb4_unicode_ci"),
        ArkUser.deleted_at.is_(None),
    ).first()


def get_user_roles(user: ArkUser) -> list[str]:
    return [r.name for r in user.roles]


def get_user_permissions(user: ArkUser) -> list[str]:
    """获取用户所有角色下的去重权限列表"""
    perms = set()
    for role in user.roles:
        for perm in role.permissions:
            perms.add(perm.code)
    return sorted(perms)


def get_live_user_authorization(db: Session, user_id: int) -> tuple[list[str], list[str]]:
    """Return active human roles and permissions from the database, never JWT state."""
    active = db.query(ArkUser.id).filter(
        ArkUser.id == user_id,
        ArkUser.is_active.is_(True),
        ArkUser.deleted_at.is_(None),
    ).one_or_none()
    if active is None:
        return [], []
    roles = [row[0] for row in db.query(ArkRole.name).join(
        ArkUserRole, ArkUserRole.role_id == ArkRole.id,
    ).filter(ArkUserRole.user_id == user_id).all()]
    permissions = [row[0] for row in db.query(ArkPermission.code).join(
        ArkRolePermission,
        ArkRolePermission.permission_id == ArkPermission.id,
    ).join(
        ArkUserRole, ArkUserRole.role_id == ArkRolePermission.role_id,
    ).filter(ArkUserRole.user_id == user_id).distinct().all()]
    return sorted(roles), sorted(permissions)


def check_account_lockout(db: Session, username: str) -> None:
    """Count recent failures after the latest admin unlock, including case variants."""
    user = db.query(ArkUser.id).filter(
        ArkUser.username == literal(username).collate("utf8mb4_unicode_ci"), ArkUser.deleted_at.is_(None),
    ).first()
    if user:
        fail_count = get_account_lock_states(db, [user.id])[user.id]["login_failed_count"]
    else:
        fail_count = _unknown_user_failure_count(db, username)
    if fail_count >= settings.LOGIN_MAX_FAIL:
        raise AccountLockedException(
            f"账号已锁定，{settings.LOGIN_LOCK_MINUTES}分钟内失败次数过多，请稍后再试"
        )


def _unknown_user_failure_count(db: Session, username: str) -> int:
    cutoff = beijing_now() - timedelta(minutes=settings.LOGIN_LOCK_MINUTES)
    return db.query(func.count()).filter(
        ArkLoginLog.username == literal(username).collate("utf8mb4_unicode_ci"),
        ArkLoginLog.status == "failed",
        ArkLoginLog.created_at >= cutoff,
    ).scalar()


def record_login_log(
    db: Session,
    username: str,
    status: str,
    ip: str,
    user_agent: str = "",
    user_id: int | None = None,
    fail_reason: str | None = None,
):
    log = ArkLoginLog(
        user_id=user_id,
        username=username,
        ip_address=ip,
        user_agent=user_agent[:500] if user_agent else "",
        status=status,
        fail_reason=fail_reason,
        created_at=beijing_now(),
    )
    db.add(log)
    db.commit()


def authenticate_user(
    db: Session,
    username: str,
    password: str,
    ip: str,
    user_agent: str = "",
) -> tuple:
    """
    验证用户，返回 (access_token, refresh_token_plain, user_info_dict)
    失败抛异常
    """
    # Serialize account failures and admin unlocks on one row. Select only the
    # user ID so MySQL FOR UPDATE does not lock eager-loaded roles/permissions.
    db.query(ArkUser.id).filter(
        ArkUser.username == literal(username).collate("utf8mb4_unicode_ci"), ArkUser.deleted_at.is_(None),
    ).with_for_update().first()
    # 锁定检查
    check_account_lockout(db, username)

    user = get_user_by_username(db, username)

    if not user:
        record_login_log(db, username, "failed", ip, user_agent, fail_reason="用户不存在")
        raise InvalidCredentialsException("用户名或密码错误")

    if not user.is_active:
        record_login_log(db, username, "failed", ip, user_agent, user.id, "账号已禁用")
        raise AccountDisabledException("账号已被禁用，请联系管理员")

    if not verify_password(password, user.password_hash):
        record_login_log(db, username, "failed", ip, user_agent, user.id, "密码错误")
        raise InvalidCredentialsException("用户名或密码错误")

    # 认证成功
    roles = get_user_roles(user)
    permissions = get_user_permissions(user)

    # 生成 Access Token
    at_payload = {
        "sub": str(user.id),
        "username": user.username,
        "roles": roles,
        "permissions": permissions,
        "must_change_password": user.must_change_password,
    }
    access_token = create_access_token(at_payload)

    # 生成 Refresh Token
    rt_plain, rt_hash = generate_refresh_token()
    rt_record = ArkRefreshToken(
        token_hash=rt_hash,
        user_id=user.id,
        device_info=user_agent[:255] if user_agent else "",
        ip_address=ip,
        expires_at=beijing_now() + timedelta(days=settings.REFRESH_TOKEN_EXPIRE_DAYS),
    )
    db.add(rt_record)

    # 更新最后登录
    user.last_login_at = beijing_now()
    user.last_login_ip = ip

    # 记录成功日志
    record_login_log(db, username, "success", ip, user_agent, user.id)
    db.commit()

    user_info = {
        "id": user.id,
        "username": user.username,
        "real_name": user.real_name,
        "email": user.email,
        "phone": user.phone,
        "avatar_url": user.avatar_url,
        "roles": roles,
        "permissions": permissions,
        "must_change_password": bool(user.must_change_password),
    }

    return access_token, rt_plain, user_info


def init_admin_password(db: Session):
    """启动时检查 admin 密码是否为占位符，若是则生成真实 hash"""
    user = db.query(ArkUser).filter(ArkUser.username == "admin").first()
    if user and (user.password_hash == "__PENDING_HASH__" or not user.password_hash.startswith("$2")):
        import bcrypt as _bcrypt
        hashed = _bcrypt.hashpw(b"Admin@leisa2026", _bcrypt.gensalt(rounds=12)).decode("utf-8")
        user.password_hash = hashed
        db.commit()


def list_okki_department_options(db: Session) -> list[dict]:
    """从业务库真实订单聚合 OKKI 在用部门（id+name+单量），用户管理部门下拉用。

    OKKI 无部门清单 API（2026-07-13 实测多个候选路径均 404），真实订单的
    departments JSON 是唯一可靠来源；按使用量倒序，部门调整后自动跟上。
    """
    schema = settings.BUSINESS_DB_NAME
    rows = db.execute(text(f"""
        SELECT departments, COUNT(*) AS cnt
        FROM `{schema}`.okki_orders
        WHERE departments IS NOT NULL AND departments != '' AND departments != '{{}}'
        GROUP BY departments
    """)).all()
    agg: dict[int, dict] = {}
    for raw, cnt in rows:
        try:
            parsed = json.loads(raw)
        except (TypeError, ValueError):
            continue
        entries = parsed if isinstance(parsed, list) else [parsed]
        for entry in entries:
            # 单条脏数据只跳过该条，不能 500 整个下拉
            try:
                if not isinstance(entry, dict):
                    continue
                dep_id = entry.get("department_id", entry.get("id"))
                if dep_id is None:
                    continue
                dep_id = int(dep_id)
                name = str(entry.get("name") or "").strip() or f"部门{dep_id}"
                slot = agg.setdefault(dep_id, {"department_id": dep_id, "name": name, "order_count": 0})
                slot["order_count"] += int(cnt)
            except (TypeError, ValueError):
                continue
    return sorted(agg.values(), key=lambda item: -item["order_count"])


# kind 派生规则（权限重设计方案）：data=数据范围，read/日报=页面可见，其余=操作级
_DATA_KIND_CODES = {"battle_report:read_all", "customer_media:read_all", "customer_media_account:read_all", "receipt:read_all", "tracking:read_all", "commission:self_read", "insight:internal_read", "invoice:read_all", "expo_lead:read_all", "festival_order:read_all", "order_intelligence:read_all", "product_sales:read_all", "customer_media_portal:read_all", "agent_runtime:read_all", "customer:read_all", "domestic:read_all", "domestic_decision:read_all", "shipping_inspection:read_all", "shipping_inspection:inspection_read_all"}
_PAGE_KIND_EXTRA = {"tracking:daily_report"}
_DATA_KIND_CODES.add("sales_return:read_all")
_DATA_KIND_CODES.add("domestic_followup:read_all")
_DATA_KIND_CODES.add("client_desk:read_all")
_DATA_KIND_CODES.add("design_customer:read_all")


def _perm_kind(code: str, action: str) -> str:
    if code == "domestic_decision_finance:read":
        return "action"
    if code.startswith("portal_"):
        return "data" if code == "portal_order:read_all" else "action"
    if code in _DATA_KIND_CODES:
        return "data"
    if action == "read" or code in _PAGE_KIND_EXTRA:
        return "page"
    return "action"


# 已下架权限（2026-07-03 死码核清：全部零引用）。回填 seed 是为了能在 DB 里标记
# is_legacy=1（UI 隐藏）；admin 自动授权会跳过它们。彻底删除待观察一个版本后进行。
LEGACY_SEEDS = [
    ("commission:read_own", "commission", "read_own", "查看本人提成（旧）"),
    ("commission:read_all", "commission", "read_all", "查看全部提成（旧）"),
    ("commission:settle",   "commission", "settle",   "提成结算（旧）"),
    ("commission:export",   "commission", "export",   "提成导出（旧）"),
    ("design:submit",       "design",     "submit",   "提交预约（旧）"),
    ("design:read_own",     "design",     "read_own", "查看本人预约（旧）"),
    ("design:read_all",     "design",     "read_all", "查看全部预约（旧）"),
    ("design:approve",      "design",     "approve",  "审批预约（旧）"),
    ("navigation:read", "navigation", "read", "查看导航管理"),
    ("navigation:write", "navigation", "write", "编辑导航草稿"),
    ("navigation:admin", "navigation", "admin", "发布导航配置"),
    ("system:config",       "system",     "config",   "系统配置（旧）"),
    ("system:logs",         "system",     "logs",     "系统日志（旧）"),
    ("system:backup",       "system",     "backup",   "系统备份（旧）"),
    ("user:assign_role",    "user",       "assign_role", "分配角色（旧）"),
    # 2026-07-12 功能单元拆分：案例库/周会纪要写权限拆为 insight_case:write /
    # insight_minutes:write，本码职责拆空（061 迁移已给持有者补授新码）
    ("insight:write",       "insight",    "write",    "上传案例/周会纪要（旧，已拆分）"),
]


def seed_role_permissions(db: Session):
    """启动时 upsert 全部权限（含元数据刷新），并给 admin 角色补齐非 legacy 权限。

    注意：2026-07-03 起从 insert-only 改为 upsert——存在时同步更新
    module/action/label/kind/is_legacy/sort（code 永不改）。这同时修复了
    历史上改了 seed 但 DB 不同步的漂移（如 user:* 的 module 归属）。
    """
    from app.auth.models import ArkPermission, ArkRole, ArkRolePermission
    from app.portal.authority import lock_authority

    lock_authority(db)

    seeds = [
        # 客户下单门户：功能权限与订单全量读取范围分开。
        ("portal_order:read", "portal_order", "read", "查看客户下单请求"),
        ("portal_order:write", "portal_order", "write", "处理客户下单请求"),
        ("portal_order:read_all", "portal_order", "read_all", "读取全部客户下单请求"),
        ("portal_access:read", "portal_access", "read", "查看本人客户门户授权"),
        ("portal_access:admin", "portal_access", "admin", "管理本人客户门户授权与邀请"),
        ("portal_mapping:read", "portal_mapping", "read", "查看本人客户产品映射"),
        ("portal_mapping:write", "portal_mapping", "write", "发布本人客户产品映射"),
        ("portal_site:admin", "portal_site", "admin", "管理客户下单站点"),
        # 人员管理
        ("employee:read",  "employee", "read",   "查看员工属性"),
        ("employee:write", "employee", "write",  "编辑员工属性"),
        # 主管关系（2026-07-12 从 employee:* 拆出，独立控制主管关系页）
        ("supervisor:read",  "supervisor", "read",  "查看主管关系"),
        ("supervisor:write", "supervisor", "write", "设置/变更/导入主管关系"),
        # 客户管理
        ("alibaba_feed:read", "alibaba_feed", "read", "查询阿里 Feed 接收回执"),
        ("alibaba_feed:write", "alibaba_feed", "write", "提交指定来源的阿里 Feed 快照"),
        ("alibaba_feed:admin", "alibaba_feed", "admin", "配置阿里 Feed 接收来源"),
        ("client_desk:read", "client_desk", "read", "查看我的私海及个人建议"),
        ("client_desk:write", "client_desk", "write", "维护本人私海跟进资料与会话关联"),
        ("client_desk:admin", "client_desk", "admin", "管理私海助理试点运行"),
        ("customer:read",  "customer", "read",   "查看本人、协作和公海摘要范围内的统一客户档案"),
        ("customer:write", "customer", "write",  "编辑客户归属"),
        # 提成管理（2026-07-12 我的提成页拆独立页面码 064；self_read 退回纯数据范围码）
        ("commission:read",      "commission", "read",       "查看提成批次"),
        ("commission:write",     "commission", "write",      "管理提成批次"),
        ("commission:self_read", "commission", "self_read",  "本人提成数据范围"),
        ("commission_my:read",   "commission", "read",       "查看我的提成"),
        ("payment:read",         "commission", "read",       "查看回款记录"),
        ("payment:write",        "commission", "write",      "同步回款"),
        # 物流跟踪
        ("tracking:read",         "tracking", "read",         "查看物流跟踪（仅本人）"),
        ("tracking:read_all",     "tracking", "read_all",     "查看全部运单"),
        ("tracking:write",        "tracking", "write",        "编辑物流记录"),
        ("tracking:delete",       "tracking", "delete",       "删除运单"),
        ("tracking:daily_report", "tracking", "daily_report", "查看物流日报"),
        # 设计预约（2026-07-12 甘特图/我的预约/设计统计拆独立页面码；
        # design:read 保留为数据读取码，提交预约=write、审批队列=audit、设计管理=manage 不变）
        ("design:read",    "design", "read",     "查看设计预约数据"),
        ("design:write",   "design", "write",    "提交/编辑预约"),
        ("design_customer:read_all", "design", "read_all", "搜索全部 OKKI 客户"),
        ("design:audit",   "design", "audit",    "审批设计预约"),
        ("design:manage",  "design", "manage",   "设计管理"),
        ("design_gantt:read", "design", "read",  "查看排期甘特图"),
        ("design_my:read",    "design", "read",  "查看我的预约"),
        ("design_stats:read", "design", "read",  "查看设计统计"),
        ("customer_media:read", "customer_media", "read", "查看和审核客户拍摄素材"),
        ("customer_media:write", "customer_media", "write", "上传并提交客户拍摄素材"),
        ("customer_media:read_all", "customer_media", "read_all", "查看全部拍摄素材审核（数据范围）"),
        ("customer_media_account:read", "customer_media", "read", "查看本人客户素材门户账号"),
        ("customer_media_account:read_all", "customer_media", "read_all", "查看全部客户素材门户账号（数据范围）"),
        ("customer_media:admin", "customer_media", "admin", "管理客户素材门户账号和发布"),
        ("customer_media_portal:read", "customer_media", "read", "查看本人客户素材门户预览"),
        ("customer_media_portal:read_all", "customer_media", "read_all", "查看全部客户素材门户预览（数据范围）"),
        # 账号体系（2026-07-03 起 user/role 统一挂 module=user，随 upsert 修复 DB 漂移）
        ("user:read",      "user", "read",     "查看用户/角色"),
        ("user:write",     "user", "write",    "创建/编辑用户"),
        ("user:delete",    "user", "delete",   "删除用户"),
        ("role:read",      "user", "read",     "查看角色权限页"),
        ("role:write",     "user", "write",    "创建/编辑角色 / 配置角色权限"),
        ("role:delete",    "user", "delete",   "删除角色"),
        # 基础字典（2026-07-12 从 user:* 拆出；字典数据 GET 保持任意登录可读，
        # dict:read 只控页面入口，dict:write 控增删改）
        ("dict:read",      "system", "read",   "查看基础字典页"),
        ("dict:write",     "system", "write",  "新增/编辑/删除字典项"),
        # AI 接入
        ("ai:admin",       "ai",     "admin",    "AI 接入管理"),
        ("ai:invoke",      "ai",     "invoke",   "AI 调用权限"),
        # AI 生图工作台（仅 admin 自动扩权；业务角色由角色管理页显式分配）
        ("design_image:read",  "design_image", "read",  "查看 AI 生图工作台"),
        ("design_image:write", "design_image", "write", "创建会话、上传图片和提交生成任务"),
        ("design_image:admin", "design_image", "admin", "管理 AI 生图任务与异常"),
        # 客户效果图门户（管理员自动扩权；业务角色由角色管理页显式分配）
        ("customer_image:read", "customer_image", "read", "查看客户效果图门户管理"),
        ("customer_image:write", "customer_image", "write", "创建和撤销客户效果图邀请"),
        ("customer_image:admin", "customer_image", "admin", "管理客户效果图产品模板"),
        # AI 方案对话（仅 admin 自动扩权；业务角色由角色管理页显式分配）
        ("ai_chat:read",  "ai_chat", "read",  "查看 AI 方案对话"),
        ("ai_chat:write", "ai_chat", "write", "创建会话、上传附件和发送消息"),
        ("ai_chat:admin", "ai_chat", "admin", "管理 AI 方案对话配置与异常"),
        # 方舟洞见（2026-07-12 案例库/周会纪要拆独立子域；同日情报三页+AI 工具速递逐页拆分，
        # insight:read 保留给行业情报速览页，internal_read 保留给内部经营报告页）
        ("insight:read",          "insight", "read",          "查看行业情报速览"),
        ("insight:internal_read", "insight", "internal_read", "查看内部经营报告"),
        ("insight:admin",         "insight", "admin",         "信源管理 / 重新生成报告"),
        ("insight_library:read",  "insight", "read",          "查看情报采集库"),
        ("insight_daily:read",    "insight", "read",          "查看行业情报日报"),
        ("insight_ai_tools:read", "insight", "read",          "查看 AI 工具速递"),
        ("insight_case:read",     "insight", "read",          "查看业务员案例库"),
        ("insight_case:write",    "insight", "write",         "上传/编辑案例"),
        ("insight_minutes:read",  "insight", "read",          "查看周会纪要"),
        ("insight_minutes:write", "insight", "write",         "上传/管理周会纪要"),
        ("project_radar:read",    "project_radar", "read",    "查看本人项目雷达"),
        ("project_radar:write",   "project_radar", "write",   "收录与编辑本人项目雷达"),
        ("project_radar:admin",   "project_radar", "admin",   "维护项目雷达字典与全局扫描"),
        ("project_radar:read_all", "project_radar", "read_all", "查看全部项目雷达订阅（数据范围，二期）"),
        # 备货管理（2026-07-12 日报页拆独立码，stock:read 保留给销量备货一览）
        ("cross_border:read", "cross_border", "read", "查看跨境申报核对及报关文件"),
        ("cross_border:write", "cross_border", "write", "导入、复核及生成报关文件"),
        ("devlog:read", "devlog", "read", "查看方舟开发动态（事项、发布账本、待发布清单）"),
        ("factory_inbound:read", "factory_inbound", "read", "查看工厂到货单"),
        ("factory_inbound:write", "factory_inbound", "write", "拍照并核对自己的工厂到货单"),
        ("factory_inbound:admin", "factory_inbound", "admin", "管理工厂到货单与词表"),
        ("stock:read",            "stock",   "read",          "查看销量备货一览"),
        ("stock:write",           "stock",   "write",         "设置安全库存 / AI 生成建议 / 同步小满库存"),
        ("stock:admin",           "stock",   "admin",         "手动触发日报生成 / 调试推送"),
        ("catalog:read",          "catalog", "read",          "查看本地产品和 SKU"),
        ("catalog:write",         "catalog", "write",         "维护本地产品和 SKU"),
        ("commerce_migration:admin", "commerce_migration", "admin", "核验并导入交易目录和历史承接资料"),
        ("commerce_transition:read", "commerce_transition", "read", "查看交易正式办理路线与试点状态"),
        ("commerce_transition:write", "commerce_transition", "write", "维护草稿订单正式办理路线"),
        ("commerce_transition:admin", "commerce_transition", "admin", "管理交易试点门禁和核验回执"),
        ("commerce_shadow:read", "commerce_shadow", "read", "查看交易双路线核对结果"),
        ("commerce_shadow:write", "commerce_shadow", "write", "提交交易独立验证运行"),
        ("commerce_shadow:admin", "commerce_shadow", "admin", "核验交易双路线差异依据"),
        ("inventory:read",        "inventory", "read",        "查看仓库、库存余额、标签和流水"),
        ("inventory:write",       "inventory", "write",       "录入收货、扫码出入库、调库、盘点与门禁核验"),
        ("inventory:print",       "inventory", "print",       "打印二维码标签、库位码与补打换码"),
        ("inventory:admin",       "inventory", "admin",       "维护仓库、库位、期初、盘点审批、调整及冲销"),
        ("stock_daily:read",      "stock",   "read",          "查看安全库存日报"),
        # 半成品订单及库存（尺寸+颜色为共享物料，库存单位g）
        ("semifinished:read",     "semifinished", "read",     "查看半成品列表、订单、库存和流水"),
        ("semifinished:write",    "semifinished", "write",    "维护半成品映射、创建订单和录入入库"),
        ("semifinished:admin",    "semifinished", "admin",    "同步产品解析、调整库存和处理异常"),
        # 生产订单管理（2026-07-12 产品管理/生产看板/工序路线拆独立页面码；
        # production:read 保留给生产订单管理页+流转卡打印，production:admin 保留给工序管理页+操作）
        ("production:read",       "production", "read",       "查看生产订单"),
        ("production:write",      "production", "write",      "创建/编辑生产订单 / 入库录入"),
        ("production:print",      "production", "print",      "生产订单打印工作台"),
        ("production:admin",      "production", "admin",      "工序管理页 / 删除生产订单 / 管理全部订单"),
        # 内贸订单管理（2026-07-27）：与外贸生产订单平行的一套，按数量拆批报工
        ("domestic:read",         "domestic", "read",         "查看内贸订单/产品/客户"),
        ("domestic:write",        "domestic", "write",        "内贸下单/编辑/发货登记"),
        ("domestic:admin",        "domestic", "admin",        "工艺路线映射 / 产品改绑 / 删单 / 撤销他人报工"),
        ("domestic_report:write", "domestic", "write", "内贸订单代报工与撤销报工"),
        ("domestic_skip:write", "domestic", "write", "内贸订单异常跳过与撤销跳过"),
        ("domestic:read_all",     "domestic", "read_all",     "查看全部内贸订单（数据范围）"),
        ("domestic:recharge",     "domestic", "recharge",     "内贸客户充值 / 余额与等级初始化 / 临时调整 / 余额流水"),
        ("domestic:review",       "domestic", "review",       "审核内贸充值/调整申请与优惠价订单"),
        ("domestic_decision:read", "domestic_decision", "read", "内贸经营决策台"),
        ("domestic_decision:read_all", "domestic_decision", "read_all", "全部内贸客户经营范围"),
        ("domestic_followup:read", "domestic_followup", "read", "查看客户跟进"),
        ("domestic_followup:write", "domestic_followup", "write", "录入客户跟进与处理待办"),
        ("domestic_followup:read_all", "domestic_followup", "read_all", "全部客户跟进范围"),
        ("domestic_followup:admin", "domestic_followup", "admin", "客户跟进配置（回访天数/推送接收人/频率）"),
        ("domestic_followup:coordinate", "domestic_followup", "coordinate", "管理客户跟进协作范围与交接"),
        ("domestic_decision_finance:read", "domestic_decision_finance", "read", "内贸经营资金阅读"),
        ("domestic_decision_action:write", "domestic_decision_action", "write", "内贸经营行动记录"),
        ("domestic_decision_report:write", "domestic_decision_report", "write", "内贸经营简报与导出"),
        ("domestic_decision:admin", "domestic_decision", "admin", "内贸分析规则与映射"),
        ("domestic_customer:admin", "domestic", "admin", "管理员可以显示所有客户的操作按钮"),
        ("domestic_quantity_report:write", "domestic", "write", "内贸小程序：输入数量报工模式"),
        ("domestic_unit_report:write",     "domestic", "write", "内贸小程序：逐件二维码报工模式"),
        ("production_product:read",   "production", "read",   "查看产品管理"),
        ("production_dashboard:read", "production", "read",   "查看生产看板"),
        ("production_route:read",     "production", "read",   "查看工序路线"),
        # 订单发票管理（2026-07-12 三个 admin 配置页拆出独立页面码，invoice:admin 保留为操作码）
        ("shipment:read", "shipment", "read", "查看订单发货结算"),
        ("shipment:write", "shipment", "write", "创建及处理发货结算"),
        ("shipment:admin", "shipment", "admin", "核对发货结算异常"),
        ("receipt:read", "receipt", "read", "查看本人订单回款单"),
        ("receipt:write", "receipt", "write", "登记和同步回款单"),
        ("receipt:delete", "receipt", "delete", "删除订单关联回款单"),
        ("receipt:admin", "receipt", "admin", "核对回款同步结果"),
        ("receipt:read_all", "receipt", "read_all", "查看全部回款单（数据范围）"),
        ("sales_return:read", "sales_return", "read", "查看外贸退货单"),
        ("sales_return:write", "sales_return", "write", "创建和生效外贸退货单"),
        ("sales_return:delete", "sales_return", "delete", "删除退货草稿"),
        ("sales_return:admin", "sales_return", "admin", "冲销退货及核实退款执行"),
        ("sales_return:read_all", "sales_return", "read_all", "查看全部退货单（数据范围）"),
        ("sales_return_receiving:write", "sales_return", "write", "退货收货检验及入库核验"),
        ("invoice:read",          "invoice", "read",          "查看订单发票"),
        ("invoice:write",         "invoice", "write",         "创建/编辑订单发票"),
        ("invoice:delete",        "invoice", "delete",        "删除订单发票及关联单据"),
        ("invoice:sync",          "invoice", "sync",          "同步订单发票到小满"),
        # 数据范围码（2026-07-13）：默认可看本人及有效代办授权业务员名下的发票，持有此码放开为全部
        ("invoice:read_all",      "invoice", "read_all",      "查看全部发票（数据范围）"),
        ("invoice:admin",         "invoice", "admin",         "价格配置 / OKKI 同步配置 / 自定义产品管理(操作)"),
        ("invoice_price:read",    "invoice", "read",          "查看价格与产品配置页"),
        ("invoice_price:write",   "invoice", "write",         "维护价格与产品配置"),
        ("invoice_okki:read",     "invoice", "read",          "OKKI 推单设置页菜单（页面数据需 invoice:admin）"),
        ("invoice_repair:read",   "invoice", "read",          "查看回款日期修复页"),
        # 发票录入「仅私海」勾选（2026-07-14）：控勾选框显隐，不控数据安全边界
        ("invoice_private_filter:read", "invoice", "read",    "客户私海筛选（录入页「仅私海」勾选）"),
        # 采购节看板：与展会试戴权限完全独立，入口归属「订单管理」菜单。
        ("festival:read",         "festival", "read",       "查看采购节看板"),
        ("battle_report:read", "battle_report", "read", "查看参与的临时战报"),
        ("battle_report:read_all", "battle_report", "read_all", "查看全部战报明细（无需管理权限）"),
        ("battle_report:write", "battle_report", "write", "填报本人战报目标"),
        ("battle_report:admin", "battle_report", "admin", "管理战报、查看全部订单和更正目标"),
        # 绩效目标管理（2026-10-23）：看板读、目标设置写、指标/推送配置管理
        ("perf_goal:read", "perf_goal", "read", "查看绩效目标看板（范围按角色限定）"),
        ("perf_goal:write", "perf_goal", "write", "设置与调整绩效目标（留痕）"),
        ("perf_goal:admin", "perf_goal", "admin", "绩效指标/推送/AI 配置与报告补发"),
        ("festival_order:read",     "festival_order", "read",     "查看采购节数据明细"),
        ("festival_order:read_all", "festival_order", "read_all", "查看全部采购节订单（数据范围）"),
        # 订单经营智能分析：默认仅本人，read_all 放开全公司/团队/个人筛选。
        ("order_intelligence:read",     "order_intelligence", "read",     "查看订单经营分析（仅本人数据）"),
        ("order_intelligence:read_all", "order_intelligence", "read_all", "查看全部订单经营分析（数据范围）"),
        # 产品风向标（2026-11-18）：read 看公司级产品汇总与本人份额；read_all 放开团队/个人筛选；admin 维护历史品名映射
        ("product_sales:read",     "product_sales", "read",     "产品风向标 · 查看选品风向"),
        ("product_sales_trend:read", "product_sales", "read",   "产品风向标 · 查看趋势与备货"),
        ("product_sales:read_all", "product_sales", "read_all", "查看全部业务员的产品销量份额（数据范围）"),
        ("product_sales:admin",    "product_sales", "admin",    "维护历史品名映射与销量可信度"),
        # 客户售后管理（2026-07-12 售后分析拆独立码；2026-07-14 审核拆 aftersales:review，
        # 支持 仅录单 / 录单+审核 / 仅审核 三档，069 迁移已给存量 write 角色补授 review）
        ("aftersales:read",       "aftersales", "read",       "查看授权范围内售后单"),
        ("aftersales:write",      "aftersales", "write",      "登记、分析、提交、执行和关闭售后单"),
        ("aftersales:review",     "aftersales", "review",     "审核售后单据与证据豁免"),
        ("aftersales:admin",      "aftersales", "admin",      "维护 SOP、重试通知和处理异常售后单"),
        ("aftersales:read_all",   "aftersales", "read_all",   "查看全部售后单"),
        ("aftersales_analytics:read", "aftersales", "read",   "查看售后分析"),
        # 钉钉集成
        ("dingtalk:admin",        "dingtalk", "admin",        "手动发送钉钉消息 / 查看消息与回调日志"),
        # 展会 AI 试戴（2026-07-12 线索台拆 expo_lead:*；同日四个素材页逐页拆分，
        # expo:read 保留给发型库页 + kiosk 素材数据读取，端点仍兼容旧码）
        ("expo:read",             "expo",    "read",          "查看试戴发型库（含 kiosk 素材数据读取）"),
        ("expo:write",            "expo",    "write",         "展位试戴操作(kiosk 设备)"),
        ("expo:admin",            "expo",    "admin",         "发型库话术库维护 / 删除客户数据"),
        ("expo_hair_color:read",  "expo",    "read",          "查看试戴发色库"),
        ("expo_scene:read",       "expo",    "read",          "查看场景示意图"),
        ("expo_script:read",      "expo",    "read",          "查看话术卡库"),
        ("expo_lead:read",        "expo",    "read",          "查看展会线索台"),
        ("expo_lead:write",       "expo",    "write",         "线索操作 / 销售反馈录入"),
        ("expo_store:admin",      "expo",    "admin",         "门店管理"),
        ("expo_store:recharge",   "expo",    "recharge",      "门店额度充值"),
        ("expo_lead:read_all",    "expo_lead", "read_all",    "查看所有门店线索"),
        # 名片管家（2026-08-01 业务员电子名片：leshine.work/card/<slug>/）
        ("card:read",             "card",    "read",          "名片管家：查看业务员/客户档案与询盘"),
        ("card:write",            "card",    "write",         "名片管家：维护档案 / 录纪要 / 处理询盘"),
        # 素材管理（2026-07-12 收藏/统计页拆独立码，asset:read 保留给素材库页+数据操作）
        ("asset:read",            "asset",   "read",          "查看素材库（含预览/下载/收藏操作）"),
        ("asset:write",           "asset",   "write",         "上传素材 / 编辑标签 / 版本迭代"),
        ("asset:delete",          "asset",   "delete",        "删除素材"),
        ("asset:admin",           "asset",   "admin",         "标签维度管理 / 权限设置"),
        ("asset_favorites:read",  "asset",   "read",          "查看我的收藏"),
        ("asset_stats:read",      "asset",   "read",          "查看下载统计"),
        # 色彩管理（2026-07-12 混合色/趋势页拆独立码，color:read 保留给色板数据库页）
        ("color:read",            "color",   "read",          "查看色板数据库"),
        ("color:write",           "color",   "write",         "编辑色号 / 混合色 / 生成色板图"),
        ("color:admin",           "color",   "admin",         "管理竞品监控 / 趋势数据源 / 色板图任务"),
        ("color_blend:read",      "color",   "read",          "查看混合色管理"),
        ("color_trend:read",      "color",   "read",          "查看色彩趋势看板"),
        # 色板库公库/私库 + 色差仪测量（2026-10-27；私库另受客户实时归属约束）
        ("color_library:read",    "color",   "read",          "色板库：查看公库与本人归属客户的私库"),
        ("color_library:write",   "color",   "write",         "色板库：私库新建色板 / 色差仪测量 / 申请纳入公库"),
        ("color_library:admin",   "color",   "admin",         "色板库：维护公库 / 审核私库晋升"),
        # 报表中心（jimureport 集成）
        ("report:read",           "report",  "read",          "查看报表 / 数据大屏"),
        ("report:design",         "report",  "design",        "进入报表设计器 / 编辑报表"),
        ("report:admin",          "report",  "admin",         "管理报表元数据 / 数据源"),
        # 数据概念治理（2026-07-12 图谱/变更历史页拆独立码，governance:read 保留给概念注册表+详情）
        ("governance:read",       "governance", "read",       "查看概念注册表 / 概念详情"),
        ("governance:write",      "governance", "write",      "创建/编辑概念 / 提交审批 / 添加关联"),
        ("governance:admin",      "governance", "admin",      "审批/废弃/回滚/批量导入/删除关联"),
        ("governance_graph:read", "governance", "read",       "查看全景关系图"),
        ("governance_log:read",   "governance", "read",       "查看变更历史"),
        # 培训速递
        ("training:read",         "training",   "read",       "查看培训速递"),
        ("training:write",        "training",   "write",      "发布/编辑自己的培训速递 / AI 提炼 / 上传资料 / 钉钉推送"),
        ("training:admin",        "training",   "admin",      "管理全部培训速递（编辑/下架/删除）"),
        # 任务中心（2026-09-30，个人任务，数据按本人隔离）
        ("task:read",             "task",       "read",       "查看任务中心"),
        ("inkboard:read",         "inkboard",   "read",       "查看个人 Kindle 看板及设备同步"),
        ("inkboard:write",        "inkboard",   "write",      "绑定个人 Kindle、管理备忘与发送消息"),
        ("task:write",            "task",       "write",      "新建/编辑任务、导航悬浮 + 快速建任务、AI 草稿"),
        # 客户机会台
        ("customer:admin", "customer", "admin", "管理本部门范围内的客户、归属和高影响提案"),
        ("customer:manage_dnc", "customer", "manage_dnc", "执行客户禁止联系政策的设置与撤销"),
        ("customer:confirm_material_risk", "customer", "confirm_material_risk", "执行客户重大风险人工确认"),
        ("client_desk:read_all", "client_desk", "read_all", "预留私海团队数据范围，一期不启用"),
        ("customer:read_all", "customer", "read_all", "读取全部统一客户档案数据范围"),
        ("customer_opportunity:read",   "customer_opportunity", "read",   "查看客户机会（本人）"),
        ("customer_opportunity:write",  "customer_opportunity", "write",  "更新机会状态/添加反馈"),
        ("customer_opportunity:import", "customer_opportunity", "import", "ACCIO 导入询盘"),
        ("customer_opportunity:manage", "customer_opportunity", "manage", "管理全部机会/分配/管理未分配"),
        (
            "customer_opportunity:confirm_without_order",
            "customer_opportunity",
            "confirm_without_order",
            "无订单人工确认机会成交",
        ),
        # 外部账号绑定
        ("external_binding:read",  "external_binding", "read",  "查看外部账号绑定"),
        ("external_binding:write", "external_binding", "write", "创建/删除绑定/管理候选"),
        # WhatsApp 同步
        ("whatsapp:read",  "whatsapp", "read",  "查看 WhatsApp 绑定账号/会话/消息"),
        ("whatsapp:write", "whatsapp", "write", "创建绑定/触发同步/解绑账号"),
        ("whatsapp:admin", "whatsapp", "admin", "管理全部 WhatsApp 同步账号"),
        ("whatsapp_translation:write", "whatsapp_translation", "write", "使用 WhatsApp 实时翻译"),
        ("whatsapp_reply:write", "whatsapp_reply", "write", "使用 WhatsApp 销售话术助手"),
        ("whatsapp_translation:admin", "whatsapp_translation", "admin", "管理 WhatsApp 翻译设备与用量"),        # 客户经营雷达
        ("customer_radar:read",   "customer_radar", "read",   "查看客户经营雷达"),
        ("customer_radar:write",  "customer_radar", "write",  "完成/延后/反馈行动"),
        ("customer_radar:manage", "customer_radar", "manage", "管理所有客户档案/手动分配"),
        # 私海客户工作台（PCW）
        ("customer_pcw:read",   "customer_pcw", "read",   "查看私海工作台概览/监控/计划/订单分析"),
        ("customer_pcw:write",  "customer_pcw", "write",  "完成行动/确认监控事件/维护计划改约"),
        ("customer_profile:write", "customer_profile", "write", "客户档案普通字段修订与AI建议审核"),
        ("customer_campaign:admin", "customer_campaign", "admin", "新品/优惠活动创建发布与名单管理"),
        # 智能获客：外部候选发现、联系人完善与企业研究
        ("sales_automation:read",  "sales_automation", "read",  "查看智能获客"),
        ("sales_automation:write", "sales_automation", "write", "创建搜索任务并确认候选客户"),
        ("sales_monid_spend:read", "sales_monid_spend", "read", "查看私海背调 Monid 花费"),
        ("sales_automation:admin", "sales_automation", "admin", "管理获客模型与Agent接入"),
        ("sales_automation:invoke", "sales_automation", "invoke", "Agent领取任务并提交搜索与研究结果"),
        # 公海激活工作台：池内客户七轮人工序列、打卡与升舱
        ("public_reactivation:read",  "public_reactivation", "read",  "查看公海激活工作台"),
        ("public_reactivation:write", "public_reactivation", "write", "审批序列草稿、打卡、升舱"),
        # 客户查重：同事自建获客工具用个人令牌查询账号/邮箱是否已在私海或公海
        ("customer_dedup:read", "customer_dedup", "read", "按社媒账号或邮箱查重客户，查看归属同事姓名"),
        # 客户邮件触达：审核后定时发送开发信；worker 使用独立机器凭证，不具备审批能力
        ("mail_outreach:read",   "mail_outreach", "read",   "查看邮件触达草稿/队列/事件"),
        ("mail_outreach:write",  "mail_outreach", "write",  "生成、编辑、审批和撤销开发信"),
        ("mail_outreach:admin",  "mail_outreach", "admin",  "管理发件邮箱绑定与限额"),
        ("mail_outreach:worker", "mail_outreach", "worker", "邮件发送 Worker 机器凭证"),
        # 企业知识库：平台权限与知识库成员 ACL 双重校验
        ("knowledge:read",   "knowledge", "read",   "查看已授权知识库"),
        ("announcement:read", "announcement", "read", "查看公告和公告周报"),
        ("announcement:write", "announcement", "write", "编辑公告并提交审核"),
        ("announcement:admin", "announcement", "admin", "审核公告、管理类别、成员与推送设置"),
        ("knowledge:write",  "knowledge", "write",  "编辑知识文档并提交审批"),
        ("knowledge:review", "knowledge", "review", "审批知识文档"),
        ("knowledge:admin",  "knowledge", "admin",  "创建知识库并管理成员权限"),
        ("knowledge_ai:write", "knowledge_ai", "write", "使用知识库 AI 优化"),
        ("knowledge_ai:admin", "knowledge_ai", "admin", "管理知识库 AI 优化配置"),
        # MCP 网关(物流录单/查询的入口无关 MCP 服务)
        ("mcp:admin", "mcp", "admin", "发放/吊销 MCP 个人 access token"),
        # 外部站点接入凭证：只管理应用生命周期，不替代 owner 的发票写权限。
        ("integration:admin", "integration", "admin", "管理站点接入凭证"),
        # 运行与自动化中心：读取状态与控制任务严格分离；不提供任意远程命令执行。
        ("fx_settlement:read", "fx_settlement", "read", "查看汇率行情并进行结汇测算"),
        ("fx_settlement:write", "fx_settlement", "write", "生成结汇 AI 策略分析"),
        ("operations:read", "operations", "read", "查看运行服务与定时任务状态"),
        ("operations:admin", "operations", "admin", "立即执行、暂停或恢复本实例定时任务"),
        # AI Agent 任务中心：read_all 仅扩展数据范围，Worker 使用独立机器凭证。
        ("agent_runtime:read", "agent_runtime", "read", "查看本人 AI Agent 任务"),
        ("agent_runtime:write", "agent_runtime", "write", "创建、取消和反馈 AI Agent 任务"),
        ("agent_runtime:read_all", "agent_runtime", "read_all", "查看全部 AI Agent 任务（数据范围）"),
        ("agent_runtime:invoke", "agent_runtime", "invoke", "调用受控 Agent 模型与工具"),
        ("agent_runtime:admin", "agent_runtime", "admin", "管理 Agent Profile、运行时与敏感审计"),
        # 薪资计算。write 与 admin 按**爆炸半径**切：改一个人的档案是 write，
        # 改职级表/规则参数会改全员发薪口径，必须 admin。
        ("salary:read",  "salary", "read",  "查看员工档案/规则参数/工资批次"),
        ("salary:write", "salary", "write", "维护员工档案与部门映射 / 导入考勤社保 / 试算与人工调整"),
        ("salary:admin", "salary", "admin", "改职级表与规则参数 / 锁定解锁工资批次 / 查看解密银行卡"),
        # 小程序功能入口，独立于主站业务权限和内贸报工模式。
        ("mini_export:write", "mini_export", "write", "小程序：外贸报工"),
        ("mini_domestic:write", "mini_domestic", "write", "小程序：内贸报工"),
        ("mini_lookup:read", "mini_lookup", "read", "小程序：订单速查"),
        ("mini_shipping:write", "mini_shipping", "write", "小程序：出库检验"),
        # 发货检验（2026-09-01）：OKKI 出库单打印 → 小程序扫码拍照验货 → 验货单归档
        ("shipping_station:write", "shipping_station", "write", "共用手机发货质检（选择操作人）"),
        ("shipping_inspection:read",  "shipping_inspection", "read",  "查看出库单与验货单"),
        ("shipping_inspection:write", "shipping_inspection", "write", "打印出库单 / 维护验货照片"),
        ("shipping_inspection:delete", "shipping_inspection", "delete", "删除小满待出库单"),
        ("shipping_inspection:admin", "shipping_inspection", "admin", "发货检验模块管理"),
        # read_all 仅扩展出库单数据范围（默认本人 OKKI 客户）；admin 角色由通用补齐逻辑自动授予
        ("shipping_inspection:read_all", "shipping_inspection", "read_all", "查看全部出库单（数据范围）"),
        ("shipping_inspection:inspection_read_all", "shipping_inspection", "inspection_read_all", "查看全部验货单（数据范围）"),
        # 库存色块图工作台（2026-09-14 集成）：三个页面各自独立授权，工作台子站点凭
        # SSO 令牌内的视图清单过滤导航并逐视图校验 API。
        ("colorwork_download:read", "colorwork", "read", "库存色块图-库存图直接下载"),
        ("colorwork_edit:read",     "colorwork", "read", "库存色块图-实时库存图修改"),
        ("colorwork_master:read",   "colorwork", "read", "库存色块图-原始库存图文件"),
    ]
    # upsert：活跃权限 + 已下架权限统一处理，元数据每次启动刷新
    existing_map = {p.code: p for p in db.query(ArkPermission).all()}
    invoice_price_write_created = "invoice_price:write" not in existing_map
    receipt_read_created = "receipt:read" not in existing_map
    customer_media_portal_read_created = "customer_media_portal:read" not in existing_map
    module_counter: dict = {}
    for entry in [(s, 0) for s in seeds] + [(s, 1) for s in LEGACY_SEEDS]:
        (code, module, action, label), legacy = entry
        module_counter[module] = module_counter.get(module, 0) + 1
        meta = dict(
            module=module, action=action, label=label,
            kind=_perm_kind(code, action),
            is_legacy=legacy,
            sort=module_counter[module] * 10,
        )
        perm = existing_map.get(code)
        if perm:
            for k, v in meta.items():
                setattr(perm, k, v)
        else:
            perm = ArkPermission(code=code, **meta)
            existing_map[code] = perm
            db.add(perm)
    db.flush()

    # Existing invoice sync roles can inspect automatically generated receipts,
    # within the same invoice ownership boundary. Manual writes remain explicit.
    if receipt_read_created:
        receipt_perm = existing_map["receipt:read"]
        sync_perm = existing_map["invoice:sync"]
        for (role_id,) in db.query(ArkRolePermission.role_id).filter(ArkRolePermission.permission_id == sync_perm.id).all():
            db.add(ArkRolePermission(role_id=role_id, permission_id=receipt_perm.id))
        db.flush()

    # invoice:admin 原本包含价格维护能力；拆出写权限后为既有价格管理员补授。
    invoice_admin_perm = existing_map.get("invoice:admin")
    invoice_price_write_perm = existing_map.get("invoice_price:write")
    if invoice_price_write_created and invoice_admin_perm and invoice_price_write_perm:
        role_ids = [row[0] for row in db.query(ArkRolePermission.role_id).filter(
            ArkRolePermission.permission_id == invoice_admin_perm.id,
        ).all()]
        for role_id in role_ids:
            link = db.query(ArkRolePermission).filter(
                ArkRolePermission.role_id == role_id,
                ArkRolePermission.permission_id == invoice_price_write_perm.id,
            ).first()
            if not link:
                db.add(ArkRolePermission(role_id=role_id, permission_id=invoice_price_write_perm.id))
        db.flush()

    # 客户素材门户是业务员现有客户工作流的新页面：首次登记权限时，继承已有
    # “本人提成数据范围”业务角色的页面访问能力。API 仍按 OKKI 当前归属过滤，不扩大数据范围。
    if customer_media_portal_read_created:
        portal_read_perm = db.query(ArkPermission).filter(
            ArkPermission.code == "customer_media_portal:read",
        ).first()
        salesperson_perm_ids = [row[0] for row in db.query(ArkPermission.id).filter(
            ArkPermission.code == "commission:self_read",
        ).all()]
        if portal_read_perm and salesperson_perm_ids:
            role_ids = {row[0] for row in db.query(ArkRolePermission.role_id).filter(
                ArkRolePermission.permission_id.in_(salesperson_perm_ids),
            ).all()}
            for role_id in role_ids:
                link = db.query(ArkRolePermission).filter(
                    ArkRolePermission.role_id == role_id,
                    ArkRolePermission.permission_id == portal_read_perm.id,
                ).first()
                if not link:
                    db.add(ArkRolePermission(
                        role_id=role_id,
                        permission_id=portal_read_perm.id,
                    ))
            db.flush()

    # 高爆炸半径权限只能人工授予；启动 seed 不得静默扩大既有 admin 的生产控制权。
    manual_grant_codes = {
        "battle_report:read_all",
        "design_customer:read_all",
        "customer_media:read_all", "customer_media_portal:read_all", "customer_media_account:read_all",
        "invoice:delete", "receipt:delete",
        "domestic_decision:read", "domestic_decision:read_all", "domestic_decision:admin",
        "domestic_decision_finance:read", "domestic_decision_action:write", "domestic_decision_report:write",
        "mini_export:write", "mini_domestic:write", "mini_lookup:read", "mini_shipping:write",
        "domestic_customer:admin", "domestic_report:write", "domestic_skip:write",
        "operations:admin",
        "customer_opportunity:confirm_without_order",
        "customer:manage_dnc",
        "customer:confirm_material_risk",
        "customer:read_all",
        "product_sales_trend:read",
        "shipping_inspection:inspection_read_all",
        "domestic_followup:read_all", "domestic_followup:admin", "domestic_followup:coordinate",
    }
    # 给 admin 角色补齐一般非 legacy 权限（跳过已下架和显式授权项）。
    admin_role_id = db.query(ArkRole.id).filter(ArkRole.name == "admin").scalar()
    if admin_role_id is not None:
        # Order review shares this transaction's authority lock. Read the role's
        # grants once so startup lock duration does not grow by two trips per code.
        granted_ids = {row[0] for row in db.query(ArkRolePermission.permission_id)
                       .filter(ArkRolePermission.role_id == admin_role_id)}
        default_ids = {existing_map[code].id for code, _, _, _ in seeds if code not in manual_grant_codes}
        db.add_all(ArkRolePermission(role_id=admin_role_id, permission_id=permission_id)
                   for permission_id in sorted(default_ids - granted_ids))
    db.commit()


# ── Refresh Token ─────────────────────────────────────

def refresh_access_token(db: Session, refresh_token_plain: str) -> tuple:
    """
    用 refresh_token 换取新的 access_token。
    返回 (new_access_token, user_info_dict)。
    失败抛 InvalidCredentialsException。
    """
    token_hash = hash_token(refresh_token_plain)
    rt_record = (
        db.query(ArkRefreshToken)
        .filter(
            ArkRefreshToken.token_hash == token_hash,
            ArkRefreshToken.revoked_at.is_(None),
        )
        .first()
    )

    if not rt_record:
        raise InvalidCredentialsException("Refresh Token 无效")

    if rt_record.expires_at < beijing_now():
        raise InvalidCredentialsException("Refresh Token 已过期")

    user = db.query(ArkUser).filter(
        ArkUser.id == rt_record.user_id,
        ArkUser.is_active.is_(True),
        ArkUser.deleted_at.is_(None),
    ).first()

    if not user:
        raise InvalidCredentialsException("用户不存在或已禁用")

    roles = get_user_roles(user)
    permissions = get_user_permissions(user)

    at_payload = {
        "sub": str(user.id),
        "username": user.username,
        "roles": roles,
        "permissions": permissions,
        "must_change_password": user.must_change_password,
    }
    access_token = create_access_token(at_payload)

    user_info = {
        "id": user.id,
        "username": user.username,
        "real_name": user.real_name,
        "email": user.email,
        "phone": user.phone,
        "avatar_url": user.avatar_url,
        "roles": roles,
        "permissions": permissions,
        "must_change_password": bool(user.must_change_password),
    }

    return access_token, user_info


def logout_user(db: Session, refresh_token_plain: str | None) -> None:
    """注销：标记 refresh_token 为已撤销。"""
    if not refresh_token_plain:
        return
    token_hash = hash_token(refresh_token_plain)
    rt_record = (
        db.query(ArkRefreshToken)
        .filter(ArkRefreshToken.token_hash == token_hash)
        .first()
    )
    if rt_record:
        rt_record.revoked_at = beijing_now()
        db.commit()


# ── 异常类 ────────────────────────────────────────────
class InvalidCredentialsException(Exception):
    pass


class AccountLockedException(Exception):
    pass


class AccountDisabledException(Exception):
    pass
