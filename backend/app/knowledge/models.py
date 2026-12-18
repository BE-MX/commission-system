"""SQLAlchemy models for the native knowledge base."""

from datetime import datetime, timedelta, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects import mysql

from app.ai.models import AiCallLog, AiPreset  # noqa: F401 -- register FK targets
from app.core.database import Base
from app.core.time import beijing_now

_USER_ID_TYPE = Integer().with_variant(mysql.INTEGER(unsigned=True), "mysql")
_BOOL_FLAG_TYPE = Boolean().with_variant(mysql.TINYINT(display_width=1), "mysql")
_LONG_TEXT_TYPE = Text().with_variant(mysql.MEDIUMTEXT(), "mysql")


def bj_now() -> datetime:
    return beijing_now()


class KnowledgeLibrary(Base):
    __tablename__ = "ark_knowledge_libraries"

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    name = Column(String(128), nullable=False, comment="知识库名称")
    managed_by = Column(String(32), nullable=True, comment="业务托管域；托管库只允许对应服务写入")
    description = Column(String(512), nullable=True, comment="用途说明")
    category = Column(String(16), nullable=False, comment="company/department/personal")
    visibility = Column(
        String(16),
        nullable=False,
        default="members",
        server_default="members",
        comment="可读范围：members=仅成员 / all_readers=全员只读",
    )
    status = Column(String(16), nullable=False, default="active", comment="active/archived")
    created_by = Column(Integer, nullable=False, comment="创建人用户ID")
    created_at = Column(DateTime, nullable=False, default=bj_now, comment="创建时间")
    updated_at = Column(DateTime, nullable=False, default=bj_now, onupdate=bj_now, comment="更新时间")
    deleted_at = Column(DateTime, nullable=True, comment="软删除时间")


class KnowledgeLibraryMember(Base):
    __tablename__ = "ark_knowledge_library_members"

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    library_id = Column(BigInteger, ForeignKey("ark_knowledge_libraries.id", ondelete="CASCADE"), nullable=False, comment="知识库ID")
    user_id = Column(Integer, nullable=False, comment="方舟用户ID")
    role = Column(String(16), nullable=False, comment="viewer/editor/reviewer/admin")
    created_by = Column(Integer, nullable=False, comment="配置人用户ID")
    created_at = Column(DateTime, nullable=False, default=bj_now, comment="创建时间")
    updated_at = Column(DateTime, nullable=False, default=bj_now, onupdate=bj_now, comment="更新时间")

    __table_args__ = (
        UniqueConstraint("library_id", "user_id", name="uq_knowledge_member_library_user"),
        Index("idx_knowledge_member_user", "user_id", "library_id"),
    )


class KnowledgeDocument(Base):
    __tablename__ = "ark_knowledge_documents"

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    library_id = Column(BigInteger, ForeignKey("ark_knowledge_libraries.id", ondelete="CASCADE"), nullable=False, comment="知识库ID")
    parent_id = Column(BigInteger, ForeignKey("ark_knowledge_documents.id", ondelete="RESTRICT"), nullable=True, comment="父目录ID")
    node_type = Column(String(16), nullable=False, default="document", comment="folder/document")
    title = Column(String(256), nullable=False, comment="节点标题")
    sort_order = Column(Integer, nullable=False, default=0, comment="同级排序")
    status = Column(String(16), nullable=False, default="draft", comment="draft/pending/published")
    draft_revision_id = Column(BigInteger, nullable=True, comment="当前草稿修订ID")
    published_revision_id = Column(BigInteger, nullable=True, comment="线上发布修订ID")
    pending_approval_id = Column(BigInteger, nullable=True, comment="当前待审请求ID")
    created_by = Column(Integer, nullable=False, comment="创建人用户ID")
    created_at = Column(DateTime, nullable=False, default=bj_now, comment="创建时间")
    updated_at = Column(DateTime, nullable=False, default=bj_now, onupdate=bj_now, comment="更新时间")
    deleted_at = Column(DateTime, nullable=True, comment="软删除时间")

    __table_args__ = (
        Index("idx_knowledge_document_tree", "library_id", "parent_id", "sort_order"),
    )


