"""Startup dictionary seeds for Enterprise Knowledge Hub enums and stopwords (KH-7)."""

from __future__ import annotations

import logging

from sqlalchemy import inspect as sa_inspect
from sqlalchemy.orm import Session

from app.core.database import SessionLocal
from app.core.time import beijing_now
from app.system.models import SysDict
from app.whatsapp_translation.inquiry_must_ask import MUST_ASK_DICT_TYPE

logger = logging.getLogger("commission")

# (dict_type, code, label, sort, remark)
KNOWLEDGE_HUB_DICT_SEEDS: tuple[tuple[str, str, str, int, str | None], ...] = (
    # 12 L1 skeleton categories (Optimization §2.4 & Prototype CATS)
    ("knowledge_type", "market", "市场与竞品洞察", 1, "市场规模、趋势、竞品动态与打法分析"),
    ("knowledge_type", "product", "产品讲解", 2, "SKU 系列、核心卖点、产品线结构说明"),
    ("knowledge_type", "craft", "发质工艺、色彩与洗护规范", 3, "发质等级、漂染工艺、色号体系及洗护保养"),
    ("knowledge_type", "segment", "目标市场与客群定位", 4, "区域市场偏好、渠道与客户分层定位"),
    ("knowledge_type", "persona", "客户画像", 5, "典型采购角色、痛点与决策要素"),
    ("knowledge_type", "proof", "核心优势与证据", 6, "工厂资质、品控数据、客户案例与背书"),
    ("knowledge_type", "sop", "销售 SOP", 7, "开发跟进、报价谈判、样单到大货流程"),
    ("knowledge_type", "tier", "分层跟进策略", 8, "按客户等级与生命周期阶段的触达节奏"),
    ("knowledge_type", "asset", "素材匹配规则", 9, "不同场景下的图册、视频与对比图匹配规则"),
    ("knowledge_type", "faq", "百问百答", 10, "高频客户疑问与异议处理标准答复"),
    ("knowledge_type", "terms", "交易与售后条款", 11, "MOQ、交期、付款、运费与售后赔付条款"),
    ("knowledge_type", "redline", "红线与禁用口径", 12, "严禁承诺、禁用话术与合规红线约束"),
    # Unit kinds
    ("knowledge_unit_kind", "policy", "政策条款", 1, "正式制度、价格或合规规则"),
    ("knowledge_unit_kind", "faq", "问答", 2, "标准 Q&A 知识单元"),
    ("knowledge_unit_kind", "objection", "异议应对", 3, "客户异议拆解与回应要点"),
    ("knowledge_unit_kind", "sop_step", "SOP 步骤", 4, "执行动作与阶段流转指引"),
    ("knowledge_unit_kind", "rule", "规则说明", 5, "通用业务判定与操作规范"),
    ("knowledge_unit_kind", "case_note", "案例要点", 6, "成交复盘与客户案例摘要"),
    # Applicability dimensions
    ("knowledge_market", "all", "全部市场", 1, None),
    ("knowledge_market", "eu_us", "欧美线", 2, None),
    ("knowledge_market", "africa", "非洲线", 3, None),
    ("knowledge_market", "middle_east", "中东", 4, None),
    ("knowledge_market", "sea", "东南亚", 5, None),
    ("knowledge_market", "latam", "拉美", 6, None),
    ("knowledge_customer_type", "wholesaler", "批发商", 1, None),
    ("knowledge_customer_type", "salon", "沙龙/连锁", 2, None),
    ("knowledge_customer_type", "retailer", "零售/电商", 3, None),
    ("knowledge_customer_type", "brand", "品牌商", 4, None),
    ("knowledge_customer_type", "stylist", "发型师", 5, None),
    ("knowledge_product_line", "all", "全部产品线", 1, None),
    ("knowledge_product_line", "stock_weft", "现货发帘", 2, None),
    ("knowledge_product_line", "genius_weft", "天才发帘", 3, None),
    ("knowledge_product_line", "tape_in", "胶带接发", 4, None),
    ("knowledge_product_line", "clip_in", "卡子接发", 5, None),
    ("knowledge_product_line", "keratin_tip", "角蛋白接发", 6, None),
    ("knowledge_product_line", "topper_wig", "头套/发块", 7, None),
    ("knowledge_product_line", "custom_color", "定制色", 8, None),
    # Retrieval stopwords (high-frequency 2-char Chinese filler bigrams)
    ("knowledge_stopword", "sw_women", "我们", 1, "检索停用词"),
    ("knowledge_stopword", "sw_nimen", "你们", 2, "检索停用词"),
    ("knowledge_stopword", "sw_kehu", "客户", 3, "检索停用词"),
    ("knowledge_stopword", "sw_gongsi", "公司", 4, "检索停用词"),
    ("knowledge_stopword", "sw_keyi", "可以", 5, "检索停用词"),
    ("knowledge_stopword", "sw_zhege", "这个", 6, "检索停用词"),
    ("knowledge_stopword", "sw_shenme", "什么", 7, "检索停用词"),
    ("knowledge_stopword", "sw_zenme", "怎么", 8, "检索停用词"),
)


def seed_knowledge_hub_dicts_in_db(db: Session) -> int:
    """Insert missing sys_dict rows idempotently without overwriting admin edits."""
    if not sa_inspect(db.get_bind()).has_table(SysDict.__tablename__):
        return 0
    dict_types = sorted({row[0] for row in KNOWLEDGE_HUB_DICT_SEEDS})
    existing = {
        (row.type, row.code)
        for row in db.query(SysDict.type, SysDict.code).filter(SysDict.type.in_(dict_types)).all()
    }
    now = beijing_now()
    added = 0
    for dict_type, code, label, sort, remark in KNOWLEDGE_HUB_DICT_SEEDS:
        if (dict_type, code) in existing:
            continue
        db.add(
            SysDict(
                type=dict_type,
                code=code,
                label=label,
                sort=sort,
                is_active=True,
                remark=remark,
                created_at=now,
                updated_at=now,
            )
        )
        added += 1
    # The generic dictionary page only lists types that already have a row. Keep
    # one explicitly inactive example so admins can maintain the type without
    # changing production reply behavior before they configure it. The type is
    # reseeded only when it has no rows at all, so deleting every row brings back
    # one inactive example on the next start; disable rows instead of deleting.
    if db.query(SysDict.id).filter(SysDict.type == MUST_ASK_DICT_TYPE).first() is None:
        db.add(
            SysDict(
                type=MUST_ASK_DICT_TYPE,
                code="example_must_ask",
                label="示例必问项（请管理员修改并启用）",
                sort=10,
                is_active=False,
                remark="示例判定：客户已明确提供该项信息，或明确拒答；请替换为实际项名与判定说明。",
                created_at=now,
                updated_at=now,
            )
        )
        added += 1
    if added:
        db.flush()
    return added


def seed_knowledge_hub_dicts() -> None:
    """Seed Knowledge Hub sys_dict entries at startup (non-blocking on error)."""
    try:
        with SessionLocal() as db:
            added = seed_knowledge_hub_dicts_in_db(db)
            if added:
                db.commit()
                logger.info("seeded knowledge hub sys_dict rows=%d", added)
    except Exception as exc:
        logger.warning("knowledge hub dict seed skipped: %s", exc)
        print(f"knowledge hub dict seed skipped: {exc}", flush=True)
