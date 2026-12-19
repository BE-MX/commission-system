"""数据模型汇总导入"""
from app.catalog.models import CatalogProduct, CatalogSku, CatalogExternalIdentity  # noqa: F401
from app.commerce_migration.models import MigrationBatch, MigrationRecord  # noqa: F401
from app.finance.models import FinanceBook, Currency, BankAccount, FinanceEvent  # noqa: F401
from app.commission.models import CommissionBasis, CommissionEventProjection  # noqa: F401
from app.trade.models import TradeProjection, SalesRoster  # noqa: F401
from app.production.local_models import ProductionEvent, ProductionSupply, ProductionMaterial  # noqa: F401
from app.inventory.models import Warehouse, StockBalance, StockDocument, StockLedger, StockReservation  # noqa: F401
from app.lot_inventory import models as lot_inventory_models  # noqa: F401
from app.stock.inventory_sync_models import InventorySyncLog  # noqa: F401
from app.ai_gateway.models import GatewayApp, GatewayAppPreset, GatewayRequest  # noqa: F401
from app.announcement.models import AnnouncementConfig, Announcement, AnnouncementMeta, Publication, Delivery, WeeklyReport  # noqa: F401

from app.models.employee import EmployeeAttributeHistory, SupervisorRelationHistory
from app.models.customer import CustomerCommissionSnapshot
from app.models.commission import (
    SyncedPayment, CommissionBatch, CommissionDetail, PaymentCommissionStatus,
)
from app.models.business import UserBasic, CustomerInfo, OkkiOrder, OkkiReceipt
from app.tracking.models import (
    ShipmentStaging, ShipmentTracking, TrackingEvent, CarrierConfig,
)
from app.tracking.models import Waybill
from app.models.short_link import ArkShortLink
from app.aftersales.models import (
    AfterSalesCase,
    AfterSalesEvidence,
    AfterSalesAiRun,
    AfterSalesReview,
    AfterSalesEvent,
    AfterSalesSopVersion,
    AfterSalesNotificationLog,
)
from app.design_image.models import (
    DesignImageSession,
    DesignImageMessage,
    DesignImageAsset,
    DesignImageJob,
    DesignImageJobAsset,
)
from app.customer_image.models import (
    CustomerImageProduct,
    CustomerImageProductAsset,
    CustomerImageProductOption,
    CustomerImageOptionValue,
    CustomerImageInvite,
    CustomerImageInviteProduct,
    CustomerImageAsset,
    CustomerImageGeneration,
)
from app.ai_chat.models import AiChatSession, AiChatMessage, AiChatAttachment
from app.customer.models import (
    CustomerAccount,
    CustomerName,
    CustomerExternalIdentity,
    CustomerRelationship,
    CustomerAssignment,
    CustomerContact,
    CustomerContactPoint,
    CustomerContactRelationship,
    CustomerSourceRecord,
    CustomerFact,
    CustomerEvent,
    CustomerAnnotation,
    CustomerQualificationReview,
    CustomerProfileVersion,
    CustomerAgentContext,
    CustomerConversation,
    CustomerMessage,
    CustomerConversationAnalysis,
    CustomerOrder,
    CustomerOrderItem,
    CustomerResearchTask,
    CustomerSyncCursor,
    CustomerFactEvidenceLink,
    CustomerFactConflict,
    CustomerListProjection,
    CustomerChangeProposal,
    CustomerAgentRunScope,
    CustomerSuppressionRegistry,
    CustomerResolutionKey,
    CustomerTargetMatch,
    SearchJob,
    SearchResult,
    SearchResultSource,
    PublicPoolBatch,
    CustomerAcquisitionAttribution,
    CustomerOpportunity,
    CustomerOpportunityEvent,
    CustomerAction,
)
from app.customer.pcw_models import (
    CustomerWorkItem,
    CustomerEvaluationRun,
    CustomerEvaluationItem,
    CustomerFactReview,
    ConversationBinding,
    ConversationBindingEvent,
    ConversationAnalysisJob,
    OrderAnalysisBatchMap,
    ReorderWindow,
    MonitorSubscription,
    MonitorEvent,
    MonitorEventSource,
    MaintenancePlan,
    MaintenanceOccurrence,
    SampleCase,
    ShipmentOrderLink,
    Campaign,
    OperationReceipt,
    CustomerNotificationDelivery,
)
from app.sales_automation.research_tools_models import ResearchToolCall
from app.sales_automation.models import (
    AcquisitionProfile,
)
from app.knowledge.models import (
    KnowledgeLibrary,
    KnowledgeLibraryMember,
    KnowledgeDocument,
    KnowledgeRevision,
    KnowledgeApprovalRequest,
    KnowledgeAuditLog,
    KnowledgeSection,
    KnowledgeIndexState,
    KnowledgeRevisionMeta,
    KnowledgeSectionMeta,
    KnowledgeDisclosure,
    KnowledgeRevisionFlag,
)
from app.order_intelligence.models import OrderIntelligenceBriefJob
from app.product_sales.models import ProductSalesNameMapping
from app.product_sales.insight_models import ProductSalesAiInsight
from app.operations.db_models import (
    JobRun,
    OperationAudit,
    RuntimeHeartbeat,
    RuntimeInstance,
    SchedulerJobPolicy,
)
from app.customer_media.models import (
    CustomerMediaBatch,
    CustomerMediaAsset,
    CustomerMediaReview,
    CustomerPortalAccount,
    CustomerPortalSession,
    CustomerMediaDownload,
)
from app.agent_runtime.models import (
    AgentProfile,
    AgentSession,
    AgentRun,
    AgentEvent,
    AgentArtifact,
)
from app.semifinished.models import (
    CartPlan,
    InventoryBalance,
    InventoryLedger,
    InvoiceAllocation,
    ProductComponent,
    ProductMapping,
    SemifinishedMaterial,
    SemifinishedOrder,
    SemifinishedOrderItem,
)
from app.integration.models import IntegrationApp, InvoiceIngestRequest
from app.whatsapp_translation.models import (
    TranslationDevice,
    TranslationPairing,
    TranslationUsageDaily,
)