class KnowledgeRevision(Base):
    __tablename__ = "ark_knowledge_revisions"

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    document_id = Column(BigInteger, ForeignKey("ark_knowledge_documents.id", ondelete="CASCADE"), nullable=False, comment="文档ID")
    version_no = Column(Integer, nullable=False, comment="文档内自增版本号")
    title = Column(String(256), nullable=False, comment="标题快照")
    content_json = Column(JSON, nullable=False, comment="Tiptap JSON事实源")
    content_text = Column(Text, nullable=False, comment="搜索与Agent纯文本")
    created_by = Column(Integer, nullable=False, comment="作者用户ID")
    created_at = Column(DateTime, nullable=False, default=bj_now, comment="创建时间")

    __table_args__ = (
        UniqueConstraint("document_id", "version_no", name="uq_knowledge_revision_document_version"),
        Index("idx_knowledge_revision_document", "document_id", "created_at"),
    )


class KnowledgeApprovalRequest(Base):
    __tablename__ = "ark_knowledge_approval_requests"

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    document_id = Column(BigInteger, ForeignKey("ark_knowledge_documents.id", ondelete="CASCADE"), nullable=False, comment="文档ID")
    revision_id = Column(BigInteger, ForeignKey("ark_knowledge_revisions.id", ondelete="RESTRICT"), nullable=False, comment="冻结待审修订ID")
    status = Column(String(16), nullable=False, default="pending", comment="pending/approved/rejected/cancelled")
    pending_slot = Column(Integer, nullable=True, default=1, comment="待审唯一槽位，终态为NULL")
    submitted_by = Column(Integer, nullable=False, comment="提交人用户ID")
    reviewed_by = Column(Integer, nullable=True, comment="审核人用户ID")
    remark = Column(String(512), nullable=True, comment="审批意见或驳回原因")
    created_at = Column(DateTime, nullable=False, default=bj_now, comment="提交时间")
    reviewed_at = Column(DateTime, nullable=True, comment="审核时间")

    __table_args__ = (
        UniqueConstraint("document_id", "pending_slot", name="uq_knowledge_approval_pending"),
        Index("idx_knowledge_approval_status", "status", "created_at"),
    )


class KnowledgeAuditLog(Base):
    __tablename__ = "ark_knowledge_audit_logs"

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    library_id = Column(BigInteger, nullable=False, comment="知识库ID快照")
    actor_user_id = Column(Integer, nullable=False, comment="操作人用户ID")
    action = Column(String(32), nullable=False, comment="动作代码")
    object_type = Column(String(16), nullable=False, comment="对象类型")
    object_id = Column(BigInteger, nullable=True, comment="对象ID")
    revision_id = Column(BigInteger, nullable=True, comment="关联修订ID")
    detail = Column(JSON, nullable=True, comment="结构化附加信息")
    created_at = Column(DateTime, nullable=False, default=bj_now, comment="发生时间")

    __table_args__ = (Index("idx_knowledge_audit_library_time", "library_id", "created_at"),)


class KnowledgeAsset(Base):
    __tablename__ = "ark_knowledge_assets"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    library_id = Column(BigInteger, ForeignKey("ark_knowledge_libraries.id", ondelete="CASCADE"), nullable=False)
    storage_path = Column(String(512), nullable=False)
    original_name = Column(String(255), nullable=False)
    mime_type = Column(String(64), nullable=False)
    file_size = Column(BigInteger, nullable=False)
    width = Column(Integer, nullable=False)
    height = Column(Integer, nullable=False)
    sha256 = Column(String(64), nullable=False)
    status = Column(String(16), nullable=False, default="temporary", comment="temporary/attached")
    created_by = Column(Integer, nullable=False)
    expires_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=bj_now)
    deleted_at = Column(DateTime, nullable=True)

    __table_args__ = (
        Index("idx_kn_asset_library_created", "library_id", "created_at"),
        Index("idx_kn_asset_expiry", "status", "expires_at"),
    )


