"""pytest 公共 fixtures：内存 SQLite 数据库 + 预填充数据"""

import pytest
import sqlite3
from datetime import date
from decimal import Decimal

from sqlalchemy import create_engine, event, text, BigInteger, Integer
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy.engine import Engine

from app.core.database import Base
from app.models.employee import EmployeeAttributeHistory, SupervisorRelationHistory
from app.models.customer import CustomerCommissionSnapshot
from app.models.commission import (
    SyncedPayment, CommissionBatch, CommissionDetail, PaymentCommissionStatus,
)
from app.design.models import (
    DesignDesigner, DesignScheduleRequest, DesignScheduleTask,
    DesignUnavailableDate, DesignCapacityConfig, DesignAuditLog,
    DesignRequestSeq, DesignRequestAttachment,
)
# auth 模型必须显式导入：aftersales 等表有 FK 指向 ark_users，单跑某个测试文件时
# 若无其他文件先导入 auth，create_all 报 NoReferencedTableError（2026-07-13 对抗性审查 J1）
from app.auth import models as _auth_models  # noqa: F401
from app.asset import models as _asset_models  # noqa: F401
# 内贸表 FK 指向 process / process_route（app.production）与 ark_users，同理需显式导入；
# production 自身的进度表又 FK 到 ark_production_order_items（app.stock），一并带上
from app.stock import models as _stock_models  # noqa: F401
from app.production import models as _production_models  # noqa: F401
from app.domestic import models as _domestic_models  # noqa: F401
from app.domestic import shipment_models as _domestic_shipment_models  # noqa: F401
# 跟进表 FK 指向内贸客户、发货批次与 ark_users，显式导入保证单跑测试文件时 create_all 覆盖到
from app.domestic_followup import models as _domestic_followup_models  # noqa: F401
from app.domestic_followup import collaboration_models as _domestic_followup_collab_models  # noqa: F401
from app.domestic_followup import insight_models as _domestic_followup_insight_models  # noqa: F401
from app.domestic_followup import template_models as _domestic_followup_template_models  # noqa: F401
from app.domestic_followup import prep_models as _domestic_followup_prep_models  # noqa: F401
from app.design_image import models as _design_image_models  # noqa: F401
from app.ai_chat import models as _ai_chat_models  # noqa: F401
from app.sales_automation import models as _sales_automation_models  # noqa: F401
from app.factory_inbound import models as _factory_inbound_models  # noqa: F401  单跑测试时库存钩子会查入库批次表
from app.factory_inbound import batch_models as _factory_inbound_batch_models  # noqa: F401
from app.insight import models as _insight_models  # noqa: F401
from app.project_radar import models as _project_radar_models  # noqa: F401
from app.customer_media import models as _customer_media_models  # noqa: F401
from app.agent_runtime import models as _agent_runtime_models  # noqa: F401
from app.semifinished import models as _semifinished_models  # noqa: F401
# 发货检验表 FK 只在模块内（photos→inspections），但 submitted_by/created_by 逻辑上
# 指向 ark_users（无 FK 约束），显式导入保证单跑测试文件时 create_all 覆盖到
from app.shipping_inspection import models as _shipping_inspection_models  # noqa: F401
from app.shipping_inspection import waybill_photo_models as _waybill_photo_models  # noqa: F401
from app.whatsapp_translation import models as _whatsapp_translation_models  # noqa: F401
# 邮件触达表 FK 指向 ark_users / ark_customer_*，显式导入保证单跑测试文件时 create_all 覆盖到
from app.mail_outreach import models as _mail_outreach_models  # noqa: F401
# 物流跟踪表是 PCW 运单关联的 FK 目标，显式导入保证单跑测试文件时 create_all 覆盖到
from app.tracking import models as _tracking_models  # noqa: F401
from app.whatsapp import models as _whatsapp_models  # noqa: F401
# 客户域表是 PCW 各表的主要 FK 目标，显式导入保证单跑测试文件时 create_all 覆盖到
from app.customer import models as _customer_models  # noqa: F401
# 私海客户工作台（PCW）表 FK 指向 ark_customer_* / ark_users / shipment_tracking
from app.customer import pcw_models as _pcw_models  # noqa: F401
from app.invoice import models as _invoice_models, settlement_models as _settlement_models  # noqa: F401
from app.invoice_shipping import models as _invoice_shipping_models  # noqa: F401
from app.receipt import models as _receipt_models  # noqa: F401
# sys_dict 供术语表（whatsapp_glossary_*）检索使用
from app.system import models as _system_models  # noqa: F401
from app.task import models as _task_models  # noqa: F401
# 绩效目标表 FK 指向 ark_users，显式导入保证单跑测试文件时 create_all 覆盖到
from app.perf_goal import models as _perf_goal_models  # noqa: F401
from app.sales_return import models as _sales_return_models  # noqa: F401
# 色板库 FK 指向 ark_customer_accounts / ark_color_palette，显式导入保证 create_all 覆盖到
from app.color import models as _color_models  # noqa: F401
from app.color import swatch_library_models as _color_library_models  # noqa: F401
from app.qr_inventory import models as _qr_inventory_models  # noqa: F401


