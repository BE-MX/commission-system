"""Approved color demonstrations for a single weight and display grade."""
from sqlalchemy import CheckConstraint, Column, Index, String, UniqueConstraint

from app.core.database import Base
from app.portal.model_base import PREFIX, Record, Versioned, reference


class OrderPortalColorVideo(Record, Versioned, Base):
    __tablename__ = PREFIX + "color_videos"
    site_id = reference("sites")
    family_id = reference("product_families")
    grade = Column(String(16), nullable=False, comment="展示档次 standard/super/ultra")
    color_code = Column(String(64), nullable=False, comment="商品展示色号")
    color_key = Column(String(64), nullable=False, comment="规范化匹配色号")
    video_asset_id = Column(String(64), nullable=False, comment="已批准的视频素材编号和版本指纹")
    cover_asset_id = Column(String(64), nullable=False, comment="已批准的封面素材编号和版本指纹")
    shot_grade = Column(String(16), nullable=False, comment="拍摄档次 standard/super/ultra")
    status = Column(String(16), nullable=False, default="enabled", comment="绑定状态 enabled/disabled")
    __table_args__ = (
        UniqueConstraint("site_id", "family_id", "grade", "color_key", name="uq_op_color_video_key"),
        CheckConstraint("grade IN ('standard','super','ultra')", name="ck_op_color_video_grade"),
        CheckConstraint("shot_grade IN ('standard','super','ultra')", name="ck_op_color_video_shot_grade"),
        CheckConstraint("status IN ('enabled','disabled')", name="ck_op_color_video_status"),
        Index("ix_op_color_video_family_grade", "site_id", "family_id", "grade"),
        {"comment": "客户下单门户头发商品色号演示视频"},
    )