class KnowledgeRevisionAsset(Base):
    __tablename__ = "ark_knowledge_revision_assets"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    revision_id = Column(BigInteger, ForeignKey("ark_knowledge_revisions.id", ondelete="CASCADE"), nullable=False)
    asset_id = Column(BigInteger, ForeignKey("ark_knowledge_assets.id", ondelete="RESTRICT"), nullable=False)
    position = Column(Integer, nullable=False)

    __table_args__ = (
        UniqueConstraint("revision_id", "asset_id", name="uq_kn_rev_asset"),
        Index("idx_kn_rev_asset_asset", "asset_id", "revision_id"),
    )


class KnowledgeAiProfile(Base):
    __tablename__ = "ark_knowledge_ai_profiles"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    name = Column(String(128), nullable=False)
    description = Column(String(512), nullable=True)
    preset_id = Column(Integer, ForeignKey("ark_ai_presets.id", ondelete="RESTRICT"), nullable=False)
    format_prompt = Column(Text, nullable=True)
    enhance_prompt = Column(Text, nullable=True)
    retrieval_limit = Column(Integer, nullable=False, default=5)
    context_char_limit = Column(Integer, nullable=False, default=30000)
    allow_cross_library = Column(Boolean, nullable=False, default=False)
    require_citations = Column(Boolean, nullable=False, default=True)
    max_document_chars = Column(Integer, nullable=False, default=30000)
    daily_limit = Column(Integer, nullable=False, default=20)
    max_concurrent_per_user = Column(Integer, nullable=False, default=2)
    config_version = Column(Integer, nullable=False, default=1)
    is_enabled = Column(Boolean, nullable=False, default=True)
    created_by = Column(Integer, nullable=False)
    created_at = Column(DateTime, nullable=False, default=bj_now)
    updated_at = Column(DateTime, nullable=False, default=bj_now, onupdate=bj_now)
    deleted_at = Column(DateTime, nullable=True)

    __table_args__ = (Index("idx_kn_ai_profile_enabled", "is_enabled", "deleted_at"),)


class KnowledgeAiProfileSource(Base):
    __tablename__ = "ark_knowledge_ai_profile_sources"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    profile_id = Column(BigInteger, ForeignKey("ark_knowledge_ai_profiles.id", ondelete="CASCADE"), nullable=False)
    library_id = Column(BigInteger, ForeignKey("ark_knowledge_libraries.id", ondelete="CASCADE"), nullable=False)

    __table_args__ = (
        UniqueConstraint("profile_id", "library_id", name="uq_kn_ai_src"),
        Index("idx_kn_ai_src_library", "library_id", "profile_id"),
    )


class KnowledgeAiProfileLog(Base):
    __tablename__ = "ark_knowledge_ai_profile_logs"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    profile_id = Column(BigInteger, ForeignKey("ark_knowledge_ai_profiles.id", ondelete="CASCADE"), nullable=False)
    actor_user_id = Column(Integer, nullable=False)
    action = Column(String(16), nullable=False)
    config_version = Column(Integer, nullable=False)
    detail = Column(JSON, nullable=True)
    created_at = Column(DateTime, nullable=False, default=bj_now)

    __table_args__ = (Index("idx_kn_ai_profile_log", "profile_id", "created_at"),)


class KnowledgeAiProfileTarget(Base):
    __tablename__ = "ark_knowledge_ai_profile_targets"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    profile_id = Column(BigInteger, ForeignKey("ark_knowledge_ai_profiles.id", ondelete="CASCADE"), nullable=False)
    library_id = Column(BigInteger, ForeignKey("ark_knowledge_libraries.id", ondelete="CASCADE"), nullable=False)

    __table_args__ = (
        UniqueConstraint("profile_id", "library_id", name="uq_kn_ai_tgt"),
        Index("idx_kn_ai_tgt_library", "library_id", "profile_id"),
    )


