"""环境变量配置（Pydantic Settings）"""

from datetime import date
import json
import re
from pathlib import Path
import string
import sys
from typing import Annotated, Literal
from urllib.parse import quote_plus

from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings
from functools import lru_cache


_JWT_DEFAULT_PLACEHOLDER = "change-this-to-a-random-64-char-secret-in-production"
_BACKEND_DIR = Path(__file__).resolve().parents[2]
_PositiveInt = Annotated[int, Field(gt=0)]
_PublicPoolQuota = Annotated[int, Field(gt=0, le=100)]


class Settings(BaseSettings):
    # The database pilot controls ingestion and manual viewing. Automation is separate.
    ALIBABA_FEED_AUTOMATION_ENABLED: bool = False
    ALIBABA_FEED_MAX_OBSERVATION_AGE_HOURS: Annotated[int, Field(gt=0, le=168)] = 30
    ALIBABA_FEED_MAX_BODY_BYTES: Annotated[int, Field(gt=0)] = 10 * 1024 * 1024
    ALIBABA_FEED_MAX_COMPRESSED_BYTES: Annotated[int, Field(gt=0)] = 2 * 1024 * 1024
    ALIBABA_FEED_MAX_RATIO: Annotated[int, Field(gt=0)] = 100
    ALIBABA_FEED_MAX_RECORDS: Annotated[int, Field(gt=0)] = 1000
    ALIBABA_FEED_MAX_MESSAGES: Annotated[int, Field(gt=0)] = 50000
    ALIBABA_FEED_MAX_MESSAGES_PER_RECORD: Annotated[int, Field(gt=0)] = 5000
    ALIBABA_FEED_MAX_MESSAGE_BYTES: Annotated[int, Field(gt=0)] = 65536
    ALIBABA_FEED_SOURCE_PENDING_LIMIT: Annotated[int, Field(gt=0)] = 2
    ALIBABA_FEED_SOURCE_REQUESTS_PER_MINUTE: Annotated[int, Field(gt=0)] = 10
    ALIBABA_FEED_LEASE_SECONDS: Annotated[int, Field(ge=10, le=3600)] = 120
    # Private-sea assistant remains opt-in until the offline pilot is accepted.
    CLIENT_DESK_ENABLED: bool = False
    CLIENT_DESK_SALESPERSON_ACCESS_ENABLED: bool = False
    # 公海激活工作台：默认关闭，试点通过后再由配置打开延误扫描。
    PUBLIC_REACTIVATION_ENABLED: bool = False
    CLIENT_DESK_PILOT_USER_IDS: list[int] = Field(default_factory=list)
    CLIENT_DESK_NONWORKDAY_USER_IDS: list[int] = Field(default_factory=list)
    CLIENT_DESK_PRESET_NAME: str = "client_desk_daily"
    # 私海 B 轨（未绑定线索）：默认全关；TM 独立于 ALIBABA_FEED_AUTOMATION_ENABLED（U-D5）
    CLIENT_DESK_UNLINKED_ENABLED: bool = False
    CLIENT_DESK_UNLINKED_TM_ENABLED: bool = False
    CLIENT_DESK_UNLINKED_WA_ENABLED: bool = False
    CLIENT_DESK_UNLINKED_PRESET_NAME: str = "client_desk_unlinked"
    CLIENT_DESK_UNLINKED_DAILY_QUOTA: Annotated[int, Field(ge=0, le=100)] = 20
    CLIENT_DESK_UNLINKED_WEEKLY_REPORT_ENABLED: bool = False
    CLIENT_DESK_ALLOWED_PROVIDER_IDS: list[int] = Field(default_factory=list)
    CLIENT_DESK_REPORT_ENABLED: bool = True
    CLIENT_DESK_REPORT_SECRET: str = Field(default="", repr=False)
    CLIENT_DESK_ORIGIN: str = ""
    CLIENT_DESK_RULES: dict = Field(default_factory=dict)
    CLIENT_DESK_CALENDAR: dict = Field(default_factory=dict)
    # Enable the worker only on the Beijing backend; provider calls are opt-in.
    PRIVATE_RESEARCH_TOOLS_WORKER_ENABLED: bool = False
    PRIVATE_RESEARCH_MAIGRET_ENABLED: bool = False
    PRIVATE_RESEARCH_MAIGRET_TOKEN: str = Field(default="", repr=False)
    PRIVATE_RESEARCH_MONID_ENABLED: bool = False
    PRIVATE_RESEARCH_MONID_API_KEY: str = Field(default="", repr=False)
    PRIVATE_RESEARCH_EGRESS_PROXY: str = Field(default="", repr=False)
    PRIVATE_RESEARCH_MONID_BUDGET_MICROUSD: Annotated[int, Field(gt=0, le=150000)] = 150000
    COMMERCE_PHASE: Literal['legacy_only', 'transition', 'local_only'] | None = None
    COMMERCE_RECEIVING_ENTITY_KEY: str = 'leshine'
    COMMERCE_BANK_CHANNEL: str = 'bank_statement'
    COMMERCE_SHADOW_ENABLED: bool = False
    COMMERCE_SHADOW_DATABASE_URL: str = Field(default='', repr=False)
    COMMERCE_SHADOW_WORKER_ENABLED: bool = False
    COMMERCE_SHADOW_EXECUTION_ONLY: bool = False
    # Customer ordering portal stays off until isolated acceptance and tenant configuration.
    PORTAL_ENABLED: bool = False
    PORTAL_WRITES_ENABLED: bool = False
    PORTAL_INVOICE_ENABLED: bool = False
    PORTAL_SITE_CODE: str = "leshine"
    PORTAL_OKKI_NAMESPACE: str = ""  # Exact source_account_key of the configured Ark OKKI mirror.
    PORTAL_ORIGIN: str = ""
    PORTAL_TRUSTED_PROXY_IPS: list[str] = Field(default_factory=list)
    PORTAL_CSRF_KEYS: dict[str, str] = Field(default_factory=dict, repr=False)
    PORTAL_CSRF_KEY_VERSION: str = "v1"
    PORTAL_AUTH_SECRET: str = Field(default="", repr=False)
    PORTAL_MAIL_KEYS: dict[str, str] = Field(default_factory=dict, repr=False)
    PORTAL_MAIL_KEY_VERSION: str = "v1"
    PORTAL_SESSION_IDLE_MINUTES: Annotated[int, Field(ge=5, le=120)] = 30
    PORTAL_SESSION_HOURS: Annotated[int, Field(ge=1, le=24)] = 12
    PORTAL_OTP_MINUTES: Annotated[int, Field(ge=1, le=15)] = 10
    PORTAL_INVITATION_HOURS: Annotated[int, Field(ge=1, le=168)] = 72
    PORTAL_INVENTORY_MAX_AGE_SECONDS: Annotated[int, Field(ge=1, le=3600)] = 120
    PORTAL_LOCK_WAIT_SECONDS: Annotated[int, Field(ge=1, le=30)] = 5  # InnoDB row waits, not a whole-request deadline.
    # Attest importer clock/refresh semantics and count units before enabling real stock.
    PORTAL_INVENTORY_OBSERVED_COLUMN: str = ""  # Supported source: okki_inventory.synced_at.
    PORTAL_INVENTORY_SOURCE_TIMEZONE: str = ""  # Asia/Shanghai or UTC for naive source timestamps.
    PORTAL_INVENTORY_UNIT_BY_SKU: dict[str, str] = Field(default_factory=dict)  # "product_id:sku_id": "piece" / "g" / "set".
    PORTAL_MAX_ORDER_AMOUNT: str = "100000.00"
    PORTAL_NOTIFICATION_ENABLED: bool = False
    PORTAL_OUTBOUND_WORKER_ENABLED: bool = False
    PORTAL_OUTBOUND_WORKER_ACTOR_ID: Annotated[int, Field(ge=0)] = 0
    PORTAL_EMPLOYEE_ORIGIN: str = ""
    PORTAL_MAIL_ENABLED: bool = False
    PORTAL_MAIL_SENDER: str = ""
    PORTAL_SMTP_HOST: str = ""
    PORTAL_SMTP_PORT: Annotated[int, Field(ge=1, le=65535)] = 465
    PORTAL_SMTP_USERNAME: str = ""
    PORTAL_SMTP_PASSWORD: str = Field(default="", repr=False)
    # Internal DingTalk group robot for new portal requests and issued PIs; empty disables it.
    PORTAL_DINGTALK_WEBHOOK_URL: str = Field(default="", repr=False)
    PORTAL_DINGTALK_WEBHOOK_SECRET: str = Field(default="", repr=False)

    TRANSACTION_MODE: Literal["legacy", "local"] = "legacy"
    PRESALE_SETTLEMENT_ENABLED: bool = False
    PRESALE_DELIVERY_ENABLED: bool = False
    OKKI_PRESALE_WAREHOUSE_ID: int | None = None

    # Object storage is enabled per domain only after its migration is verified.
    COS_BUCKET: str = ""
    COS_REGION: str = "ap-beijing"
    COS_SECRET_ID: str = Field(default="", repr=False)
    COS_SECRET_KEY: str = Field(default="", repr=False)
    COS_SECURITY_TOKEN: str = Field(default="", repr=False)
    COS_KEY_PREFIX: str = "ark/production"
    COS_ENABLED_DOMAINS: list[str] = []
    COS_MANAGED_DOMAINS: list[str] = []
    COS_SIGN_TTL_SECONDS: Annotated[int, Field(ge=30, le=900)] = 300
    COS_REQUEST_TIMEOUT_SECONDS: Annotated[int, Field(ge=5, le=120)] = 30
    COS_CACHE_ROOT: str = str(_BACKEND_DIR / "data" / "cos-cache")
    COS_INSTANCE_ID: str = ""
    COS_WORKER_ENABLED: bool = False
    COS_LOCAL_OWNER: str = "office"
    COS_CACHE_MAX_BYTES: int = 2 * 1024 * 1024 * 1024

    # ── 应用环境 ──────────────────────────────────────────
    APP_ENV: str = "development"  # development / production
    AI_GATEWAY_MAX_OUTPUT_TOKENS: Annotated[int, Field(gt=0, le=4096)] = 4096
    AI_GATEWAY_TIMEOUT_SEC: Annotated[int, Field(gt=0, le=60)] = 60

    # ── 提成系统数据库（读写）──────────────────────────────
    COMMISSION_DB_HOST: str = "localhost"
    COMMISSION_DB_PORT: int = 3306
    COMMISSION_DB_USER: str = "commission"
    COMMISSION_DB_PASSWORD: str = "changeme"
    COMMISSION_DB_NAME: str = "commission_db"

    # ── 业务数据库（只读，同一RDS实例，跨库查询）────────────
    BUSINESS_DB_NAME: str = "lsordertest"

    # ── DHL API ──────────────────────────────────────────
    DHL_API_USERNAME: str = ""
    DHL_API_PASSWORD: str = ""
    DHL_API_ENV: str = "test"

    # ── FedEx API ────────────────────────────────────────
    FEDEX_CLIENT_ID: str = ""
    FEDEX_CLIENT_SECRET: str = ""
    FEDEX_SANDBOX: str = "false"

    # Carrier creation uses a separate FedEx project from tracking.
    SHIPPING_SANDBOX: bool = True
    SHIPPING_DECLARATION_PROFILES: list[dict] = Field(default_factory=list, repr=False)
    DHL_DPS_C_ENABLED: bool = False
    DHL_DPS_D_ENABLED: bool = False
    DHL_DPS_9610_ENABLED: bool = False
    FEDEX_DECLARATION_ENABLED: bool = False
    DHL_DPS_CONSUMER_CODE: str = Field(default="", repr=False)
    DHL_DPS_KEY: str = Field(default="", repr=False)
    FEDEX_DECLARATION_SANDBOX_ACCOUNT: str = Field(default="", repr=False)
    FEDEX_DECLARATION_APP_ID: str = Field(default="", repr=False)
    FEDEX_DECLARATION_APP_KEY: str = Field(default="", repr=False)
    FEDEX_DECLARATION_APP_SECRET: str = Field(default="", repr=False)
    FEDEX_DECLARATION_SENDER: str = Field(default="", repr=False)
    FEDEX_DECLARATION_SHIPPER_SCC: str = Field(default="", repr=False)
    FEDEX_DECLARATION_SHIPPER_CUSTOMS_CODE: str = Field(default="", repr=False)
    SHIPPING_FEDEX_CLIENT_ID: str = Field(default="", repr=False)
    SHIPPING_FEDEX_CLIENT_SECRET: str = Field(default="", repr=False)
    SHIPPING_FEDEX_ACCOUNT: str = Field(default="", repr=False)
    SHIPPING_DHL_ACCOUNT: str = Field(default="", repr=False)
    SHIPPING_DHL_9610_ACCOUNT: str = Field(default="", repr=False)
    SHIPPING_DHL_9610_ENABLED: bool = False
    SHIPPING_SHIPPER: dict[str, str] = Field(default_factory=dict, repr=False)
    PRINT_SERVER_KEY: str = Field(default="", repr=False)
    PRINT_DHL_KEY: str = Field(default="", repr=False)
    PRINT_FEDEX_KEY: str = Field(default="", repr=False)

    # ── 顺丰丰桥 API（路由查询，OAuth2）─────────────────
    SF_PARTNER_ID: str = ""   # 顾客编码
    SF_CHECKWORD: str = ""    # 校验码（沙箱与生产不同）
    SF_SANDBOX: str = "true"  # 接口上线前只能调沙箱

    # ── 轮询配置 ─────────────────────────────────────────
    TRACKING_POLL_BATCH_SIZE: int = 50
    STAGING_SCAN_BATCH_SIZE: int = 100

    # ── APScheduler 定时任务 ─────────────────────────────
    # Enable only after receipt migration and tenant receipt contract verification.
    RECEIPT_SYNC_ENABLED: bool = False
    RECEIPT_STORAGE_PROXY_URL: str = ""
    SCHEDULER_ENABLED: bool = True
    SCHEDULER_TIMEZONE: str = "Asia/Shanghai"
    ANNOUNCEMENT_WORKER_ENABLED: bool = True
    # 任务中心：启动时用 frontend/dist/nav-manifest.json 同步模块注册表。仅生产 .env 置 true；
    # 开发机与云端展会实例保持 false，避免不同版本的导航清单互相覆盖共享库
    TASK_MODULE_SYNC_ENABLED: bool = False
    DOMESTIC_REVIEW_NOTICE_BASE_URL: str = "https://leshine.cloud"
    ANNOUNCEMENT_PUBLIC_BASE_URL: str = "https://leshine.cloud"
    PROJECT_RADAR_ENABLED: bool = False
    PROJECT_RADAR_HTTP_PROXY: str = ""
    PROJECT_RADAR_SINGAPORE_SSH_HOST: str = ""
    PROJECT_RADAR_X_PROXY: str = ""
    PROJECT_RADAR_GITHUB_TOKEN: str = Field(default="", repr=False)
    PROJECT_RADAR_INBOUND_TOKEN: str = Field(default="", repr=False)
    PROJECT_RADAR_DETAIL_SECRET: str = Field(default="", repr=False)
    PROJECT_RADAR_PUBLIC_BASE_URL: str = "https://leshine.cloud"
    PROJECT_RADAR_DINGTALK_APP_KEY: str = ""
    PROJECT_RADAR_DINGTALK_APP_SECRET: str = Field(default="", repr=False)
    PROJECT_RADAR_DINGTALK_ROBOT_CODE: str = ""

    # ── 智能获客公海背调批次 ─────────────────────────────
    # 默认关闭，完成 105 迁移并确认业务库只读账号可查询后再开启。
    SALES_PUBLIC_POOL_AUTO_BATCH_ENABLED: bool = False
    SALES_PUBLIC_POOL_BATCH_HOUR: int = 7
    SALES_PUBLIC_POOL_BATCH_MINUTE: int = 30
    SALES_PUBLIC_POOL_QUOTA_PER_TIER: _PublicPoolQuota = 20

    # ── 短链接 ───────────────────────────────────────────
    SHORT_LINK_BASE_URL: str = "https://leshine.cloud"

    # ── TFT 备货预测微服务 ────────────────────────────────
    TFT_SERVICE_ENABLED: bool = False
    TFT_SERVICE_URL: str = ""

    # ── 客户邮件触达（审核后定时发送）──────────────────────
    # 总停发开关：关闭时 claim / send-authorize 一律拒绝，优先于一切队列任务。
    MAIL_OUTREACH_SEND_ENABLED: bool = False
    # Identity -> SHA-256 of a dedicated machine token; never a human JWT.
    MAIL_OUTREACH_WORKER_TOKENS_JSON: str = "{}"
    # Fail closed during rollout. '*' explicitly enables reviewed real recipients.
    MAIL_OUTREACH_ALLOWED_RECIPIENTS: str = ""
    # Node 排程侧车（复用 outreach-schedule.mjs 的唯一算法源）；留空 = 预览不可用
    MAIL_OUTREACH_SCHEDULE_SERVICE_URL: str = ""
    MAIL_OUTREACH_SCHEDULE_TOKEN: str = ""
    # 收件人冷却期（天）与邮箱默认日额度（通道口径以上线时腾讯页面为准）
    MAIL_OUTREACH_RECIPIENT_COOLDOWN_DAYS: int = 14
    MAIL_OUTREACH_DEFAULT_DAILY_QUOTA: int = 50

    # ── 对外库存查询（客户公开查询页 / 客户系统 API） ─────
    # 2026-08-19 二期起端点全公开免 key，本配置废弃（保留字段兼容存量 .env）
    PUBLIC_STOCK_KEYS: str = ""

    # ── 采购节大屏（免登录局域网大屏取数） ─────────────────
    # 逗号分隔访问 key；留空 = 端点整体关闭（fail-closed）。
    # 第一个 key 由 /api/festival/screen-key 发给登录用户；改动后需重启后端生效
    FESTIVAL_SCREEN_KEYS: str = ""
    # 取数轨道：okki=保底轨(lsordertest 小满同步) / ark=主轨(方舟发票域，仅 synced)
    # 切轨策略见 data-layer 文档 §6.3：并跑对账连续 3 天零差异后切 ark
    FESTIVAL_DATA_SOURCE: str = "okki"
    # September ranking remains provisional after month-end until business review.
    FESTIVAL_SEPTEMBER_FINALIZED: bool = False
    # 日常订单喜报与采购节事件沿用独立群机器人，禁止回退全局告警群。
    FESTIVAL_DINGTALK_WEBHOOK_URL: str = ""
    FESTIVAL_DINGTALK_WEBHOOK_SECRET: str = ""
    # 定时截图从本机生产入口读取；端口/浏览器路径可按服务器实际安装覆盖。
    FESTIVAL_SCREENSHOT_BASE_URL: str = "http://127.0.0.1:8001"
    FESTIVAL_BROWSER_EXECUTABLE: str = ""

    # ── 设计预约模块 ──────────────────────────────────────
    DESIGN_DEFAULT_DAILY_CAPACITY: int = 3
    DESIGN_REQUEST_NO_PREFIX: str = "DSR"
    DESIGN_TASK_NO_PREFIX: str = "DST"

    # ── JWT / Auth ───────────────────────────────────────
    JWT_SECRET_KEY: str = _JWT_DEFAULT_PLACEHOLDER
    JWT_ALGORITHM: str = "HS256"
    JWT_EXPIRE_MINUTES: int = 720
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    LOGIN_MAX_FAIL: int = 5
    LOGIN_LOCK_MINUTES: int = 30
    COOKIE_SECURE: bool = False  # production 模式下必须为 True

    # ── CORS ─────────────────────────────────────────────
    # 接受 .env 中的逗号分隔字符串(也接受 JSON 数组)。production 模式下不允许含 localhost。
    CORS_ALLOW_ORIGINS: list[str] = [
        "http://localhost:5173",
        "http://localhost:5174",
        "http://localhost:8000",
        "http://127.0.0.1:8001",
        "http://localhost:8001",
        "http://192.168.100.43:8001",
    ]

    # ── AI 加密 ──────────────────────────────────────────
    ARK_AI_ENCRYPTION_KEY: str = ""  # production 模式下必须显式配置

    # ── 薪资 PII 加密 ─────────────────────────────────────
    # 身份证/银行卡：AES-256-GCM 存储密文 + HMAC-SHA256 存哈希（哈希列才能做唯一约束与导入匹配）。
    # 与 AI key 用不同密钥：泄露面隔离，且轮换节奏不同（AI key 可随时换，薪资密钥换了要重算全表哈希）。
    ARK_SALARY_ENCRYPTION_KEY: str = ""  # base64(32 bytes)，production 必填
    ARK_SALARY_HASH_KEY: str = ""  # HMAC 密钥，production 必填

    # ── AI 生图工作台 ─────────────────────────────────────
    DESIGN_IMAGE_STORAGE_ROOT: str = r"D:\WORKSOURCE\design-image"
    DESIGN_IMAGE_DAILY_LIMIT: _PositiveInt = 20
    # 同一用户允许同时在途的生成任务数（会话级仍限 1 个）；总量仍受日额度约束
    DESIGN_IMAGE_MAX_ACTIVE_PER_USER: _PositiveInt = 2
    DESIGN_IMAGE_WORKER_CONCURRENCY: _PositiveInt = 3
    DESIGN_IMAGE_WORKER_INTERVAL_SECONDS: _PositiveInt = 10
    DESIGN_IMAGE_LEASE_SECONDS: _PositiveInt = 420
    DESIGN_IMAGE_STALE_SECONDS: _PositiveInt = 480
    DESIGN_IMAGE_DRAFT_TTL_HOURS: _PositiveInt = 24
    DESIGN_IMAGE_MAX_UPLOAD_MB: _PositiveInt = 20
    DESIGN_IMAGE_MAX_PIXELS: _PositiveInt = 60_000_000

    # Customer image portal reuses the design-image storage and upload limits.
    CUSTOMER_IMAGE_PRESET_NAME: str = "design_image_generation"
    CUSTOMER_IMAGE_WORKER_CONCURRENCY: _PositiveInt = 2
    CUSTOMER_IMAGE_LEASE_SECONDS: _PositiveInt = 420
    CUSTOMER_IMAGE_STALE_SECONDS: _PositiveInt = 480
    CUSTOMER_IMAGE_RETENTION_DAYS: _PositiveInt = 30
    CUSTOMER_IMAGE_PUBLIC_RATE_PER_MINUTE: _PositiveInt = 30
    CUSTOMER_IMAGE_MAX_REQUIREMENT_CHARS: _PositiveInt = 500

    # 跨境申报核对
    CROSS_BORDER_GO_LIVE_DATE: date | None = None
    CROSS_BORDER_DXP_MODE: str = "DXP"
    CROSS_BORDER_DXP_ID: str = ""

    # ── 工厂到货 ───────────────────────────────────────────
    FACTORY_INBOUND_ENABLED: bool = False
    FACTORY_INBOUND_SYNC_ENABLED: bool = False
    FACTORY_INBOUND_STORAGE_ROOT: str = r"D:\WORKSOURCE\factory-inbound"
    FACTORY_INBOUND_FACTORY_CODE: str = "juancheng"
    FACTORY_INBOUND_OKKI_SUPPLIER_ID: int = 0
    FACTORY_INBOUND_OKKI_WAREHOUSE_ID: int = 0
    FACTORY_INBOUND_OKKI_PURCHASING_STATUS_ID: int = 0
    FACTORY_INBOUND_ORDER_LOOKBACK_DAYS: int = 335
    FACTORY_INBOUND_MAX_UPLOAD_BYTES: int = 6 * 1024 * 1024

    # ── AI 方案对话 ───────────────────────────────────────
    AI_CHAT_STORAGE_ROOT: str = r"D:\WORKSOURCE\ai-chat"
    AI_CHAT_MAX_UPLOAD_BYTES: _PositiveInt = 4 * 1024 * 1024
    AI_CHAT_MAX_ATTACHMENTS: _PositiveInt = 5
    AI_CHAT_DAILY_TURN_LIMIT: _PositiveInt = 100
    AI_CHAT_LEASE_SECONDS: Annotated[int, Field(ge=20, le=300)] = 45
    AI_CHAT_GENERATION_MAX_SECONDS: Annotated[int, Field(ge=60, le=3600)] = 600
    AI_CHAT_MAX_ATTACHMENT_CHARS: _PositiveInt = 60_000
    AI_CHAT_MAX_TURN_ATTACHMENT_CHARS: _PositiveInt = 120_000

    # ── 企业知识库图片与 AI 优化 ───────────────────────────
    # 默认锚定 backend/data 私有目录；生产可覆盖为独立绝对路径。
    KNOWLEDGE_STORAGE_ROOT: str = str(_BACKEND_DIR / "data" / "knowledge")
    KNOWLEDGE_IMAGE_MAX_UPLOAD_MB: _PositiveInt = 10
    KNOWLEDGE_IMAGE_DRAFT_TTL_HOURS: _PositiveInt = 24
    KNOWLEDGE_AI_WORKER_INTERVAL_SECONDS: _PositiveInt = 10
    KNOWLEDGE_AI_LEASE_SECONDS: _PositiveInt = 180

    # ── AI 生图代理（可选，仅 image_service 生图链路走；文本 chat 不受影响）──
    # 北京展会实例出口对 api.wlai.vip 存在 SNI 阻断（2026-07-31 实证），该实例配
    # socks5://127.0.0.1:1081 借 SSH 隧道从新加坡机出境；办公室生产留空=直连。
    # socks5 依赖 httpx[socks]；隧道运维见 runbook「云端展会实例」节。
    AI_IMAGE_PROXY: str = ""

    # ── 素材存储（治理 B-5：收敛自 os.environ 直读）──────
    ASSET_STORAGE_ROOT: str = "D:\\WORKSOURCE"
    ASSET_SIGN_SECRET: str = "leshine-asset-secret"
    ASSET_UPLOAD_STAGING: str = "D:\\upload_staging"

    # ── 展会扫码上传（2026-08-01）────────────────────────────
    # 手机上传页免鉴权，令牌即凭证。生产环境须在 backend/.env 覆盖为随机串
    EXPO_UPLOAD_SIGN_SECRET: str = "leshine-expo-upload-secret"
    # 上传页“美颜生成”使用的图片编辑 preset；提示词正文由 expo 版本表管理。
    EXPO_BEAUTIFY_PRESET_NAME: str = "expo_wig_composite"
    # 零售商城 AI 试戴授权核验。/expo/kiosk 不读取此配置，继续使用原设备登录。
    EXPO_RETAIL_GRANT_INTROSPECTION_URL: str = "https://leshine-wig-platform.pages.dev/api/retail-ai-tryon/introspect"
    EXPO_RETAIL_GRANT_SERVICE_SECRET: str = ""

    # ── 客户售后管理 ─────────────────────────────────────────
    AFTERSALES_STORAGE_ROOT: str = "D:\\WORKSOURCE\\aftersales"
    AFTERSALES_DETAIL_BASE_URL: str = "https://leshine.cloud/aftersales/cases"

    # ── 培训速递 ─────────────────────────────────────────
    TRAINING_STORAGE_ROOT: str = "D:\\WORKSOURCE\\training"
    TRAINING_DETAIL_BASE_URL: str = "https://leshine.cloud/training/digests"

    # ── 内贸订单（明细图文要求的参考图）────────────────────
    DOMESTIC_STORAGE_ROOT: str = "D:\\WORKSOURCE\\domestic"
    # ── 内贸跟进录音转写（仅办公室实例开启 worker；ASR 在局域网）──
    ASR_WORKER_ENABLED: bool = False
    ASR_BASE_URL: str = ""
    ASR_API_KEY: str = ""
    ASR_TIMEOUT_SECONDS: int = 3600
    ASR_MAX_ATTEMPTS: int = 3

    # ── 发货检验（验货照片）────────────────────────────────
    SHIPPING_INSPECTION_STORAGE_ROOT: str = str(_BACKEND_DIR.parent / "uploads" / "shipping-inspection")
    # Verified 2026-09-15: fhqc / 发货质检, role id 28. Override in isolated environments.
    SHIPPING_STATION_ROLE_ID: int = 28
    SHIPPING_STATION_IDLE_MINUTES: int = 15
    SHIPPING_STATION_MAX_HOURS: int = 8

    # ── 客户拍摄素材门户 ──────────────────────────────────
    CUSTOMER_MEDIA_STORAGE_ROOT: str = "D:\\WORKSOURCE\\customer-media"
    CUSTOMER_MEDIA_PORTAL_ORIGIN: str = "https://media.leshine.cloud"
    CUSTOMER_MEDIA_MAX_FILE_MB: _PositiveInt = 500
    CUSTOMER_MEDIA_MAX_BATCH_GB: _PositiveInt = 20
    CUSTOMER_MEDIA_SESSION_DAYS: _PositiveInt = 30
    CUSTOMER_MEDIA_COOKIE_NAME: str = "leshine_media_session"
    # 内部预览链接 HMAC 密钥；留空时回退 JWT_SECRET_KEY，生产建议单独配置随机串。
    CUSTOMER_MEDIA_SIGN_SECRET: str = ""
    # 视频上传时用 ffmpeg 生成浏览器可播放的 H.264 版本与首帧海报，原件保留。
    # 视频转码失败即拒绝该次上传，避免把无法播放的文件交付给客户。
    CUSTOMER_MEDIA_FFMPEG_BIN: str = "ffmpeg"
    CUSTOMER_MEDIA_FFPROBE_BIN: str = "ffprobe"
    CUSTOMER_MEDIA_TRANSCODE_TIMEOUT_SECONDS: _PositiveInt = 900
    CUSTOMER_MEDIA_PLAYBACK_CRF: Annotated[int, Field(ge=16, le=32)] = 20
    CUSTOMER_MEDIA_POSTER_MAX_WIDTH: _PositiveInt = 720

    # ── 色彩趋势 ─────────────────────────────────────────
    XPOZ_TARGET_ACCOUNTS: str = ""  # 逗号分隔的目标账号

    # ── ACCIO WORK 导入接口 ──────────────────────────────
    INSIGHT_IMPORT_API_KEY: str = ""

    # ── 钉钉 AI 表格 API ─────────────────────────────────
    DINGTALK_CLIENT_ID: str = ""
    DINGTALK_CLIENT_SECRET: str = ""

    # ── 钉钉 Webhook 机器人 ──────────────────────────────
    DINGTALK_WEBHOOK_URL: str = ""
    DINGTALK_WEBHOOK_SECRET: str = ""

    # 战报专用群机器人；留空不会使用其他业务的群。
    BATTLE_REPORT_WEBHOOK_URL: str = Field(default="", repr=False)
    BATTLE_REPORT_WEBHOOK_SECRET: str = Field(default="", repr=False)
    BATTLE_REPORT_GROUP_NAME: str = "战报群"
    BATTLE_REPORT_PUBLIC_BASE_URL: str = ""
    BATTLE_REPORT_BROWSER_PATH: str = ""  # 空值使用 Playwright 安装的 Chromium

    # ── 钉钉企业内部应用（工作通知、审批）────────────────
    DINGTALK_APP_KEY: str = ""
    DINGTALK_APP_SECRET: str = ""
    DINGTALK_AGENT_ID: str = ""

    # ── 钉钉回调 ─────────────────────────────────────────
    DINGTALK_CALLBACK_AES_KEY: str = Field(default="", repr=False)
    DINGTALK_CALLBACK_TOKEN: str = Field(default="", repr=False)
    # 明文里的接收方 ID：事件订阅用应用 AppKey/ClientID，旧版企业回调用 corpId；不做回退，留空即拒绝
    DINGTALK_CALLBACK_RECEIVER_ID: str = ""

    # ── 生产报工 ──────────────────────────────────────────
    QR_SIGN_SECRET: str = "change-this-to-a-random-32-char-secret"  # 二维码 HMAC 签名密钥
    # 密钥轮换过渡期的旧密钥：报工扫码（外贸 ARK-P / 内贸 ARK-D，都在登录后端点）
    # 用当前密钥验不过时拿它兜底，让换钥前已打印的卡继续有效；
    # 免登录的进度码（ARK-DT）永远只认当前密钥。在制订单消化完后删除此配置即关闭兜底。
    QR_SIGN_SECRET_LEGACY: str = ""
    PRODUCTION_API_KEY: str = ""  # ACCIO WORK 调用报工接口的 API Key

    # ── WhatsApp Connector ───────────────────────────────
    WHATSAPP_CONNECTOR_BASE_URL: str = ""
    WHATSAPP_CONNECTOR_API_KEY: str = ""
    WHATSAPP_CONNECTOR_TIMEOUT_SECONDS: int = 30
    WHATSAPP_AUTO_SYNC_ENABLED: bool = True
    WHATSAPP_AUTO_SYNC_INTERVAL_MINUTES: int = 5
    WHATSAPP_AUTO_SYNC_BATCH_SIZE: int = 100
    WHATSAPP_SYNC_MESSAGES_PER_CHAT: int = 100
    WHATSAPP_EVENT_SYNC_INTERVAL_SECONDS: _PositiveInt = 5
    WHATSAPP_EVENT_SYNC_BATCH_SIZE: _PositiveInt = 500
    WHATSAPP_ASSISTANT_PRESET_NAME: str = "whatsapp_message_assistant"
    WHATSAPP_ASSISTANT_TIMEOUT_SECONDS: _PositiveInt = 900

    # ── WhatsApp 实时翻译扩展（与 WhatsApp connector 完全隔离）──
    WHATSAPP_TRANSLATION_EXTENSION_ORIGIN: str = "chrome-extension://bnkecbkoidckffckbefjjcbchmngjobi"
    WHATSAPP_TRANSLATION_PRESET_NAME: str = "whatsapp_text_translation"
    WHATSAPP_TRANSLATION_OUTGOING_PRESET_NAME: str = "whatsapp_outgoing_translation"
    WHATSAPP_TRANSLATION_PAIRING_TTL_MINUTES: _PositiveInt = 10
    WHATSAPP_TRANSLATION_DEVICE_TTL_DAYS: _PositiveInt = 180
    WHATSAPP_TRANSLATION_MAX_DEVICES_PER_USER: _PositiveInt = 5
    WHATSAPP_TRANSLATION_RATE_PER_MINUTE: _PositiveInt = 30
    WHATSAPP_TRANSLATION_DAILY_INPUT_CHARS: _PositiveInt = 200_000
    WHATSAPP_TRANSLATION_MAX_TEXT_CHARS: _PositiveInt = 4_000
    WHATSAPP_TRANSLATION_AI_TIMEOUT_SECONDS: _PositiveInt = 40
    WHATSAPP_TRANSLATION_MIN_EXTENSION_VERSION: str = "1.0.0"
    WHATSAPP_REPLY_ENABLED: bool = False
    WHATSAPP_REPLY_AUTO_ENABLED: bool = True
    WHATSAPP_REPLY_GENERATOR_PRESET: str = "whatsapp_reply_generator"
    WHATSAPP_REPLY_TIMEOUT_SECONDS: _PositiveInt = 120
    WHATSAPP_REPLY_DAILY_REQUESTS: _PositiveInt = 100
    WHATSAPP_REPLY_RATE_PER_MINUTE: _PositiveInt = 6
    WHATSAPP_REPLY_MAX_CONTEXT_CHARS: _PositiveInt = 120000
    WHATSAPP_REPLY_SOURCE_BINDINGS: list[dict] = []
    WHATSAPP_REPLY_SOURCE_PROFILE: str = "config/whatsapp-reply-phase12.json"
    WHATSAPP_REPLY_CATALOG_RULES: list[dict] = []
    WHATSAPP_REPLY_QUERY_REWRITE_PRESET: str = "whatsapp_reply_query_rewrite"
    WHATSAPP_REPLY_MEMORY_ENABLED: bool = True
    WHATSAPP_REPLY_MEMORY_RETENTION_DAYS: int = Field(default=30, ge=1, le=90)
    # ── 运行与自动化中心（健康检查仅允许由部署环境配置，不接受网页输入）────
    OPERATIONS_PROBE_TIMEOUT_SECONDS: float = 3.0
    OPERATIONS_CACHE_TTL_SECONDS: float = 20.0
    OPERATIONS_ALLOWED_HEALTH_HOSTS: str = "leshine.cloud,leshine.work,127.0.0.1,localhost"
    OPERATIONS_SOCIAL_MCP_HEALTH_URL: str = "https://leshine.cloud/mcp/social-customer/health"
    OPERATIONS_SHOPIFY_HEALTH_URL: str = ""
    OPERATIONS_OPENCLAW_HEALTH_URL: str = ""
    # JSON 数组：[{"id","name","category","environment","owner","management","health_url"}]
    # 只放无敏感参数的健康地址；展示时会自动去掉 query/userinfo。
    OPERATIONS_EXTERNAL_SERVICES_JSON: str = ""
    # {"shopify-sync":{"instance-01":{"token_hashes":"<sha256>","service_name":"..."}}}
    OPERATIONS_HEARTBEAT_TOKEN_HASHES_JSON: str = ""
    OPERATIONS_HEARTBEAT_INTERVAL_SECONDS: int = 60
    OPERATIONS_HEARTBEAT_MISSED_THRESHOLD: int = 3
    OPERATIONS_HEARTBEAT_MAX_INSTANCES_PER_SERVICE: int = 20
    OPERATIONS_HEARTBEAT_RATE_LIMIT_PER_MINUTE: int = 12
    OPERATIONS_HEARTBEAT_INSTANCE_RETIRE_HOURS: int = 24
    OPERATIONS_HEARTBEAT_RETENTION_DAYS: int = 7
    OPERATIONS_JOB_RUN_RETENTION_DAYS: int = 90
    OPERATIONS_ALERT_TIMEOUT_SECONDS: float = 10.0

    # ── Agent Runtime 控制面 / DSH Worker ─────────────────
    # 首次部署默认关闭；完成迁移、Worker 凭证与模型网关配置后按 Profile 灰度开启。
    AGENT_RUNTIME_ENABLED: bool = False
    AGENT_RUNTIME_DSH_ENABLED: bool = False
    AGENT_RUNTIME_COPILOT_ENABLED: bool = False
    AGENT_RUNTIME_REPURCHASE_ENABLED: bool = False
    AGENT_RUNTIME_SALES_SHADOW_ENABLED: bool = False
    AGENT_RUNTIME_REPURCHASE_BATCH_SIZE: _PositiveInt = 20
    AGENT_RUNTIME_WEB_SEARCH_ENABLED: bool = False
    AGENT_RUNTIME_BRAVE_SEARCH_API_KEY: str = ""
    AGENT_RUNTIME_PUBLIC_FETCH_MAX_BYTES: _PositiveInt = 1_000_000
    AGENT_RUNTIME_WORKER_LEASE_SECONDS: _PositiveInt = 180
    AGENT_RUNTIME_MAX_ACTIVE_PER_USER: _PositiveInt = 2
    AGENT_RUNTIME_MAX_STEPS_PER_RUN: _PositiveInt = 20
    AGENT_RUNTIME_RUN_TIMEOUT_SECONDS: _PositiveInt = 600
    AGENT_RUNTIME_RAW_EVENT_RETENTION_DAYS: _PositiveInt = 90
    AGENT_RUNTIME_SHADOW_SAMPLE_RATE: float = 0.0
    AGENT_RUNTIME_DAILY_TOKEN_BUDGET: _PositiveInt = 2_000_000
    # JSON: {"worker-instance-id": ["<sha256-of-bearer-token>"]}
    AGENT_RUNTIME_WORKER_TOKEN_HASHES_JSON: str = ""
    DEVLOG_INGEST_TOKEN_HASHES: str = Field(default="", repr=False)
    # 二维码标签打印小程序凭证登记：逗号分隔的 `<编号>=<仓库ID>:<token SHA-256>`；同一编号可登记新旧两个哈希用于轮换
    QR_PRINT_AGENT_TOKENS: str = Field(default="", repr=False)
    QR_LABEL_TEST_WATERMARK: bool = False
    LOT_VOICE_ENABLED: bool = False
    LOT_VOICE_API_KEY: str = Field(default="", repr=False)
    LOT_VOICE_RESOURCE: str = "volc.seedasr.sauc.duration"
    DEVLOG_BACKFILL_ENABLED: bool = False
    AGENT_RUNTIME_WORKER_RUNTIMES_JSON: str = ""
    # Run 委托 JWT 独立密钥；开发留空时回退 JWT_SECRET_KEY，生产必须显式配置。
    AGENT_RUNTIME_RUN_TOKEN_SECRET: str = ""

    # ── 私海客户工作台（PCW）─────────────────────────────
    # 三个功能开关默认全关，灰度节奏见上线 runbook；先开评估，再开 AI 分析，最后开监控采集。
    OKKI_PRIVATE_CUSTOMER_SYNC_ENABLED: bool = False  # Mirror-to-Ark customer and ownership reconciliation.
    PCW_EVALUATION_ENABLED: bool = False  # 每日客户评估批次（规则评估）
    PCW_DAILY_ITEM_BUDGET: _PositiveInt = 22  # 工作台试点普通事项日容量，完成不返还
    PCW_EVALUATION_HOUR: _PositiveInt = 7  # 每日评估启动小时（北京时间）
    PCW_AI_ANALYSIS_ENABLED: bool = False  # 评估后的 AI 增量分析
    PCW_MONITOR_ENABLED: bool = False  # 客户官网/社媒监控采集
    PCW_AI_TIMEOUT_SECONDS: _PositiveInt = 60  # 单次 AI 分析调用超时
    PCW_MONITOR_FETCH_MAX_BYTES: _PositiveInt = 2_000_000  # 单次监控采集响应体上限
    PCW_MONITOR_MAX_SUBSCRIPTIONS_PER_CUSTOMER: _PositiveInt = 20  # 单客户监控订阅上限

    # ── 微信小程序 ────────────────────────────────────────
    WX_MINI_APPID: str = ""  # 微信小程序 AppID
    WX_MINI_SECRET: str = ""  # 微信小程序 AppSecret
    # 小程序码指向的版本：release / trial / develop。
    # 正式版发布前设 trial（仅体验成员能扫开），发布后删掉此配置回落 release
    WX_MINI_ENV_VERSION: str = "release"

    # ── OKKI 开放平台（订单推送，client_credentials 鉴权）─
    OKKI_CLIENT_ID: str = ""
    OKKI_CLIENT_SECRET: str = ""
    OKKI_API_BASE: str = "https://api-sandbox.xiaoman.cn"  # api-sandbox 即正式域名（官方文档确认）

    # ── OKKI 出库单自动生成（发票首推成功 → ark_okki_outbound_tasks → singapore 轮询执行）─
    OKKI_OUTBOUND_AUTO_ENABLED: bool = True  # 总开关：关后不入队、不跑对账，运维免发版止血
    INVOICE_ORDER_QUERY_RECOVERY_ENABLED: bool = True  # 新库存单首次推送超时后只查询原单，最多三轮

    # ── PM 项目资料协作站 ─────────────────────────────────
    PM_TOKEN_SECRET: str = ""  # HMAC 签名密钥；留空回退 JWT_SECRET_KEY
    PM_TOKEN_TTL_DAYS: int = 30  # 进入 token 有效期（天）
    PM_TOKEN_EPOCH: int = 1  # 全局版本号 salt：+1 即全员重新验证（极端情况兜底）
    PM_FILE_SIGN_TTL_SECONDS: int = 300  # 下载/预览签名 URL 短时效（秒）
    PM_MAX_UPLOAD_MB: int = 50  # 单文件上传上限（frp 隧道带宽是全站稀缺资源）
    # ── 库存色块图工作台（方舟同源内部模块）────────────────
    # SSO 签发密钥；留空从 JWT_SECRET_KEY 按用途派生，生产建议单独配置随机串。
    COLORWORK_SSO_SECRET: str = ""
    # 仅后端连接的内部运行服务，绝不返回浏览器；保留完整 workbench 路径转发。
    COLORWORK_INTERNAL_ORIGIN: str = "http://127.0.0.1:8787"
    # Windows office has WhatsApp on 8787; relay LAN traffic to the Beijing owner.
    # Linux Beijing owns the local runtime. Explicit empty value also enables local dev on Windows.
    COLORWORK_GATEWAY_ORIGIN: str = Field(
        default_factory=lambda: "https://leshine.cloud" if sys.platform == "win32" else "",
    )
    # 工作台回源密钥；未配置时从 JWT_SECRET_KEY 按用途派生，部署同步给运行服务。
    COLORWORK_SYNC_KEY: str = ""

    # 发票 PDF 中文字体：部署/启动时强制预检，避免用户导出时才失败。
    SHIPPING_INSPECTION_NOTICE_BASE_URL: str = "https://leshine.cloud"

    PDF_CJK_FONT_PATH: str = "C:\\Windows\\Fonts\\msyh.ttc"


    @field_validator("WHATSAPP_TRANSLATION_EXTENSION_ORIGIN")
    @classmethod
    def _validate_whatsapp_translation_origin(cls, value: str) -> str:
        if not re.fullmatch(r"chrome-extension://[a-p]{32}", value):
            raise ValueError("WHATSAPP_TRANSLATION_EXTENSION_ORIGIN 必须是稳定的 32 位扩展 ID")
        return value

    @field_validator("WHATSAPP_TRANSLATION_MIN_EXTENSION_VERSION")
    @classmethod
    def _validate_whatsapp_translation_version(cls, value: str) -> str:
        segments = value.split(".")
        if len(segments) != 3 or any(not segment.isdigit() for segment in segments):
            raise ValueError("WHATSAPP_TRANSLATION_MIN_EXTENSION_VERSION 必须是三段数字版本号")
        return value

    @field_validator("CORS_ALLOW_ORIGINS", mode="before")
    @classmethod
    def _split_origins(cls, v):
        """支持 .env 逗号分隔字符串 (BaseSettings 默认只接受 JSON 数组)"""
        if isinstance(v, str):
            return [o.strip() for o in v.split(",") if o.strip()]
        return v

    @field_validator("AGENT_RUNTIME_SHADOW_SAMPLE_RATE")
    @classmethod
    def _validate_agent_shadow_rate(cls, value: float) -> float:
        if not 0 <= value <= 1:
            raise ValueError("AGENT_RUNTIME_SHADOW_SAMPLE_RATE 必须在 0 到 1 之间")
        return value

    @field_validator("AGENT_RUNTIME_WORKER_TOKEN_HASHES_JSON")
    @classmethod
    def _validate_agent_worker_hashes(cls, value: str) -> str:
        raw = str(value or "").strip()
        if not raw:
            return ""
        try:
            mapping = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError("AGENT_RUNTIME_WORKER_TOKEN_HASHES_JSON 必须是 JSON 对象") from exc
        if not isinstance(mapping, dict):
            raise ValueError("AGENT_RUNTIME_WORKER_TOKEN_HASHES_JSON 必须是 JSON 对象")
        for worker_id, hashes in mapping.items():
            values = hashes if isinstance(hashes, list) else [hashes]
            if not worker_id or not values or any(
                not isinstance(item, str)
                or len(item) != 64
                or any(char not in string.hexdigits for char in item)
                for item in values
            ):
                raise ValueError("Worker token hash 必须是 64 位 SHA-256 十六进制字符串")
        return raw

    @field_validator("AGENT_RUNTIME_WORKER_RUNTIMES_JSON")
    @classmethod
    def _validate_agent_worker_runtimes(cls, value: str) -> str:
        raw = str(value or "").strip()
        if not raw:
            return ""
        try:
            mapping = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ValueError("AGENT_RUNTIME_WORKER_RUNTIMES_JSON 必须是 JSON 对象") from exc
        allowed = {"dsh", "openclaw", "native"}
        if not isinstance(mapping, dict) or any(
            not worker_id or not isinstance(runtimes, list) or not runtimes
            or any(item not in allowed for item in runtimes)
            for worker_id, runtimes in mapping.items()
        ):
            raise ValueError("Worker runtime 映射必须是非空 dsh/openclaw/native 数组")
        return raw

    @model_validator(mode="after")
    def _validate_production(self):
        from app.portal.configuration import validate_configuration
        validate_configuration(self)
        """production 模式启动前校验关键安全配置"""
        if self.DESIGN_IMAGE_STALE_SECONDS <= self.DESIGN_IMAGE_LEASE_SECONDS:
            raise ValueError(
                "DESIGN_IMAGE_STALE_SECONDS 必须大于 DESIGN_IMAGE_LEASE_SECONDS"
            )
        if self.CUSTOMER_IMAGE_STALE_SECONDS <= self.CUSTOMER_IMAGE_LEASE_SECONDS:
            raise ValueError(
                "CUSTOMER_IMAGE_STALE_SECONDS must be greater than "
                "CUSTOMER_IMAGE_LEASE_SECONDS"
            )
        agent_profiles_enabled = any((
            self.AGENT_RUNTIME_COPILOT_ENABLED,
            self.AGENT_RUNTIME_REPURCHASE_ENABLED,
            self.AGENT_RUNTIME_SALES_SHADOW_ENABLED,
        ))
        if self.AGENT_RUNTIME_DSH_ENABLED and not self.AGENT_RUNTIME_ENABLED:
            raise ValueError("启用 DSH Runtime 前必须启用 AGENT_RUNTIME_ENABLED")
        if agent_profiles_enabled and not self.AGENT_RUNTIME_DSH_ENABLED:
            raise ValueError("启用首期 Agent Profile 前必须启用 AGENT_RUNTIME_DSH_ENABLED")
        if self.AGENT_RUNTIME_SALES_SHADOW_ENABLED and not self.AGENT_RUNTIME_WEB_SEARCH_ENABLED:
            raise ValueError("启用获客 Shadow 前必须启用 AGENT_RUNTIME_WEB_SEARCH_ENABLED")
        if self.APP_ENV != "production":
            return self
        errors = []
        if self.JWT_SECRET_KEY == _JWT_DEFAULT_PLACEHOLDER:
            errors.append("JWT_SECRET_KEY 不能使用默认占位符,请生成一个长随机串")
        if not self.COOKIE_SECURE:
            errors.append("COOKIE_SECURE 必须为 True (HTTPS 部署下)")
        if not self.CORS_ALLOW_ORIGINS or any("localhost" in o for o in self.CORS_ALLOW_ORIGINS):
            errors.append("CORS_ALLOW_ORIGINS 必须显式配置生产域名,不能含 localhost")
        if not self.ARK_AI_ENCRYPTION_KEY:
            errors.append("ARK_AI_ENCRYPTION_KEY 必须显式配置")
        if not self.ARK_SALARY_ENCRYPTION_KEY:
            errors.append("ARK_SALARY_ENCRYPTION_KEY 必须显式配置（薪资身份证/银行卡加密）")
        if not self.ARK_SALARY_HASH_KEY:
            errors.append("ARK_SALARY_HASH_KEY 必须显式配置（薪资 PII 哈希匹配）")
        if self.AGENT_RUNTIME_ENABLED and len(self.AGENT_RUNTIME_RUN_TOKEN_SECRET) < 32:
            errors.append("启用 AGENT_RUNTIME 时必须配置至少 32 字符的独立 AGENT_RUNTIME_RUN_TOKEN_SECRET")
        if self.AGENT_RUNTIME_DSH_ENABLED and self.AGENT_RUNTIME_WORKER_TOKEN_HASHES_JSON in {"", "{}"}:
            errors.append("启用 DSH Runtime 时必须配置 AGENT_RUNTIME_WORKER_TOKEN_HASHES_JSON")
        if self.AGENT_RUNTIME_DSH_ENABLED and self.AGENT_RUNTIME_WORKER_RUNTIMES_JSON in {"", "{}"}:
            errors.append("启用 DSH Runtime 时必须配置 AGENT_RUNTIME_WORKER_RUNTIMES_JSON")
        if self.AGENT_RUNTIME_SALES_SHADOW_ENABLED and not self.AGENT_RUNTIME_BRAVE_SEARCH_API_KEY:
            errors.append("启用获客 Shadow 时必须配置 AGENT_RUNTIME_BRAVE_SEARCH_API_KEY")
        if errors:
            details = "\n  - ".join(errors)
            raise ValueError(
                f"APP_ENV=production 下配置校验失败:\n  - {details}"
            )
        return self

    @property
    def commission_db_url(self) -> str:
        password = quote_plus(self.COMMISSION_DB_PASSWORD)
        return (
            f"mysql+pymysql://{self.COMMISSION_DB_USER}:{password}"
            f"@{self.COMMISSION_DB_HOST}:{self.COMMISSION_DB_PORT}/{self.COMMISSION_DB_NAME}"
            "?charset=utf8mb4"
        )

    model_config = {
        "env_file": str(_BACKEND_DIR / ".env"),
        "env_file_encoding": "utf-8",
        "extra": "ignore",
    }


@lru_cache
def get_settings() -> Settings:
    return Settings()