# SQLite 不支持 BIGINT 自增，编译时替换为 INTEGER
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.dialects.mysql import LONGTEXT, MEDIUMTEXT

@compiles(BigInteger, "sqlite")
def _compile_big_int_sqlite(type_, compiler, **kw):
    return "INTEGER"

# SQLite 没有 LONGTEXT/MEDIUMTEXT 这些 MySQL 扩展类型,用 TEXT 兜底
@compiles(LONGTEXT, "sqlite")
def _compile_longtext_sqlite(type_, compiler, **kw):
    return "TEXT"

@compiles(MEDIUMTEXT, "sqlite")
def _compile_mediumtext_sqlite(type_, compiler, **kw):
    return "TEXT"


@event.listens_for(Engine, "connect")
def _register_ark_collation(dbapi_conn, _record):
    if isinstance(dbapi_conn, sqlite3.Connection):
        # MySQL has this collation on every connection; SQLite needs a test equivalent.
        dbapi_conn.create_collation(
            "utf8mb4_unicode_ci",
            lambda a, b: (a.casefold() > b.casefold()) - (a.casefold() < b.casefold()),
        )


@pytest.fixture
def engine():
    """创建内存 SQLite 引擎，附加一个 schema 模拟跨库查询"""
    # StaticPool + check_same_thread=False 让 FastAPI TestClient 的工作线程
    # 与测试线程共享同一个内存库连接；普通 service 测试行为不变。
    eng = create_engine(
        "sqlite:///:memory:",
        echo=False,
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    # SQLite 不支持 schema，用 ATTACH 模拟业务库
    @event.listens_for(eng, "connect")
    def _attach(dbapi_conn, _rec):
        dbapi_conn.execute("ATTACH DATABASE ':memory:' AS lsordertest")

    # SQLite 的 index 是全局命名空间(MySQL 是表内),Base 里多张表共用 "idx_status" 这类名字
    # 会在 create_all 时撞名。仅在测试态把同名 index 在 metadata 层去重(只留首次出现的那个),
    # 不影响生产模型,也不需要 alembic 迁移。
    _seen_index_names: set[str] = set()
    for table in Base.metadata.tables.values():
        for idx in list(table.indexes):
            if idx.name in _seen_index_names:
                table.indexes.discard(idx)
            else:
                _seen_index_names.add(idx.name)

    Base.metadata.create_all(eng)

    # Revision245 installs a fail-closed legacy policy. Match that installation
    # state in ORM-only test databases; local fixtures explicitly attest local.
    from app.commerce_transition.models import PlatformPolicy
    with eng.begin() as conn:
        conn.execute(PlatformPolicy.__table__.insert().values(id=1, phase='legacy_only'))

    # 镜像迁移 175 的种子：任何已迁移数据库都存在授权屏障行；
    # 不经过 alembic 的 create_all 测试库需要同样的初始状态。
    with eng.connect() as conn:
        conn.execute(text("INSERT INTO ark_order_portal_auth_barriers (code, version) VALUES ('authority', 1)"))
        conn.commit()

    # 在 lsordertest schema 中创建业务库表
    with eng.connect() as conn:
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS lsordertest.user_basic (
                user_id TEXT PRIMARY KEY,
                full_name TEXT,
                nickname TEXT,
                user_mobile TEXT
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS lsordertest.customer_info (
                company_id TEXT PRIMARY KEY,
                company_name TEXT,
                country_name TEXT,
                origin_name TEXT,
                archive_type TEXT,
                trail_status_name TEXT,
                owner_user_ids TEXT
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS lsordertest.customer_contacts (
                id INTEGER PRIMARY KEY,
                company_id TEXT,
                customer_id TEXT,
                name TEXT,
                email TEXT,
                tel TEXT,
                is_main INTEGER
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS lsordertest.okki_orders (
                order_id TEXT PRIMARY KEY,
                order_no TEXT,
                name TEXT,
                company_id TEXT,
                amount_usd REAL,
                user_id TEXT,
                custom_fields TEXT,
                account_date TEXT,
                trail TEXT,
                status TEXT,
                status_name TEXT,
                departments TEXT
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS lsordertest.okki_receipts (
                cash_collection_id TEXT PRIMARY KEY,
                cash_collection_no TEXT,
                collection_date TEXT,
                type TEXT,
                amount_usd REAL,
                service_fee_amount_usd REAL,
                exchange_rate REAL,
                real_amount_rmb REAL,
                order_id TEXT,
                company_id TEXT,
                order_no TEXT,
                company_name TEXT
            )
        """))
        # 发货检验：OKKI 出库单只读镜像（字段用 outbound_service 候选映射的首选名）
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS lsordertest.okki_outbound_records (
                id TEXT PRIMARY KEY,
                outbound_no TEXT,
                outbound_date TEXT,
                customer_name TEXT,
                owner_name TEXT
            )
        """))
        conn.execute(text("""
            CREATE TABLE IF NOT EXISTS lsordertest.okki_outbound_record_items (
                id TEXT PRIMARY KEY,
                outbound_record_id TEXT,
                product_name TEXT,
                quantity REAL,
                unit TEXT,
                spec TEXT,
                sku TEXT
            )
        """))
        conn.execute(text("""
            INSERT OR IGNORE INTO lsordertest.okki_outbound_records
            (id, outbound_no, outbound_date, customer_name, owner_name)
            VALUES
            ('OB001', 'CK2026001', '2026-10-05', '客户甲', '王小二'),
            ('OB002', 'CK2026002', '2026-10-06', '客户乙', '李小三')
        """))
        conn.execute(text("""
            INSERT OR IGNORE INTO lsordertest.okki_outbound_record_items
            (id, outbound_record_id, product_name, quantity, unit, spec, sku)
            VALUES
            ('IT001', 'OB001', '假发头套A', 10, '件', '20inch', 'SKU-A'),
            ('IT002', 'OB001', '发片B', 5, '件', '14inch', 'SKU-B'),
            ('IT003', 'OB002', '假发头套C', 2, '件', '22inch', 'SKU-C')
        """))
        conn.commit()

    return eng


@pytest.fixture
def db(engine):
    """提供事务隔离的 Session，测试结束后回滚"""
    Session = sessionmaker(bind=engine)
    session = Session()
    yield session
    session.rollback()
    session.close()


@pytest.fixture
def seed_employees(db):
    """预填充：员工属性 + 主管关系"""
    # 业务员 SP001 - 开发
    db.add(EmployeeAttributeHistory(
        employee_id="SP001", attribute_type="develop",
        effective_start=date(2025, 1, 1), is_current=True,
    ))
    # 业务员 SP002 - 分配
    db.add(EmployeeAttributeHistory(
        employee_id="SP002", attribute_type="distribute",
        effective_start=date(2025, 1, 1), is_current=True,
    ))
    # 主管 SV001 - 开发
    db.add(EmployeeAttributeHistory(
        employee_id="SV001", attribute_type="develop",
        effective_start=date(2025, 1, 1), is_current=True,
    ))
    # 主管 SV002 - 分配
    db.add(EmployeeAttributeHistory(
        employee_id="SV002", attribute_type="distribute",
        effective_start=date(2025, 1, 1), is_current=True,
    ))

    # SP001 的主管是 SV001
    db.add(SupervisorRelationHistory(
        salesperson_id="SP001", supervisor_id="SV001",
        effective_start=date(2025, 1, 1), is_current=True,
    ))
    # SP002 的主管是 SV002
    db.add(SupervisorRelationHistory(
        salesperson_id="SP002", supervisor_id="SV002",
        effective_start=date(2025, 1, 1), is_current=True,
    ))
    db.flush()


@pytest.fixture
def seed_business_data(db):
    """预填充：业务库数据（员工、客户、订单、回款）"""
    conn = db.get_bind().raw_connection()
    cur = conn.cursor()

    # 业务库员工
    cur.execute("""
        INSERT OR IGNORE INTO lsordertest.user_basic (user_id, full_name)
        VALUES ('SP001', '张三'), ('SP002', '李四'), ('SV001', '王主管'), ('SV002', '赵主管')
    """)

    # 业务库客户
    cur.execute("""
        INSERT OR IGNORE INTO lsordertest.customer_info (company_id, company_name)
        VALUES ('CUST001', '客户A'), ('CUST002', '客户B'), ('CUST003', '客户C')
    """)

    # 业务库订单 —— 用 raw cursor 避免 text() 解析 JSON 中的 :24925 为绑定参数
    cur.execute("""
        INSERT OR IGNORE INTO lsordertest.okki_orders
        (order_id, order_no, company_id, amount_usd, user_id, account_date, custom_fields, status, status_name, departments)
        VALUES
        ('ORD001', 'NO001', 'CUST001', 10000, 'SP001', '2026-03-15',
         '{"22595163468": "是", "691123983470": "定制品"}', '13972831656', NULL,
         '{"id":24925}'),
        ('ORD002', 'NO002', 'CUST002', 5000, 'SP002', '2026-03-20',
         '{"22595163468": "是", "691123983470": "定制品"}', '13972831654', '已结清',
         '{"id":24926}'),
        ('ORD003', 'NO003', 'CUST003', 8000, 'SP001', '2026-04-01',
         '{}', '999', NULL, '{}')
    """)

    # 业务库回款
    cur.execute("""
        INSERT OR IGNORE INTO lsordertest.okki_receipts
        (cash_collection_id, collection_date, amount_usd, service_fee_amount_usd, exchange_rate, real_amount_rmb, order_id, company_id, order_no, company_name)
        VALUES
        ('PAY001', '2026-04-01', 3000.00, 30.00, 7.120000, 21360.00, 'ORD001', 'CUST001', 'NO001', '客户A'),
        ('PAY002', '2026-04-05', 2000.00, 20.00, 7.130000, 14260.00, 'ORD001', 'CUST001', 'NO001', '客户A'),
        ('PAY003', '2026-04-10', 5000.00, 50.00, 7.140000, 35700.00, 'ORD002', 'CUST002', 'NO002', '客户B'),
        ('PAY004', '2026-04-15', 4000.00, 40.00, 7.150000, 28600.00, 'ORD003', 'CUST003', 'NO003', '客户C')
    """)
    conn.commit()
    conn.close()


@pytest.fixture
def seed_complete_snapshot(db, seed_employees):
    """预填充：CUST001 的完整归属快照（SP001-开发, SV001-开发 → 双开发）"""
    db.add(CustomerCommissionSnapshot(
        customer_id="CUST001",
        first_order_id="ORD001",
        first_order_date=date(2026, 3, 15),
        salesperson_id="SP001",
        salesperson_attribute="develop",
        salesperson_rate=Decimal("0.0200"),
        supervisor_id="SV001",
        supervisor_attribute="develop",
        supervisor_rate=Decimal("0.0150"),
        is_complete=True,
        is_current=True,
        source="auto",
    ))
    # CUST002: SP002-分配, SV002-分配
    db.add(CustomerCommissionSnapshot(
        customer_id="CUST002",
        first_order_id="ORD002",
        salesperson_id="SP002",
        salesperson_attribute="distribute",
        salesperson_rate=Decimal("0.0200"),
        supervisor_id="SV002",
        supervisor_attribute="distribute",
        supervisor_rate=Decimal("0.0100"),
        is_complete=True,
        is_current=True,
        source="auto",
    ))
    db.flush()


@pytest.fixture
def seed_synced_payments(db):
    """预填充：已同步的回款"""
    for pid, oid, cid, pdate, amt in [
        ("PAY001", "ORD001", "CUST001", date(2026, 4, 1), Decimal("3000.00")),
        ("PAY002", "ORD001", "CUST001", date(2026, 4, 5), Decimal("2000.00")),
        ("PAY003", "ORD002", "CUST002", date(2026, 4, 10), Decimal("5000.00")),
    ]:
        db.add(SyncedPayment(
            payment_id=pid, order_id=oid, customer_id=cid,
            payment_date=pdate, payment_amount=amt,
            service_fee=Decimal("0.00"),
        ))
    db.flush()


@pytest.fixture
def seed_draft_batch(db):
    """预填充：一个 draft 状态的批次"""
    batch = CommissionBatch(
        batch_name="2026-Q2",
        period_type="quarterly",
        period_start=date(2026, 4, 1),
        period_end=date(2026, 6, 30),
        status="draft",
    )
    db.add(batch)
    db.flush()
    return batch


@pytest.fixture
def seed_designer(db):
    """预填充：一名启用状态的设计师，返回 id"""
    d = DesignDesigner(name="测试设计师", is_active=True)
    db.add(d)
    db.flush()
    return d