class KnowledgeAiJob(Base):
    __tablename__ = "ark_knowledge_ai_jobs"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    document_id = Column(BigInteger, ForeignKey("ark_knowledge_documents.id", ondelete="CASCADE"), nullable=False)
    base_revision_id = Column(BigInteger, ForeignKey("ark_knowledge_revisions.id", ondelete="RESTRICT"), nullable=False)
    owner_user_id = Column(Integer, nullable=False)
    profile_id = Column(BigInteger, ForeignKey("ark_knowledge_ai_profiles.id", ondelete="RESTRICT"), nullable=False)
    mode = Column(String(16), nullable=False, comment="format/enhance")
    status = Column(String(16), nullable=False, default="queued")
    idempotency_key = Column(String(64), nullable=False)
    config_snapshot = Column(JSON, nullable=False)
    result_json = Column(JSON, nullable=True)
    comparison_json = Column(JSON, nullable=True)
    ai_call_log_id = Column(BigInteger, ForeignKey("ark_ai_call_logs.id", ondelete="RESTRICT"), nullable=True)
    verification_ai_call_log_id = Column(
        BigInteger, ForeignKey("ark_ai_call_logs.id", ondelete="RESTRICT"),
        nullable=True, comment="独立语义审计 AI 调用日志",
    )
    applied_revision_id = Column(BigInteger, ForeignKey("ark_knowledge_revisions.id", ondelete="RESTRICT"), nullable=True)
    claimed_by = Column(String(128), nullable=True)
    lease_token = Column(String(64), nullable=True)
    lease_expires_at = Column(DateTime, nullable=True)
    claim_count = Column(Integer, nullable=False, default=0)
    error_code = Column(String(64), nullable=True)
    error_message = Column(Text, nullable=True)
    input_tokens = Column(Integer, nullable=True)
    output_tokens = Column(Integer, nullable=True)
    total_tokens = Column(Integer, nullable=True)
    started_at = Column(DateTime, nullable=True)
    finished_at = Column(DateTime, nullable=True)
    applied_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, nullable=False, default=bj_now)

    __table_args__ = (
        UniqueConstraint("owner_user_id", "idempotency_key", name="uq_kn_ai_job_owner_idem"),
        Index("idx_kn_ai_job_claim", "status", "lease_expires_at", "created_at"),
        Index("idx_kn_ai_job_doc_created", "document_id", "created_at"),
        Index("idx_kn_ai_job_owner_created", "owner_user_id", "created_at", "status"),
    )


class KnowledgeAiJobSource(Base):
    __tablename__ = "ark_knowledge_ai_job_sources"

    id = Column(BigInteger, primary_key=True, autoincrement=True)
    job_id = Column(BigInteger, ForeignKey("ark_knowledge_ai_jobs.id", ondelete="CASCADE"), nullable=False)
    library_id = Column(BigInteger, ForeignKey("ark_knowledge_libraries.id", ondelete="RESTRICT"), nullable=False)
    document_id = Column(BigInteger, ForeignKey("ark_knowledge_documents.id", ondelete="RESTRICT"), nullable=False)
    revision_id = Column(BigInteger, ForeignKey("ark_knowledge_revisions.id", ondelete="RESTRICT"), nullable=False)
    title_snapshot = Column(String(256), nullable=False)
    score = Column(Integer, nullable=False, default=0)
    position = Column(Integer, nullable=False)

    __table_args__ = (
        UniqueConstraint("job_id", "revision_id", name="uq_kn_ai_job_source"),
        Index("idx_kn_ai_job_source_pos", "job_id", "position"),
    )


