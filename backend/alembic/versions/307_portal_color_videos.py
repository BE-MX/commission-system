"""Bind approved video and cover versions to portal hair colors."""
from alembic import op
import sqlalchemy as sa

revision = "307_portal_color_videos"
down_revision = "306_portal_accessory_families"
branch_labels = None
depends_on = None

TABLE = "ark_order_portal_color_videos"
ID = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def upgrade():
    op.create_table(
        TABLE,
        sa.Column("id", ID, primary_key=True, autoincrement=True, comment="数据库主键"),
        sa.Column("public_id", sa.String(36), nullable=False, comment="对外稳定UUID，不承载授权"),
        sa.Column("created_at", sa.DateTime(), nullable=False, comment="创建时间，北京时间"),
        sa.Column("updated_at", sa.DateTime(), nullable=False, comment="最后修改时间，北京时间"),
        sa.Column("row_version", sa.BigInteger(), nullable=False, comment="并发更新版本"),
        sa.Column("site_id", ID, nullable=False, comment="门户站点编号"),
        sa.Column("family_id", ID, nullable=False, comment="门户产品族编号"),
        sa.Column("grade", sa.String(16), nullable=False, comment="展示档次 standard/super/ultra"),
        sa.Column("color_code", sa.String(64), nullable=False, comment="商品展示色号"),
        sa.Column("color_key", sa.String(64), nullable=False, comment="规范化匹配色号"),
        sa.Column("video_asset_id", sa.String(64), nullable=False, comment="已批准的视频素材编号和版本指纹"),
        sa.Column("cover_asset_id", sa.String(64), nullable=False, comment="已批准的封面素材编号和版本指纹"),
        sa.Column("shot_grade", sa.String(16), nullable=False, comment="拍摄档次 standard/super/ultra"),
        sa.Column("status", sa.String(16), nullable=False, comment="绑定状态 enabled/disabled"),
        sa.ForeignKeyConstraint(["site_id"], ["ark_order_portal_sites.id"],
                                name="fk_op_color_video_site", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["family_id"], ["ark_order_portal_product_families.id"],
                                name="fk_op_color_video_family", ondelete="RESTRICT"),
        sa.UniqueConstraint("public_id", name="uq_op_color_video_public_id"),
        sa.UniqueConstraint("site_id", "family_id", "grade", "color_key", name="uq_op_color_video_key"),
        sa.CheckConstraint("grade IN ('standard','super','ultra')", name="ck_op_color_video_grade"),
        sa.CheckConstraint("shot_grade IN ('standard','super','ultra')", name="ck_op_color_video_shot_grade"),
        sa.CheckConstraint("status IN ('enabled','disabled')", name="ck_op_color_video_status"),
        comment="客户下单门户头发商品色号演示视频",
    )
    op.create_index("ix_op_color_video_family_grade", TABLE, ["site_id", "family_id", "grade"])


def downgrade():
    if op.get_bind().execute(sa.text(f"SELECT 1 FROM {TABLE} LIMIT 1")).first():
        raise RuntimeError("Color video bindings exist. Unbind them before downgrade.")
    op.drop_table(TABLE)
