"""Add Knowledge Hub batch 1 schema (sections, metadata, disclosures, flags, library visibility)."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql

from app.core.time import beijing_now


revision = "303_knowledge_hub_batch1"
down_revision = "299_invoice_delegate_receipt"
branch_labels = None
depends_on = None

USER_ID = sa.Integer().with_variant(mysql.INTEGER(unsigned=True), "mysql")
BOOL_FLAG = sa.Boolean().with_variant(mysql.TINYINT(display_width=1), "mysql")
LONG_BODY = sa.Text().with_variant(mysql.MEDIUMTEXT(), "mysql")


def upgrade():
    with op.batch_alter_table("ark_knowledge_libraries") as batch:
        batch.add_column(
            sa.Column(
                "visibility",
                sa.String(length=16),
                nullable=False,
                server_default="members",
                comment="可读范围：members=仅成员 / all_readers=全员只读",
            )
        )
    op.execute(
        sa.text(
            "UPDATE ark_knowledge_libraries SET visibility = 'all_readers' "
            "WHERE category = 'company' AND managed_by IS NULL"
        )
    )

    op.create_table(
        "ark_knowledge_sections",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False, comment="主键"),
        sa.Column("library_id", sa.BigInteger(), nullable=False, comment="所属知识库ID"),
        sa.Column("document_id", sa.BigInteger(), nullable=False, comment="所属文档ID"),
        sa.Column("revision_id", sa.BigInteger(), nullable=False, comment="所属修订ID"),
        sa.Column("section_index", sa.Integer(), nullable=False, comment="段序号，从0开始"),
        sa.Column("chunk_no", sa.Integer(), nullable=False, server_default=sa.text("0"), comment="段内子块序号，0为整段"),
        sa.Column("heading_path", sa.JSON(), nullable=True, comment="H1-H6标题路径JSON数组"),
        sa.Column("title", sa.String(length=256), nullable=False, server_default="", comment="末级标题文本"),
        sa.Column("body_text", LONG_BODY, nullable=False, comment="不含标题的正文纯文本"),
        sa.Column("section_text", LONG_BODY, nullable=False, comment="含标题的段落完整纯文本"),
        sa.Column("content_hash", sa.String(length=64), nullable=False, comment="段落文本SHA-256哈希"),
        sa.Column(
            "is_heading_only",
            BOOL_FLAG,
            nullable=False,
            server_default=sa.text("0"),
            comment="是否纯标题段（不进检索召回）",
        ),
        sa.Column("created_at", sa.DateTime(), nullable=False, comment="创建北京时间"),
        sa.ForeignKeyConstraint(["library_id"], ["ark_knowledge_libraries.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["document_id"], ["ark_knowledge_documents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["revision_id"], ["ark_knowledge_revisions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("revision_id", "section_index", "chunk_no", name="uq_kn_sec_rev_idx_chunk"),
        comment="企业知识中枢已发布段落索引表",
    )
    op.create_index("ix_kn_sec_doc_rev", "ark_knowledge_sections", ["document_id", "revision_id"])
    op.create_index("ix_kn_sec_lib", "ark_knowledge_sections", ["library_id"])
    op.create_index("ix_kn_sec_hash", "ark_knowledge_sections", ["content_hash"])

    op.create_table(
        "ark_knowledge_index_states",
        sa.Column("id", sa.Integer(), autoincrement=False, nullable=False, comment="单行固定主键1"),
        sa.Column("generation", sa.BigInteger(), nullable=False, server_default=sa.text("1"), comment="全局检索索引代次"),
        sa.Column(
            "is_disclosures_imported",
            BOOL_FLAG,
            nullable=False,
            server_default=sa.text("0"),
            comment="是否已完成对客口径历史配置导入切换",
        ),
        sa.Column(
            "has_skipped_mandatory",
            BOOL_FLAG,
            nullable=False,
            server_default=sa.text("0"),
            comment="最近一次历史配置导入是否存在跳过的必带红线",
        ),
        sa.Column(
            "disclosures_version",
            sa.BigInteger(),
            nullable=False,
            server_default=sa.text("1"),
            comment="对客授权口径配置版本号",
        ),
        sa.Column("updated_at", sa.DateTime(), nullable=False, comment="最后更新北京时间"),
        sa.CheckConstraint("id = 1", name="chk_ark_kn_idx_state_singleton"),
        sa.PrimaryKeyConstraint("id"),
        comment="企业知识中枢全局检索索引代次单行状态表",
    )
    idx_state_tbl = sa.sql.table(
        "ark_knowledge_index_states",
        sa.column("id", sa.Integer),
        sa.column("generation", sa.BigInteger),
        sa.column("is_disclosures_imported", sa.Boolean),
        sa.column("has_skipped_mandatory", sa.Boolean),
        sa.column("disclosures_version", sa.BigInteger),
        sa.column("updated_at", sa.DateTime),
    )
    op.bulk_insert(
        idx_state_tbl,
        [
            {
                "id": 1,
                "generation": 1,
                "is_disclosures_imported": False,
                "has_skipped_mandatory": False,
                "disclosures_version": 1,
                "updated_at": beijing_now(),
            }
        ],
    )

    op.create_table(
        "ark_knowledge_revision_metas",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False, comment="主键"),
        sa.Column("revision_id", sa.BigInteger(), nullable=False, comment="所属修订ID"),
        sa.Column(
            "knowledge_type",
            sa.String(length=64),
            nullable=False,
            server_default="general",
            comment="知识12类骨架编码",
        ),
        sa.Column("unit_kind", sa.String(length=32), nullable=False, server_default="rule", comment="知识单元类型编码"),
        sa.Column("applicability", sa.JSON(), nullable=True, comment="适用范围元数据JSON"),
        sa.Column(
            "authority_level",
            sa.String(length=32),
            nullable=False,
            server_default="standard",
            comment="权威等级：policy/sop/experience/standard",
        ),
        sa.Column(
            "is_active",
            BOOL_FLAG,
            nullable=False,
            server_default=sa.text("0"),
            comment="是否随当前发布修订激活",
        ),
        sa.Column(
            "has_empty_sections",
            BOOL_FLAG,
            nullable=False,
            server_default=sa.text("0"),
            comment="是否已确认正文切分为零段落",
        ),
        sa.Column("source_occurred_at", sa.DateTime(), nullable=True, comment="依据发生北京时间"),
        sa.Column("review_due_at", sa.DateTime(), nullable=True, comment="复审到期北京时间"),
        sa.Column("valid_from", sa.Date(), nullable=True, comment="生效日期（北京时间）"),
        sa.Column("valid_until", sa.Date(), nullable=True, comment="失效日期（北京时间）"),
        sa.Column("owner_user_id", USER_ID, nullable=True, comment="知识负责人用户ID"),
        sa.Column("created_at", sa.DateTime(), nullable=False, comment="创建北京时间"),
        sa.Column("updated_at", sa.DateTime(), nullable=False, comment="更新北京时间"),
        sa.ForeignKeyConstraint(["revision_id"], ["ark_knowledge_revisions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("revision_id", name="uq_kn_rev_metas_revision"),
        comment="知识修订级结构化元数据表",
    )
    op.create_index("ix_kn_rev_metas_type_active", "ark_knowledge_revision_metas", ["knowledge_type", "is_active"])

    op.create_table(
        "ark_knowledge_section_metas",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False, comment="主键"),
        sa.Column("revision_id", sa.BigInteger(), nullable=False, comment="所属修订ID"),
        sa.Column("section_index", sa.Integer(), nullable=False, comment="段序号"),
        sa.Column("content_hash", sa.String(length=64), nullable=False, comment="段落哈希继承锚点"),
        sa.Column(
            "audience",
            sa.String(length=32),
            nullable=False,
            server_default="internal",
            comment="受众口径：internal/customer_request/redline",
        ),
        sa.Column("aliases", sa.JSON(), nullable=True, comment="检索与业务别名JSON数组"),
        sa.Column("en_text", LONG_BODY, nullable=True, comment="核准或待审标准英文文本"),
        sa.Column(
            "is_en_verified",
            BOOL_FLAG,
            nullable=False,
            server_default=sa.text("0"),
            comment="英文口径是否已确认；原文变更置false",
        ),
        sa.Column("valid_from", sa.Date(), nullable=True, comment="段级生效日期（北京时间）"),
        sa.Column("valid_until", sa.Date(), nullable=True, comment="段级失效日期（北京时间）"),
        sa.Column("applicability", sa.JSON(), nullable=True, comment="段级适用范围JSON，为空时继承修订级"),
        sa.Column("created_at", sa.DateTime(), nullable=False, comment="创建北京时间"),
        sa.Column("updated_at", sa.DateTime(), nullable=False, comment="更新北京时间"),
        sa.ForeignKeyConstraint(["revision_id"], ["ark_knowledge_revisions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("revision_id", "section_index", name="uq_kn_sec_metas_rev_idx"),
        comment="知识段落级元数据与受众标签表",
    )
    op.create_index("ix_kn_sec_metas_hash", "ark_knowledge_section_metas", ["revision_id", "content_hash"])

    op.create_table(
        "ark_knowledge_disclosures",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False, comment="主键"),
        sa.Column("document_id", sa.BigInteger(), nullable=False, comment="所属文档ID"),
        sa.Column("revision_id", sa.BigInteger(), nullable=False, comment="所属修订ID"),
        sa.Column("section_index", sa.Integer(), nullable=False, comment="段序号"),
        sa.Column("content_hash", sa.String(length=64), nullable=False, comment="授权绑定段落SHA-256哈希"),
        sa.Column(
            "purpose",
            sa.String(length=32),
            nullable=False,
            server_default="public_fact",
            comment="用途：public_fact/constraint/method/blocked",
        ),
        sa.Column(
            "is_mandatory",
            BOOL_FLAG,
            nullable=False,
            server_default=sa.text("0"),
            comment="是否必带合规约束",
        ),
        sa.Column(
            "is_shareable",
            BOOL_FLAG,
            nullable=False,
            server_default=sa.text("0"),
            comment="是否允许一键对客复制原话",
        ),
        sa.Column(
            "has_price_authority",
            BOOL_FLAG,
            nullable=False,
            server_default=sa.text("0"),
            comment="是否具备价格报价授权",
        ),
        sa.Column("aliases", sa.JSON(), nullable=True, comment="对外命中别名JSON数组"),
        sa.Column("applicability", sa.String(length=240), nullable=True, comment="对客适用场景说明"),
        sa.Column("valid_until", sa.Date(), nullable=True, comment="对客授权有效期（北京时间）"),
        sa.Column("policy_version", sa.String(length=64), nullable=True, comment="授权策略版本号"),
        sa.Column(
            "status",
            sa.String(length=16),
            nullable=False,
            server_default="needs_review",
            comment="授权状态：active/needs_review/retired/returned/blocked",
        ),
        sa.Column("approved_by", USER_ID, nullable=True, comment="对客口径审批人用户ID"),
        sa.Column("approved_at", sa.DateTime(), nullable=True, comment="审批通过北京时间"),
        sa.Column("return_note", sa.String(length=512), nullable=True, comment="退回修改原因或熔断备注"),
        sa.Column("inherited_from_id", sa.BigInteger(), nullable=True, comment="哈希继承来源授权ID"),
        sa.Column("created_by", USER_ID, nullable=True, comment="创建人用户ID"),
        sa.Column("created_at", sa.DateTime(), nullable=False, comment="创建北京时间"),
        sa.Column("updated_at", sa.DateTime(), nullable=False, comment="更新北京时间"),
        sa.ForeignKeyConstraint(["document_id"], ["ark_knowledge_documents.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["revision_id"], ["ark_knowledge_revisions.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["inherited_from_id"], ["ark_knowledge_disclosures.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        comment="对客知识口径授权单一真相源表",
    )
    op.create_index("ix_kn_disc_doc_status", "ark_knowledge_disclosures", ["document_id", "status"])
    op.create_index("ix_kn_disc_rev_sec", "ark_knowledge_disclosures", ["revision_id", "section_index"])
    op.create_index("ix_kn_disc_hash_status", "ark_knowledge_disclosures", ["content_hash", "status"])

    op.create_table(
        "ark_knowledge_revision_flags",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False, comment="主键"),
        sa.Column("revision_id", sa.BigInteger(), nullable=False, comment="被标记修订ID"),
        sa.Column("flag", sa.String(length=16), nullable=False, comment="标记类型：withdrawn/tainted"),
        sa.Column("reason", sa.String(length=512), nullable=True, comment="下架或污染原因"),
        sa.Column("created_by", USER_ID, nullable=False, comment="操作人用户ID"),
        sa.Column("created_at", sa.DateTime(), nullable=False, comment="标记北京时间"),
        sa.ForeignKeyConstraint(["revision_id"], ["ark_knowledge_revisions.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("revision_id", "flag", name="uq_kn_rev_flag"),
        comment="知识修订下架与污染标记表",
    )


def downgrade():
    op.drop_table("ark_knowledge_revision_flags")
    op.drop_index("ix_kn_disc_hash_status", table_name="ark_knowledge_disclosures")
    op.drop_index("ix_kn_disc_rev_sec", table_name="ark_knowledge_disclosures")
    op.drop_index("ix_kn_disc_doc_status", table_name="ark_knowledge_disclosures")
    op.drop_table("ark_knowledge_disclosures")
    op.drop_index("ix_kn_sec_metas_hash", table_name="ark_knowledge_section_metas")
    op.drop_table("ark_knowledge_section_metas")
    op.drop_index("ix_kn_rev_metas_type_active", table_name="ark_knowledge_revision_metas")
    op.drop_table("ark_knowledge_revision_metas")
    op.drop_table("ark_knowledge_index_states")
    op.drop_index("ix_kn_sec_hash", table_name="ark_knowledge_sections")
    op.drop_index("ix_kn_sec_lib", table_name="ark_knowledge_sections")
    op.drop_index("ix_kn_sec_doc_rev", table_name="ark_knowledge_sections")
    op.drop_table("ark_knowledge_sections")
    with op.batch_alter_table("ark_knowledge_libraries") as batch:
        batch.drop_column("visibility")