class KnowledgeSection(Base):
    __tablename__ = "ark_knowledge_sections"

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    library_id = Column(
        BigInteger,
        ForeignKey("ark_knowledge_libraries.id", ondelete="CASCADE"),
        nullable=False,
        comment="所属知识库ID",
    )
    document_id = Column(
        BigInteger,
        ForeignKey("ark_knowledge_documents.id", ondelete="CASCADE"),
        nullable=False,
        comment="所属文档ID",
    )
    revision_id = Column(
        BigInteger,
        ForeignKey("ark_knowledge_revisions.id", ondelete="CASCADE"),
        nullable=False,
        comment="所属修订ID",
    )
    section_index = Column(Integer, nullable=False, comment="段序号，从0开始")
    chunk_no = Column(Integer, nullable=False, default=0, server_default="0", comment="段内子块序号，0为整段")
    heading_path = Column(JSON, nullable=True, comment="H1-H6标题路径JSON数组")
    title = Column(String(256), nullable=False, default="", server_default="", comment="末级标题文本")
    body_text = Column(_LONG_TEXT_TYPE, nullable=False, comment="不含标题的正文纯文本")
    section_text = Column(_LONG_TEXT_TYPE, nullable=False, comment="含标题的段落完整纯文本")
    content_hash = Column(String(64), nullable=False, comment="段落文本SHA-256哈希")
    is_heading_only = Column(
        _BOOL_FLAG_TYPE,
        nullable=False,
        default=False,
        server_default="0",
        comment="是否纯标题段（不进检索召回）",
    )
    created_at = Column(DateTime, nullable=False, default=bj_now, comment="创建北京时间")

    __table_args__ = (
        UniqueConstraint("revision_id", "section_index", "chunk_no", name="uq_kn_sec_rev_idx_chunk"),
        Index("ix_kn_sec_doc_rev", "document_id", "revision_id"),
        Index("ix_kn_sec_lib", "library_id"),
        Index("ix_kn_sec_hash", "content_hash"),
        {"comment": "企业知识中枢已发布段落索引表"},
    )


class KnowledgeIndexState(Base):
    __tablename__ = "ark_knowledge_index_states"

    id = Column(Integer, primary_key=True, autoincrement=False, default=1, comment="单行固定主键1")
    generation = Column(BigInteger, nullable=False, default=1, server_default="1", comment="全局检索索引代次")
    is_disclosures_imported = Column(
        _BOOL_FLAG_TYPE,
        nullable=False,
        default=False,
        server_default="0",
        comment="是否已完成对客口径历史配置导入切换",
    )
    has_skipped_mandatory = Column(
        _BOOL_FLAG_TYPE,
        nullable=False,
        default=False,
        server_default="0",
        comment="最近一次历史配置导入是否存在跳过的必带红线",
    )
    disclosures_version = Column(
        BigInteger,
        nullable=False,
        default=1,
        server_default="1",
        comment="对客授权口径配置版本号",
    )
    updated_at = Column(DateTime, nullable=False, default=bj_now, onupdate=bj_now, comment="最后更新北京时间")

    __table_args__ = (
        CheckConstraint("id = 1", name="chk_ark_kn_idx_state_singleton"),
        {"comment": "企业知识中枢全局检索索引代次单行状态表"},
    )


class KnowledgeRevisionMeta(Base):
    __tablename__ = "ark_knowledge_revision_metas"

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    revision_id = Column(
        BigInteger,
        ForeignKey("ark_knowledge_revisions.id", ondelete="CASCADE"),
        nullable=False,
        comment="所属修订ID",
    )
    knowledge_type = Column(String(64), nullable=False, default="general", server_default="general", comment="知识12类骨架编码")
    unit_kind = Column(String(32), nullable=False, default="rule", server_default="rule", comment="知识单元类型编码")
    applicability = Column(JSON, nullable=True, comment="适用范围元数据JSON")
    authority_level = Column(
        String(32),
        nullable=False,
        default="standard",
        server_default="standard",
        comment="权威等级：policy/sop/experience/standard",
    )
    is_active = Column(
        _BOOL_FLAG_TYPE,
        nullable=False,
        default=False,
        server_default="0",
        comment="是否随当前发布修订激活",
    )
    has_empty_sections = Column(
        _BOOL_FLAG_TYPE,
        nullable=False,
        default=False,
        server_default="0",
        comment="是否已确认正文切分为零段落",
    )
    source_occurred_at = Column(DateTime, nullable=True, comment="依据发生北京时间")
    review_due_at = Column(DateTime, nullable=True, comment="复审到期北京时间")
    valid_from = Column(Date, nullable=True, comment="生效日期（北京时间）")
    valid_until = Column(Date, nullable=True, comment="失效日期（北京时间）")
    owner_user_id = Column(_USER_ID_TYPE, nullable=True, comment="知识负责人用户ID")
    created_at = Column(DateTime, nullable=False, default=bj_now, comment="创建北京时间")
    updated_at = Column(DateTime, nullable=False, default=bj_now, onupdate=bj_now, comment="更新北京时间")

    __table_args__ = (
        UniqueConstraint("revision_id", name="uq_kn_rev_metas_revision"),
        Index("ix_kn_rev_metas_type_active", "knowledge_type", "is_active"),
        {"comment": "知识修订级结构化元数据表"},
    )


