"""Add customer shipment policies and backfill frozen settlement terms."""

from alembic import op
import sqlalchemy as sa


revision = "295_ship_policy_payment_term"
down_revision = "294_qr_label_allocations_issues"
branch_labels = None
depends_on = None

ACCOUNTS = "ark_customer_accounts"
SETTLEMENTS = "ark_shipment_settlements"


def _backfill_settlements():
    settlements = sa.table(
        SETTLEMENTS,
        sa.column("id", sa.BigInteger()),
        sa.column("invoice_id", sa.BigInteger()),
        sa.column("state", sa.String()),
        sa.column("quote", sa.JSON()),
        sa.column("payment_term", sa.String()),
        sa.column("shipped_date", sa.Date()),
    )
    settlement_events = sa.table(
        "ark_settlement_events",
        sa.column("settlement_id", sa.BigInteger()),
        sa.column("action", sa.String()),
    )
    commerce_events = sa.table(
        "ark_invoice_commerce_events",
        sa.column("invoice_id", sa.BigInteger()),
        sa.column("action", sa.String()),
        sa.column("payload", sa.JSON()),
    )

    # Adding the non-null column supplies pay_first to existing rows by default.
    op.execute(settlements.update().where(
        settlements.c.quote["payment_term"].as_string() == "ship_first"
    ).values(payment_term="ship_first"))

    ship_event = sa.select(1).where(
        settlement_events.c.settlement_id == settlements.c.id,
        settlement_events.c.action == "ship",
    ).correlate(settlements).exists()
    # The command stores the Beijing business date explicitly. Conflicting evidence leaves it unset.
    business_date = sa.func.date(commerce_events.c.payload[("body", "business_date")].as_string())
    shipped_date = (
        sa.select(sa.func.min(business_date))
        .where(
            commerce_events.c.action == "shipment_ship",
            commerce_events.c.invoice_id == settlements.c.invoice_id,
            commerce_events.c.payload["settlement_id"].as_integer() == settlements.c.id,
        )
        .having(sa.func.min(business_date) == sa.func.max(business_date))
        .correlate(settlements)
        .scalar_subquery()
    )
    op.execute(settlements.update().where(
        settlements.c.state == "shipped", ship_event,
    ).values(shipped_date=shipped_date))


def upgrade():
    op.add_column(ACCOUNTS, sa.Column("ship_policy", sa.String(16), nullable=False, server_default="pay_first",
                                     comment="发货策略：pay_first 先款后货，ship_first 先货后款"))
    op.add_column(ACCOUNTS, sa.Column("credit_days", sa.Integer(), nullable=False, server_default="30",
                                     comment="先货后款账期天数"))
    op.add_column(ACCOUNTS, sa.Column("version", sa.Integer(), nullable=False, server_default="1",
                                     comment="发货策略的修改版本"))
    op.add_column(SETTLEMENTS, sa.Column("payment_term", sa.String(16), nullable=False, server_default="pay_first",
                                        comment="结算付款条件：pay_first 先款后货，ship_first 先货后款"))
    op.add_column(SETTLEMENTS, sa.Column("shipped_date", sa.Date(), nullable=True, comment="发货业务日期（北京时间）"))
    op.add_column(SETTLEMENTS, sa.Column("due_date", sa.Date(), nullable=True,
                                        comment="先货后款发货后的到期业务日期（北京时间）"))
    op.add_column(SETTLEMENTS, sa.Column("aftersales_reduction", sa.Numeric(14, 2), nullable=False, server_default="0",
                                        comment="本批售后冲减未收款的累计金额，按结算币种"))
    _backfill_settlements()


def downgrade():
    accounts = sa.table(ACCOUNTS, sa.column("ship_policy"), sa.column("credit_days"))
    settlements = sa.table(SETTLEMENTS, sa.column("aftersales_reduction"), sa.column("due_date"))
    custom_policy = sa.select(1).where(sa.or_(
        accounts.c.ship_policy != "pay_first",
        accounts.c.credit_days != 30,
    )).exists()
    credit_settlement = sa.select(1).where(sa.or_(
        settlements.c.aftersales_reduction != 0,
        settlements.c.due_date.is_not(None),
    )).exists()
    if op.get_bind().scalar(sa.select(sa.or_(custom_policy, credit_settlement))):
        raise RuntimeError("无法降级 295：删除字段会丢失非默认的发货策略、账期、售后冲减或到期日数据")

    for column in ("aftersales_reduction", "due_date", "shipped_date", "payment_term"):
        op.drop_column(SETTLEMENTS, column)
    for column in ("version", "credit_days", "ship_policy"):
        op.drop_column(ACCOUNTS, column)
