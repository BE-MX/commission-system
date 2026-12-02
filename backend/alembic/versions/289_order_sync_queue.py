"""Persist ordinary order synchronization requests."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import mysql
revision = '289_order_sync_queue'
down_revision = '288_invoice_paypal_bill_no'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table('ark_invoice_order_sync_tasks',
        sa.Column('id', sa.String(64), primary_key=True, comment='同步任务ID'),
        sa.Column('invoice_id', sa.BigInteger(), sa.ForeignKey('ark_invoices.id'), nullable=False, comment='订单ID'),
        sa.Column('active_invoice_id', sa.BigInteger(), nullable=True, unique=True, comment='活动任务订单ID；结束后清空'),
        sa.Column('version', sa.String(64), nullable=False, comment='受理订单业务版本'),
        sa.Column('created_by', sa.Integer(), nullable=False, comment='原申请人ID'),
        sa.Column('status', sa.String(24), nullable=False, comment='pending/running/done/failed/uncertain'),
        sa.Column('run_token', sa.String(64), nullable=True, comment='执行令牌'),
        sa.Column('lease_until', sa.DateTime(), nullable=True, comment='执行租约截止北京时间'),
        sa.Column('superseded', sa.Boolean(), nullable=False, server_default=sa.false(), comment='受理后订单已保存新修改'),
        sa.Column('outcome_binding', sa.String(64), nullable=True, comment='原明确结果事实同事务保存的办理资料摘要'),
        sa.Column('command_binding', sa.String(64), nullable=False, comment='订单及回款办理资料摘要'),
        sa.Column('attempt_key', sa.String(64), nullable=True, comment='同事务绑定的原发送尝试身份'),
        sa.Column('send_history', sa.JSON(), nullable=True, comment='执行开始前发送记录身份'),
        sa.Column('result', sa.JSON(), nullable=True, comment='同步结果与用户提示'),
        sa.Column('created_at', mysql.DATETIME(fsp=6), nullable=False, comment='受理时间北京时间'),
        sa.Column('updated_at', mysql.DATETIME(fsp=6), nullable=False, comment='更新时间北京时间'),
        comment='普通订单同步持久任务')
    op.create_index('ix_ark_invoice_order_sync_tasks_invoice_id', 'ark_invoice_order_sync_tasks', ['invoice_id'])
    op.create_index('ix_ark_invoice_order_sync_tasks_status', 'ark_invoice_order_sync_tasks', ['status'])


def downgrade():
    raise RuntimeError('Retain original synchronization request evidence')