class KnowledgeSectionMeta(Base):
    __tablename__ = "ark_knowledge_section_metas"

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    revision_id = Column(
        BigInteger,
        ForeignKey("ark_knowledge_revisions.id", ondelete="CASCADE"),
        nullable=False,
        comment="所属修订ID",
    )
    section_index = Column(Integer, nullable=False, comment="段序号")
    content_hash = Column(String(64), nullable=False, comment="段落哈希继承锚点")
    audience = Column(
        String(32),
        nullable=False,
        default="internal",
        server_default="internal",
        comment="受众口径：internal/customer_request/redline",
    )
    aliases = Column(JSON, nullable=True, comment="检索与业务别名JSON数组")
    en_text = Column(_LONG_TEXT_TYPE, nullable=True, comment="核准或待审标准英文文本")
    is_en_verified = Column(
        _BOOL_FLAG_TYPE,
        nullable=False,
        default=False,
        server_default="0",
        comment="英文口径是否已确认；原文变更置false",
    )
    valid_from = Column(Date, nullable=True, comment="段级生效日期（北京时间）")
    valid_until = Column(Date, nullable=True, comment="段级失效日期（北京时间）")
    applicability = Column(JSON, nullable=True, comment="段级适用范围JSON，为空时继承修订级")
    created_at = Column(DateTime, nullable=False, default=bj_now, comment="创建北京时间")
    updated_at = Column(DateTime, nullable=False, default=bj_now, onupdate=bj_now, comment="更新北京时间")

    __table_args__ = (
        UniqueConstraint("revision_id", "section_index", name="uq_kn_sec_metas_rev_idx"),
        Index("ix_kn_sec_metas_hash", "revision_id", "content_hash"),
        {"comment": "知识段落级元数据与受众标签表"},
    )


class KnowledgeDisclosure(Base):
    __tablename__ = "ark_knowledge_disclosures"

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    document_id = Column(
        BigInteger,
        ForeignKey("ark_knowledge_documents.id", ondelete="CASCADE"),
        nullable=False,
        comment="所属文档ID",
    )
    revision_id = Column(
        BigInteger,
        ForeignKey("ark_knowledge_revisions.id", ondelete="RESTRICT"),
        nullable=False,
        comment="所属修订ID",
    )
    section_index = Column(Integer, nullable=False, comment="段序号")
    content_hash = Column(String(64), nullable=False, comment="授权绑定段落SHA-256哈希")
    purpose = Column(
        String(32),
        nullable=False,
        default="public_fact",
        server_default="public_fact",
        comment="用途：public_fact/constraint/method/blocked",
    )
    is_mandatory = Column(
        _BOOL_FLAG_TYPE,
        nullable=False,
        default=False,
        server_default="0",
        comment="是否必带合规约束",
    )
    is_shareable = Column(
        _BOOL_FLAG_TYPE,
        nullable=False,
        default=False,
        server_default="0",
        comment="是否允许一键对客复制原话",
    )
    has_price_authority = Column(
        _BOOL_FLAG_TYPE,
        nullable=False,
        default=False,
        server_default="0",
        comment="是否具备价格报价授权",
    )
    aliases = Column(JSON, nullable=True, comment="对外命中别名JSON数组")
    applicability = Column(String(240), nullable=True, comment="对客适用场景说明")
    valid_until = Column(Date, nullable=True, comment="对客授权有效期（北京时间）")
    policy_version = Column(String(64), nullable=True, comment="授权策略版本号")
    status = Column(
        String(16),
        nullable=False,
        default="needs_review",
        server_default="needs_review",
        comment="授权状态：active/needs_review/retired/returned/blocked",
    )
    approved_by = Column(_USER_ID_TYPE, nullable=True, comment="对客口径审批人用户ID")
    approved_at = Column(DateTime, nullable=True, comment="审批通过北京时间")
    return_note = Column(String(512), nullable=True, comment="退回修改原因或熔断备注")
    inherited_from_id = Column(
        BigInteger,
        ForeignKey("ark_knowledge_disclosures.id", ondelete="SET NULL"),
        nullable=True,
        comment="哈希继承来源授权ID",
    )
    created_by = Column(_USER_ID_TYPE, nullable=True, comment="创建人用户ID")
    created_at = Column(DateTime, nullable=False, default=bj_now, comment="创建北京时间")
    updated_at = Column(DateTime, nullable=False, default=bj_now, onupdate=bj_now, comment="更新北京时间")

    __table_args__ = (
        Index("ix_kn_disc_doc_status", "document_id", "status"),
        Index("ix_kn_disc_rev_sec", "revision_id", "section_index"),
        Index("ix_kn_disc_hash_status", "content_hash", "status"),
        {"comment": "对客知识口径授权单一真相源表"},
    )


