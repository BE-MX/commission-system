"""The customer may compare approved videos without seeing asset references."""
import hashlib

from sqlalchemy import select

from test_color_video_delivery import (DETAIL, assert_private, auth_context, bind, case, catalog,
                                       customer, images, managed, portal_metadata, preview, product)
from test_color_videos import pair
from app.portal.models import CatalogGrant, OrderPortalColorVideo


def test_borrowed_key_and_separate_recordings(customer, case):
    for grade, length in (("super", "24"), ("ultra", "26")):
        item = product(case.ctx, case.small, grade)
        item.standard_json = {**case.item.standard_json, "length": length}
        case.db.add(CatalogGrant(access_id=case.ctx.access.id, catalog_item_id=item.id))
    case.db.commit()
    bind(case, preview(case)["items"])
    response = customer.get(DETAIL)
    assert response.status_code == 200
    assert_private(response, case)
    standard, borrowed, missing = response.json()["data"]["variants"]
    row = case.db.scalar(select(OrderPortalColorVideo).where(OrderPortalColorVideo.grade == "standard"))
    identity = f"portal-color-video:{row.site_id}:{row.video_asset_id}"
    expected = hashlib.sha256(identity.encode()).hexdigest()[:24]
    assert standard["video_key"] == borrowed["video_key"] == expected
    assert standard["video_url"] == case.url != borrowed["video_url"]
    assert borrowed["video_url"] and borrowed["video_poster_url"]
    assert borrowed["video_poster_url"] != standard["video_poster_url"]
    assert missing["video_key"] is None
    assert not any(value in response.text for value in (
        "asset_id", "reference", row.video_asset_id, row.cover_asset_id, "shot_grade"))

    pair(case.db, grade="super")
    case.db.commit()
    bind(case, preview(case)["items"])
    original, separate, _ = customer.get(DETAIL).json()["data"]["variants"]
    assert original["video_key"] == expected
    assert separate["video_key"] and separate["video_key"] != expected


def test_unapproved_poster_hides_the_key_too(customer, case):
    case.cover.current_version_id = 123
    case.db.commit()
    variant, = customer.get(DETAIL).json()["data"]["variants"]
    assert variant["video_key"] is variant["video_url"] is variant["video_poster_url"] is None


def test_accessory_has_no_video_key(customer, case):
    case.small.option_axes_json = [{"label": "Material", "values": ["Nylon"]}]
    case.small.allowed_grades = []
    case.item.grade, case.item.product_kind, case.item.option_values_json = None, "accessory", ["Nylon"]
    case.db.commit()
    variant, = customer.get(DETAIL).json()["data"]["variants"]
    assert "video_key" not in variant
