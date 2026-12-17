"""Check SQL NULL storage and ordered JSON round trips through the portal models."""
from sqlalchemy import select

from app.portal.models import CatalogItem, ProductFamily, Site


def test_family_and_item_options_round_trip(portal_db):
    site = Site(code="test", name="Test", allowed_origin="https://shop.example")
    portal_db.add(site)
    portal_db.flush()
    axes = [{"label": "Packaging", "values": ["Bottle", "Roll"]},
            {"label": "Size", "values": ["4 mm", "5 mm"]}]
    family = ProductFamily(site_id=site.id, code="micro_beads", display_name="Micro beads",
                           sale_unit=None, unit_weight_grams=None, allowed_grades=[],
                           min_qty=1, step_qty=1, out_of_stock_below=0, option_axes_json=axes)
    hair = ProductFamily(site_id=site.id, code="hair", display_name="Hair",
                         sale_unit="piece", unit_weight_grams=20, allowed_grades=["super"],
                         min_qty=1, step_qty=1, out_of_stock_below=0, option_axes_json=None)
    portal_db.add_all([family, hair])
    portal_db.flush()
    item = CatalogItem(site_id=site.id, family_id=family.id, grade=None, option_values_json=None,
                       product_kind="accessory", source_namespace="test", product_id="1", sku_id="2",
                       standard_fingerprint="a" * 64, standard_json={}, display_name="Beads",
                       color_name="Black", inventory_unit="roll", sale_unit="roll", conversion_factor=1)
    portal_db.add(item)
    portal_db.flush()
    assert portal_db.scalars(select(ProductFamily.code).where(ProductFamily.option_axes_json.is_(None))).all() == ["hair"]
    assert portal_db.scalars(select(CatalogItem.id).where(CatalogItem.option_values_json.is_(None))).one() == item.id

    item.option_values_json = ["Roll", "5 mm"]
    portal_db.flush()
    portal_db.expire_all()
    assert family.option_axes_json == axes
    assert item.option_values_json == ["Roll", "5 mm"]