from app.receipt.models import Receipt, ReceiptIntent, ReceiptAttachment, ReceiptLog

__all__ = [
    "Receipt", "ReceiptIntent", "ReceiptAttachment", "ReceiptLog",
    # 提成系统自有表
    "EmployeeAttributeHistory",
    "SupervisorRelationHistory",
    "CustomerCommissionSnapshot",
    "SyncedPayment",
    "CommissionBatch",
    "CommissionDetail",
    "PaymentCommissionStatus",
    # 业务库只读映射
    "UserBasic",
    "CustomerInfo",
    "OkkiOrder",
    "OkkiReceipt",
    # 物流跟踪
    "ShipmentStaging",
    "ShipmentTracking",
    "TrackingEvent",
    "CarrierConfig",
    # 运单录入
    "Waybill",
    # 短链接
    "ArkShortLink",
    # 客户售后管理
    "AfterSalesCase",
    "AfterSalesEvidence",
    "AfterSalesAiRun",
    "AfterSalesReview",
    "AfterSalesEvent",
    "AfterSalesSopVersion",
    "AfterSalesNotificationLog",
    # AI 生图工作台
    "DesignImageSession",
    "DesignImageMessage",
    "DesignImageAsset",
    "DesignImageJob",
    "DesignImageJobAsset",
    # 客户产品效果图门户
    "CustomerImageProduct",
    "CustomerImageProductAsset",
    "CustomerImageProductOption",
    "CustomerImageOptionValue",
    "CustomerImageInvite",
    "CustomerImageInviteProduct",
    "CustomerImageAsset",
    "CustomerImageGeneration",
    # AI 方案对话
    "AiChatSession",
    "AiChatMessage",
    "AiChatAttachment",
    # Unified customer core
    "CustomerAccount",
    "CustomerName",
    "CustomerExternalIdentity",
    "CustomerRelationship",
    "CustomerAssignment",
    "CustomerContact",
    "CustomerContactPoint",
    "CustomerContactRelationship",
    "CustomerSourceRecord",
    "CustomerFact",
    "CustomerEvent",
    "CustomerAnnotation",
    "CustomerQualificationReview",
    "CustomerProfileVersion",
    "CustomerAgentContext",
    "CustomerConversation",
    "CustomerMessage",
    "CustomerConversationAnalysis",
    "CustomerOrder",
    "CustomerOrderItem",
    "CustomerResearchTask",
    "CustomerSyncCursor",
    "CustomerFactEvidenceLink",
    "CustomerFactConflict",
    "CustomerListProjection",
    "CustomerChangeProposal",
    "CustomerAgentRunScope",
    "CustomerSuppressionRegistry",
    "CustomerResolutionKey",
    "CustomerTargetMatch",
    "CustomerAcquisitionAttribution",
    "CustomerOpportunity",
    "CustomerOpportunityEvent",
    "CustomerAction",
    # 私海客户工作台（PCW）
    "CustomerWorkItem",
    "CustomerEvaluationRun",
    "CustomerEvaluationItem",
    "CustomerFactReview",
    "ConversationBinding",
    "ConversationBindingEvent",
    "ConversationAnalysisJob",
    "OrderAnalysisBatchMap",
    "ReorderWindow",
    "MonitorSubscription",
    "MonitorEvent",
    "MonitorEventSource",
    "MaintenancePlan",
    "MaintenanceOccurrence",
    "SampleCase",
    "ShipmentOrderLink",
    "Campaign",
    "OperationReceipt",
    "CustomerNotificationDelivery",
    # 智能获客
    "AcquisitionProfile",
    "SearchJob",
    "SearchResult",
    "SearchResultSource",
    "PublicPoolBatch",
    # Knowledge base
    "KnowledgeLibrary",
    "KnowledgeLibraryMember",
    "KnowledgeDocument",
    "KnowledgeRevision",
    "KnowledgeApprovalRequest",
    "KnowledgeAuditLog",
    "KnowledgeSection",
    "KnowledgeIndexState",
    "KnowledgeRevisionMeta",
    "KnowledgeSectionMeta",
    "KnowledgeDisclosure",
    "KnowledgeRevisionFlag",
    # 订单经营 AI 简报
    "OrderIntelligenceBriefJob",
    "ProductSalesNameMapping",
    "ProductSalesAiInsight",
    # 运行与自动化中心
    "JobRun",
    "OperationAudit",
    "RuntimeHeartbeat",
    "RuntimeInstance",
    "SchedulerJobPolicy",
    "CustomerMediaBatch",
    "CustomerMediaAsset",
    "CustomerMediaReview",
    "CustomerPortalAccount",
    "CustomerPortalSession",
    "CustomerMediaDownload",
    # AI Agent 控制面
    "AgentProfile",
    "AgentSession",
    "AgentRun",
    "AgentEvent",
    "AgentArtifact",
    # 半成品订单与库存
    "SemifinishedMaterial",
    "ProductMapping",
    "ProductComponent",
    "SemifinishedOrder",
    "SemifinishedOrderItem",
    "InventoryBalance",
    "InventoryLedger",
    "CartPlan",
    "InvoiceAllocation",
    # 外部发票接入
    "IntegrationApp",
    "InvoiceIngestRequest",
]

from app.domestic_decision import models as _domestic_decision_models  # noqa: F401
# Customer order portal metadata for Alembic and bootstrap.
from app.portal import models as _order_portal_models  # noqa: F401
# System navigation preferences must be visible to Alembic target_metadata.
from app.system import models as _system_models  # noqa: F401
from app.inkboard import models as _inkboard_models  # noqa: F401
from app.commerce_transition import models as _commerce_transition_models  # noqa: F401
from app.commerce_shadow import models as _commerce_shadow_models  # noqa: F401
from app.sales_return import models as _sales_return_models  # noqa: F401
# Swatch library FKs reach ark_customer_accounts / ark_color_palette; keep both in metadata.
from app.color import models as _color_models  # noqa: F401
from app.color import swatch_library_models as _color_library_models  # noqa: F401

from app.system.navigation_config_models import NavigationConfig, NavigationVersion, NavigationConfigAudit
from app.client_desk import models as _client_desk_models  # noqa: F401
from app.alibaba_feed import models as _alibaba_feed_models  # noqa: F401
from app.invoice import customer_sync_models as _customer_sync_models  # noqa: F401
# Customer dedup lookup audit (rate limiting + abuse trail).
from app.customer_dedup import models as _customer_dedup_models  # noqa: F401
