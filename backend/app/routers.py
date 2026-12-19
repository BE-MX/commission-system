"""集中注册所有 FastAPI router。新增业务模块时在此追加。"""

from fastapi import FastAPI
from app.trade.router import router as trade_router
from app.commerce_migration.router import router as commerce_migration_router

from app.api import (
    employee_router, supervisor_router, customer_router,
    payment_router, commission_router, report_router,
)
from app.api.short_link import router as short_link_router
from app.report.router import router as report_center_router
from app.tracking.router import router as tracking_router
from app.design.router import router as design_router
from app.auth.router import router as auth_router
from app.auth.admin_router import router as admin_router
from app.dingtalk.router import router as dingtalk_router
from app.dingtalk.callback import router as dingtalk_callback_router
from app.system.router import router as system_router
from app.ai.router import router as ai_router
from app.ai_gateway.router import router as ai_gateway_router, admin_router as ai_gateway_admin_router
from app.insight.router import router as insight_router
from app.project_radar.router import router as project_radar_router
from app.stock.router import router as stock_router
from app.cross_border.router import router as cross_border_router
from app.devlog.router import router as devlog_router
from app.factory_inbound.router import router as factory_inbound_router
from app.stock.public_router import router as stock_public_router
from app.asset.router import router as asset_router
from app.color.router import router as color_router
from app.color.swatch_library_router import router as color_library_router
from app.production.router import router as production_router
from app.production.local_router import router as local_production_router
from app.mini.router import router as mini_router
from app.governance.router import router as governance_router
from app.training.router import router as training_router
from app.task.router import router as task_router
from app.inkboard.router import router as inkboard_router
from app.whatsapp.router import router as whatsapp_router
from app.invoice.router import router as invoice_router
from app.invoice_shipping.router import router as invoice_shipping_router
from app.invoice_shipping.print_hub_router import router as print_assistant_router
from app.invoice.customer_reconcile_router import router as invoice_customer_reconcile_router
from app.invoice.commerce_router import router as invoice_commerce_router
from app.receipt.router import router as receipt_router
from app.expo.router import router as expo_router
from app.aftersales.router import router as aftersales_router
from app.mcp.token_admin import router as mcp_token_router
from app.pm.router import router as pm_router
from app.dashboard.router import router as dashboard_router
from app.domestic.router import router as domestic_router
from app.domestic.shipment_router import router as domestic_shipment_router
from app.domestic_decision.router import router as domestic_decision_router
from app.domestic_followup.router import router as domestic_followup_router
from app.festival.public_router import router as festival_public_router
from app.festival.router import router as festival_router
from app.card.router import router as card_admin_router
from app.card.public_router import router as card_public_router
from app.design_image.router import router as design_image_router
from app.ai_chat.router import router as ai_chat_router
from app.salary.router import router as salary_router
from app.customer_image.router import router as customer_image_router
from app.customer_image.public_router import (
    PublicSecurityHeadersMiddleware,
    router as customer_image_public_router,
)
from app.sales_automation.agent_router import router as sales_automation_agent_router
from app.sales_automation.router import router as sales_automation_router
from app.customer_dedup.router import router as customer_dedup_router
from app.customer.router import router as customer_hub_router
from app.knowledge.router import router as knowledge_router
from app.announcement.router import router as announcement_router
from app.order_intelligence.router import router as order_intelligence_router
from app.product_sales.router import router as product_sales_router
from app.operations.router import router as operations_router
from app.customer_media.router import router as customer_media_router
from app.customer_media.public_router import (
    PortalSecurityHeadersMiddleware,
    router as customer_media_public_router,
)
from app.agent_runtime.router import router as agent_runtime_router
from app.agent_runtime.worker_router import router as agent_runtime_worker_router
from app.agent_runtime.model_router import router as agent_runtime_model_router
from app.semifinished.router import router as semifinished_router
from app.integration.router import router as integration_router
from app.shipping_inspection.router import router as shipping_inspection_router
from app.whatsapp_translation.router import router as whatsapp_translation_router
from app.mail_outreach.router import router as mail_outreach_router
from app.colorwork.router import router as colorwork_router
from app.colorwork.proxy import router as colorwork_proxy_router
from app.battle_report.router import router as battle_report_router
from app.fx_settlement.router import router as fx_settlement_router
from app.perf_goal.router import router as perf_goal_router
from app.commerce_transition.router import router as commerce_transition_router
from app.commerce_shadow.router import router as commerce_shadow_router

