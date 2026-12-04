"""Immutable contact screenshots stored alongside the site policy."""
from uuid import uuid4

from sqlalchemy import CheckConstraint, Column, DateTime, Index, Integer, LargeBinary, String
from sqlalchemy.dialects.mysql import MEDIUMBLOB
from sqlalchemy.orm import deferred

from app.core.database import Base
from app.core.time import beijing_now
from app.portal.model_base import ID, PREFIX, employee, reference


class ContactImage(Base):
    __tablename__ = PREFIX + "contact_images"
    __table_args__ = (
        CheckConstraint("kind IN ('whatsapp', 'instagram')", name="ck_op_contact_image_kind"),
        Index("ix_op_contact_image_site", "site_id"),
        Index("ix_op_contact_image_uploader", "uploaded_by"),
        {"comment": "客户下单门户业务员名片二维码上传记录"},
    )

    id = Column(ID, primary_key=True, autoincrement=True, comment="数据库主键")
    public_id = Column(String(36), nullable=False, unique=True, default=lambda: str(uuid4()),
                       comment="对外稳定 UUID，不承载授权")
    site_id = reference("sites")
    kind = Column(String(16), nullable=False, comment="联系渠道，whatsapp 或 instagram")
    content = deferred(Column(LargeBinary().with_variant(MEDIUMBLOB(), "mysql"), nullable=False,
                              comment="重编码后的 PNG 字节"))
    sha256 = Column(String(64), nullable=False, comment="PNG 字节的 SHA-256")
    byte_size = Column(Integer, nullable=False, comment="PNG 字节数")
    width = Column(Integer, nullable=False, comment="宽度，像素")
    height = Column(Integer, nullable=False, comment="高度，像素")
    uploaded_by = employee()
    created_at = Column(DateTime, nullable=False, default=beijing_now, comment="上传时间，北京时间")
