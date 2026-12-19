"""Mark customer scopes granted automatically when adding a collaborator."""
from alembic import op
import sqlalchemy as sa


revision = "300_dom_fu_scope_source"
down_revision = "299_invoice_delegate_receipt"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("ark_dom_followup_scopes", sa.Column(
        "grant_source", sa.String(16), nullable=True,
        comment="授权来源：collaborator=添加协作人时自动补，移除协作人或释放时撤回；空=管理员配置或负责人接手"))


def downgrade():
    op.drop_column("ark_dom_followup_scopes", "grant_source")