class KnowledgeRevisionFlag(Base):
    __tablename__ = "ark_knowledge_revision_flags"

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    revision_id = Column(
        BigInteger,
        ForeignKey("ark_knowledge_revisions.id", ondelete="CASCADE"),
        nullable=False,
        comment="被标记修订ID",
    )
    flag = Column(String(16), nullable=False, comment="标记类型：withdrawn/tainted")
    reason = Column(String(512), nullable=True, comment="下架或污染原因")
    created_by = Column(_USER_ID_TYPE, nullable=False, comment="操作人用户ID")
    created_at = Column(DateTime, nullable=False, default=bj_now, comment="标记北京时间")

    __table_args__ = (
        UniqueConstraint("revision_id", "flag", name="uq_kn_rev_flag"),
        {"comment": "知识修订下架与污染标记表"},
    )


class KnowledgeUpdateItem(Base):
    __tablename__ = "ark_knowledge_update_items"

    id = Column(BigInteger, primary_key=True, autoincrement=True, comment="主键")
    source_type = Column(String(16), nullable=False, comment="来源类型：announcement/minutes/staff")
    source_id = Column(BigInteger, nullable=True, comment="公告发布修订ID或纪要ID；业务员提交为空")
    document_id = Column(
        BigInteger,
        ForeignKey("ark_knowledge_documents.id", ondelete="SET NULL"),
        nullable=True,
        comment="业务员提交时可选关联的知识文档ID",
    )
    title = Column(String(256), nullable=False, comment="一句话标题或决策要点")
    content = Column(_LONG_TEXT_TYPE, nullable=False, comment="待更新内容或业务员提交原文")
    suggested_refs = Column(JSON, nullable=True, comment="可能受影响的知识段落引用JSON数组")
    status = Column(
        String(16),
        nullable=False,
        default="open",
        server_default="open",
        comment="处理状态：open/done/ignored",
    )
    handle_note = Column(String(512), nullable=True, comment="处理说明；忽略时必填")
    created_by = Column(_USER_ID_TYPE, nullable=False, comment="提交人或触发人用户ID")
    created_at = Column(DateTime, nullable=False, default=bj_now, comment="创建北京时间")
    handled_by = Column(_USER_ID_TYPE, nullable=True, comment="处理人用户ID")
    handled_at = Column(DateTime, nullable=True, comment="处理北京时间")

    __table_args__ = (
        Index("ix_kn_update_source", "source_type", "source_id"),
        Index("ix_kn_update_status_created", "status", "created_at"),
        Index("ix_kn_update_document", "document_id"),
        {"comment": "企业知识中枢待更新列表"},
    )
