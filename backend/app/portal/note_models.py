"""Shared employee handover notes attached to portal access."""
from sqlalchemy import CheckConstraint, Column, DateTime, Index, String, UniqueConstraint

from app.core.database import Base
from app.portal.model_base import ID, PREFIX, Record, Versioned, employee, reference


class CustomerNote(Record, Versioned, Base):
    __tablename__ = PREFIX + "customer_notes"
    access_id = reference("customer_access")
    content = Column(String(2000), nullable=False, comment="门户客户交接注意事项")
    created_by = employee()
    updated_by = employee(nullable=True)
    updated_at = Column(DateTime, comment="最后编辑正文时间，北京时间")
    revoked_by = employee(nullable=True)
    revoked_at = Column(DateTime, comment="撤销时间，北京时间")
    status = Column(String(16), nullable=False, default="active", comment="有效或已撤销")
    __table_args__ = (
        CheckConstraint("status IN ('active', 'revoked')", name="ck_op_customer_note_status"),
        Index("ix_op_customer_note_access", "access_id", "status", "id"),
        {"comment": "门户客户共享注意事项"},
    )


class CustomerNoteRevision(Base):
    __tablename__ = PREFIX + "customer_note_revisions"
    id = Column(ID, primary_key=True, autoincrement=True, comment="数据库主键")
    note_id = reference("customer_notes")
    note_version = Column(ID, nullable=False, comment="修改前的注意事项版本")
    content = Column(String(2000), nullable=False, comment="修改前的注意事项内容")
    changed_by = employee()
    changed_at = Column(DateTime, nullable=False, comment="修改时间，北京时间")
    __table_args__ = (
        UniqueConstraint("note_id", "note_version", name="uq_op_customer_note_revision"),
        {"comment": "门户客户注意事项修改历史"},
    )