from app.catalog.router import router as catalog_router
from app.inventory.router import router as inventory_router
from app.lot_inventory.router import router as lot_inventory_router
from app.qr_inventory.router import router as qr_inventory_router
from app.finance.router import router as finance_router
from app.commission.router import router as local_commission_router
from app.sales_return.router import router as sales_return_router


def register_routers(app: FastAPI) -> None:
    """注册所有业务路由到 FastAPI app"""
    app.include_router(catalog_router, prefix="/api/catalog", tags=["产品目录"])
    app.include_router(commerce_migration_router, prefix="/api/commerce-migration", tags=["交易历史承接"])
    app.include_router(inventory_router, prefix="/api/inventory", tags=["仓库与库存账"])
    app.include_router(lot_inventory_router, prefix="/api/lot-inventory", tags=["批次扫码仓"])
    app.include_router(qr_inventory_router, prefix="/api/qr-inventory", tags=["二维码扫码仓"])
    app.include_router(finance_router, prefix="/api/finance", tags=["本地收款与应收账"])
    app.include_router(local_commission_router, prefix="/api/commission/local", tags=["本地提成归属"])
    app.include_router(local_production_router, prefix="/api/production/local", tags=["本地生产与验收入库"])
    app.add_middleware(PublicSecurityHeadersMiddleware)
    app.include_router(domestic_decision_router, prefix="/api/domestic-decision", tags=["内贸经营决策"])
    app.include_router(domestic_followup_router, prefix="/api/domestic-followup", tags=["内贸客户跟进"])
    app.include_router(fx_settlement_router, prefix="/api/fx-settlement", tags=["结汇决策"])
    app.add_middleware(PortalSecurityHeadersMiddleware)
    app.include_router(auth_router, prefix="/api/auth", tags=["认证"])
    app.include_router(admin_router, prefix="/api/auth", tags=["用户角色管理"])
    app.include_router(employee_router, prefix="/api/v1/employee", tags=["员工属性"])
    app.include_router(trade_router, prefix="/api/trade", tags=["本地经营配置"])
    app.include_router(supervisor_router, prefix="/api/v1/supervisor", tags=["主管关系"])
    app.include_router(customer_router, prefix="/api/v1/customer", tags=["客户归属"])
    app.include_router(payment_router, prefix="/api/v1/payment", tags=["回款同步"])
    app.include_router(commission_router, prefix="/api/v1/commission", tags=["提成计算"])
    app.include_router(report_router, prefix="/api/v1/report", tags=["报表导出"])
    app.include_router(tracking_router, prefix="/api/v1/tracking", tags=["物流跟踪"])
    app.include_router(design_router, prefix="/api/design", tags=["设计预约"])
    app.include_router(dingtalk_router, prefix="/api/dingtalk", tags=["钉钉集成"])
    app.include_router(dingtalk_callback_router, prefix="/api", tags=["钉钉回调"])
    app.include_router(short_link_router, tags=["短链接"])
    app.include_router(system_router, prefix="/api/system", tags=["系统字典"])
    app.include_router(ai_router, prefix="/api/ai", tags=["AI 接入"])
    app.include_router(ai_gateway_router, prefix="/api/ai-gateway", tags=["站点 AI 调用"])
    app.include_router(ai_gateway_admin_router, prefix="/api/ai-gateway/admin", tags=["站点 AI 管理"])
    app.include_router(insight_router, prefix="/api/insight", tags=["方舟洞见"])
    app.include_router(project_radar_router, prefix="/api/project-radar", tags=["项目雷达"])
    app.include_router(stock_router, prefix="/api/stock", tags=["备货管理"])
    app.include_router(cross_border_router, prefix="/api/cross-border", tags=["跨境申报核对"])
    app.include_router(devlog_router, prefix="/api/devlog", tags=["方舟开发动态"])
    app.include_router(factory_inbound_router, prefix="/api/factory-inbound", tags=["工厂到货入库"])
    app.include_router(stock_public_router, prefix="/api/public/stock", tags=["对外库存查询"])
    app.include_router(semifinished_router, prefix="/api/semifinished", tags=["半成品订单与库存"])
    app.include_router(asset_router, prefix="/api/assets", tags=["素材管理"])
    app.include_router(color_router, prefix="/api/color", tags=["色彩管理"])
    app.include_router(color_library_router, prefix="/api/color/library", tags=["色板库与色差仪测量"])
    app.include_router(report_center_router, prefix="/api/report", tags=["报表中心"])
    app.include_router(production_router, prefix="/api/production", tags=["生产报工"])
    app.include_router(mini_router, prefix="/api/mini", tags=["微信小程序"])
    app.include_router(governance_router, prefix="/api/governance", tags=["数据概念治理"])
    app.include_router(training_router, prefix="/api/training", tags=["培训速递"])
    app.include_router(task_router, prefix="/api/task", tags=["任务中心"])
    app.include_router(inkboard_router, prefix="/api/inkboard", tags=["Kindle 看板"])
    app.include_router(whatsapp_router, prefix="/api/whatsapp", tags=["WhatsApp 同步"])
    from app.invoice.settlement_router import router as settlement_router
    app.include_router(settlement_router, prefix="/api", tags=["发货结算"])
    app.include_router(receipt_router, prefix="/api/receipts", tags=["回款单"])
    app.include_router(invoice_router, prefix="/api/invoice", tags=["Order Invoice"])
    app.include_router(print_assistant_router, prefix="/api/print-assistant", tags=["方舟打印助手"])
    app.include_router(invoice_shipping_router, prefix="/api/invoice-shipping", tags=["订单物流单"])
    app.include_router(invoice_customer_reconcile_router)
    app.include_router(invoice_commerce_router, prefix="/api/invoice/local", tags=["本地交易订单"])
    app.include_router(expo_router, prefix="/api/expo", tags=["展会 AI 试戴"])
    app.include_router(aftersales_router, prefix="/api/aftersales", tags=["客户售后管理"])
    app.include_router(mcp_token_router, prefix="/api/mcp", tags=["MCP 网关 token 管理"])
    app.include_router(pm_router, prefix="/api/pm", tags=["PM 项目资料协作站"])
    app.include_router(dashboard_router, prefix="/api/dashboard", tags=["工作台配置"])
    app.include_router(domestic_router, prefix="/api/domestic", tags=["内贸订单"])
    app.include_router(domestic_shipment_router, prefix="/api/domestic", tags=["内贸交付对账"])
    app.include_router(salary_router, prefix="/api/salary", tags=["薪资计算"])
    app.include_router(festival_public_router, prefix="/api/public/festival", tags=["采购节大屏"])
    app.include_router(festival_router, prefix="/api/festival", tags=["采购节大屏"])
    # card 管理路由（/admin/* 字面量路径）必须先于公开路由（/{slug}/*）注册，防路径参数吞噬
    app.include_router(card_admin_router, prefix="/api/card", tags=["名片管家"])
    app.include_router(card_public_router, prefix="/api/card", tags=["名片管家-公开"])
    app.include_router(design_image_router, prefix="/api/design-image", tags=["AI 生图工作台"])
    app.include_router(customer_image_public_router, prefix="/api/customer-image/public", tags=["客户生图门户-公开"])
    app.include_router(customer_image_router, prefix="/api/customer-image", tags=["客户生图门户"])
    app.include_router(ai_chat_router, prefix="/api/ai-chat", tags=["AI 方案对话"])
    app.include_router(customer_hub_router, prefix="/api/customer-hub", tags=["客户经营"])
    app.include_router(sales_automation_router, prefix="/api/sales-automation", tags=["智能获客"])
    app.include_router(sales_automation_agent_router, prefix="/api/sales-automation", tags=["智能获客-Agent"])
    from app.public_reactivation.router import router as public_reactivation_router
    app.include_router(public_reactivation_router, prefix="/api/public-reactivation", tags=["公海激活"])
    app.include_router(customer_dedup_router, prefix="/api/customer-dedup", tags=["客户查重"])
    app.include_router(knowledge_router, prefix="/api/knowledge", tags=["知识库"])
    app.include_router(announcement_router, prefix="/api/announcements", tags=["公告管理"])
    app.include_router(
        order_intelligence_router,
        prefix="/api/order-intelligence",
        tags=["订单经营智能分析"],
    )
    app.include_router(product_sales_router, prefix="/api/product-sales", tags=["产品风向标"])
    app.include_router(operations_router, prefix="/api/operations", tags=["运行与自动化中心"])
    app.include_router(agent_runtime_router, prefix="/api/agent-runtime", tags=["AI Agent 任务中心"])
    app.include_router(agent_runtime_worker_router, prefix="/api/agent-runtime/worker", tags=["AI Agent Worker"])
    app.include_router(agent_runtime_model_router, prefix="/api/agent-runtime/model", tags=["AI Agent 模型网关"])
    app.include_router(customer_media_public_router, prefix="/api/customer-media/portal", tags=["客户拍摄素材门户-公开"])
    app.include_router(customer_media_router, prefix="/api/customer-media", tags=["客户拍摄素材交付"])
    from app.portal.router import router as portal_router
    app.include_router(portal_router, prefix="/api/portal/v1", tags=["客户下单门户"])
    from app.portal.admin_router import router as portal_admin_router
    app.include_router(portal_admin_router, prefix="/api/portal/admin/v1", tags=["客户下单门户管理"])
    app.include_router(integration_router, prefix="/api/integrations", tags=["外部站点发票接入"])
    from app.shipping_inspection.waybill_photo_router import router as waybill_photo_router
    app.include_router(waybill_photo_router, prefix="/api", tags=["物流单照片"])
    app.include_router(shipping_inspection_router, prefix="/api/shipping-inspection", tags=["发货检验"])
    app.include_router(whatsapp_translation_router, prefix="/api/whatsapp-translation", tags=["WhatsApp 实时翻译"])
    app.include_router(mail_outreach_router, prefix="/api/mail-outreach", tags=["客户邮件触达"])
    app.include_router(colorwork_router, prefix="/api/colorwork", tags=["库存色块图工作台"])
    app.include_router(colorwork_proxy_router, prefix="/api/colorwork")
    app.include_router(battle_report_router, prefix="/api/battle-reports", tags=["临时战报"])
    app.include_router(perf_goal_router, prefix="/api/perf-goals", tags=["绩效目标"])
    app.include_router(commerce_transition_router, prefix="/api/commerce-transition", tags=["交易双路线管理"])
    app.include_router(commerce_shadow_router, prefix="/api/commerce-shadow", tags=["交易双路线核对"])
    app.include_router(sales_return_router, prefix="/api/sales-returns", tags=["退货单"])
    from app.client_desk.router import router as client_desk_router
    from app.client_desk.report_router import router as client_desk_report_router
    app.include_router(client_desk_router, prefix="/api/client-desk", tags=["我的私海"])
    app.include_router(client_desk_report_router, prefix="/api/client-desk", tags=["私海早报"])
    from app.client_desk.unlinked.router import router as client_desk_unlinked_router
    app.include_router(client_desk_unlinked_router, prefix="/api/client-desk/unlinked", tags=["私海未绑定线索"])
    from app.alibaba_feed.router import router as alibaba_feed_router
    from app.alibaba_feed.source_router import router as alibaba_feed_source_router
    app.include_router(alibaba_feed_router, prefix="/api/alibaba-feed/v1", tags=["阿里 Feed 接收"])
    app.include_router(alibaba_feed_source_router, prefix="/api/alibaba-feed", tags=["阿里 Feed 来源管理"])
    from app.alibaba_feed.business_router import router as alibaba_feed_business_router
    app.include_router(alibaba_feed_business_router, prefix="/api/alibaba-feed/business", tags=["阿里 TM 资料"])
