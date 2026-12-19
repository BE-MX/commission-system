"""Add the Knowledge Hub update-item queue (KH-10)."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql


revision = "312_knowledge_update_items"
down_revision = "311_knowledge_hub_batch1"
branch_labels = None
depends_on = None

USER_ID = sa.Integer().with_variant(mysql.INTEGER(unsigned=True), "mysql")
LONG_BODY = sa.Text().with_variant(mysql.MEDIUMTEXT(), "mysql")


def upgrade():
    op.create_table(
        "ark_knowledge_update_items",
        sa.Column("id", sa.BigInteger(), autoincrement=True, nullable=False, comment="主键"),
        sa.Column("source_type", sa.String(length=16), nullable=False, comment="来源类型：announcement/minutes/staff"),
        sa.Column("source_id", sa.BigInteger(), nullable=True, comment="公告发布修订ID或纪要ID；业务员提交为空"),
        sa.Column("document_id", sa.BigInteger(), nullable=True, comment="业务员提交时可选关联的知识文档ID"),
        sa.Column("title", sa.String(length=256), nullable=False, comment="一句话标题或决策要点"),
        sa.Column("content", LONG_BODY, nullable=False, comment="待更新内容或业务员提交原文"),
        sa.Column("suggested_refs", sa.JSON(), nullable=True, comment="可能受影响的知识段落引用JSON数组"),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="open", comment="处理状态：open/done/ignored"),
        sa.Column("handle_note", sa.String(length=512), nullable=True, comment="处理说明；忽略时必填"),
        sa.Column("created_by", USER_ID, nullable=False, comment="提交人或触发人用户ID"),
        sa.Column("created_at", sa.DateTime(), nullable=False, comment="创建北京时间"),
        sa.Column("handled_by", USER_ID, nullable=True, comment="处理人用户ID"),
        sa.Column("handled_at", sa.DateTime(), nullable=True, comment="处理北京时间"),
        sa.ForeignKeyConstraint(["document_id"], ["ark_knowledge_documents.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["created_by"], ["ark_users.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["handled_by"], ["ark_users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        comment="企业知识中枢待更新列表",
    )
    op.create_index("ix_kn_update_source", "ark_knowledge_update_items", ["source_type", "source_id"])
    op.create_index("ix_kn_update_status_created", "ark_knowledge_update_items", ["status", "created_at"])
    op.create_index("ix_kn_update_document", "ark_knowledge_update_items", ["document_id"])


def downgrade():
    op.drop_index("ix_kn_update_document", table_name="ark_knowledge_update_items")
    op.drop_index("ix_kn_update_status_created", table_name="ark_knowledge_update_items")
    op.drop_index("ix_kn_update_source", table_name="ark_knowledge_update_items")
    op.drop_table("ark_knowledge_update_items")
