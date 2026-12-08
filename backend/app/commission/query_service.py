"""Commission detail and batch read models."""
from collections import defaultdict

from sqlalchemy import LargeBinary, cast, func, or_, select
from sqlalchemy.orm import Session
from app.commission.models import CommissionBasis, CommissionEventProjection
from app.customer.models import CustomerAccount
from app.finance.models import FinanceEvent
from app.invoice.models import Invoice
from app.models.commission import CommissionBatchConfirmation, CommissionBatchFeedback, CommissionDetail, SyncedPayment
from app.receipt.models import Receipt
from app.schemas.commission import CommissionConfirmationProgress


_BATCH_PROGRESS_CHUNK_SIZE = 500


def parse_business_user_ids(value: str | None) -> set[str]:
    return {item.strip() for item in (value or "").split(",") if item.strip()}


def batch_progress_by_id(db: Session, batch_ids: list[int]) -> dict[int, CommissionConfirmationProgress]:
    """Bound the IN lists even when sorting across every historical batch."""
    unique_ids = list(dict.fromkeys(batch_ids))
    result = {}
    for start in range(0, len(unique_ids), _BATCH_PROGRESS_CHUNK_SIZE):
        chunk = unique_ids[start:start + _BATCH_PROGRESS_CHUNK_SIZE]
        result.update(_batch_progress_chunk(db, chunk))
    return result


def _batch_progress_chunk(db: Session, batch_ids: list[int]) -> dict[int, CommissionConfirmationProgress]:
    expected_ids: dict[int, set[str]] = defaultdict(set)
    role_columns = (CommissionDetail.salesperson_id, CommissionDetail.supervisor_id,
                    CommissionDetail.second_supervisor_id)
    # Keep byte-distinct IDs separate under MySQL's case-insensitive text collation.
    detail_roles = db.query(CommissionDetail.batch_id, *role_columns).filter(
        CommissionDetail.batch_id.in_(batch_ids), CommissionDetail.status != "voided",
    ).group_by(CommissionDetail.batch_id, *role_columns, *(cast(column, LargeBinary) for column in role_columns))
    for batch_id, salesperson, supervisor, second_supervisor in detail_roles:
        expected_ids[batch_id].update(user_id for user_id in (salesperson, supervisor, second_supervisor) if user_id)

    confirmed_ids: dict[int, set[str]] = defaultdict(set)
    for batch_id, business_user_ids in db.query(
        CommissionBatchConfirmation.batch_id, CommissionBatchConfirmation.business_user_ids,
    ).filter(CommissionBatchConfirmation.batch_id.in_(batch_ids), CommissionBatchConfirmation.status == "confirmed"):
        confirmed_ids[batch_id].update(parse_business_user_ids(business_user_ids))

    feedback_counts = dict(db.query(
        CommissionBatchFeedback.batch_id, func.count(CommissionBatchFeedback.id),
    ).filter(CommissionBatchFeedback.batch_id.in_(batch_ids)).group_by(CommissionBatchFeedback.batch_id).all())

    result = {}
    for batch_id in batch_ids:
        expected = expected_ids[batch_id]
        expected_count = len(expected)
        confirmed_count = len(confirmed_ids[batch_id] & expected)
        pending_count = expected_count - confirmed_count
        if expected_count == 0:
            status = "not_required"
        elif confirmed_count == 0:
            status = "not_started"
        elif pending_count == 0:
            status = "all_confirmed"
        else:
            status = "partial_confirmed"
        result[batch_id] = CommissionConfirmationProgress(
            expected_confirm_count=expected_count, confirmed_count=confirmed_count,
            pending_confirm_count=pending_count, feedback_count=feedback_counts.get(batch_id, 0),
            confirmation_status=status,
        )
    return result


def detail_rows(db, batch_id, user_ids=None, role="", *, include_voided=False):
    query = select(CommissionDetail, SyncedPayment, CommissionBasis, Invoice, Receipt, CustomerAccount.primary_country_code, CommissionEventProjection).join(
        CommissionEventProjection, CommissionEventProjection.payment_id == CommissionDetail.payment_id).join(
        CommissionBasis, CommissionBasis.id == CommissionEventProjection.basis_id).join(
        FinanceEvent, FinanceEvent.id == CommissionEventProjection.event_id).join(
        Receipt, Receipt.id == FinanceEvent.receipt_id).join(
        Invoice, Invoice.id == Receipt.invoice_id).join(
        SyncedPayment, SyncedPayment.payment_id == CommissionDetail.payment_id).outerjoin(
        CustomerAccount, CustomerAccount.id == Invoice.local_customer_id).where(CommissionDetail.batch_id == batch_id)
    if not include_voided:
        query = query.where(CommissionDetail.status != "voided")
    if user_ids is not None:
        columns = [getattr(CommissionDetail, f"{name}_id") for name in ((role,) if role else ("salesperson", "supervisor", "second_supervisor"))]
        query = query.where(or_(*(column.in_(user_ids) for column in columns)))
    result = []
    for detail, payment, basis, invoice, receipt, country, projection in db.execute(query):
        frozen = basis.snapshot
        result.append((detail, invoice.customer_name, country,
            frozen.get("salesperson_name"), frozen.get("supervisor_name"), frozen.get("second_supervisor_name"),
            payment.payment_date, payment.exchange_rate, payment.payment_date, receipt.payment_type, None,
            invoice.invoice_no, invoice.invoice_no, payment.service_fee, None, None,
            {role: getattr(projection, f'{role}_commission_rmb') for role in ('salesperson', 'supervisor', 'second_supervisor')}))
    return result
