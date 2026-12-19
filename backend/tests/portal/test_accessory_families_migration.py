"""Replay the family schema changes against existing hair rows in SQLite."""
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text


FAMILIES = "ark_order_portal_product_families"
ITEMS = "ark_order_portal_catalog_items"
REVISION = "306_portal_accessory_families"


def test_accessory_migration_preserves_hair_and_can_be_reapplied():
    scripts = ScriptDirectory(str(Path(__file__).resolve().parents[2] / "alembic"))
    assert len(scripts.get_heads()) == 1
    assert REVISION in {script.revision for script in scripts.walk_revisions()}
    migration = scripts.get_revision(REVISION).module
    engine = create_engine("sqlite://")
    with engine.begin() as connection, Operations.context(MigrationContext.configure(connection)):
        connection.exec_driver_sql("CREATE TABLE ark_order_portal_sites (id INTEGER PRIMARY KEY)")
        connection.exec_driver_sql("INSERT INTO ark_order_portal_sites VALUES (1)")
        connection.exec_driver_sql(f"CREATE TABLE {ITEMS} (id INTEGER PRIMARY KEY, display_name TEXT)")
        scripts.get_revision("199_portal_catalog_families").module.upgrade()
        scripts.get_revision("298_portal_family_cover").module.upgrade()
        insert_family = text(f"""
            INSERT INTO {FAMILIES} (id, public_id, site_id, code, display_name, sale_unit,
                unit_weight_grams, min_qty, step_qty, out_of_stock_below, allowed_grades,
                sort_order, status, created_at, updated_at, row_version, cover_image_asset_id)
            VALUES (:id, :code, 1, :code, :code, :unit, :grams, 2, 3, 4, :grades,
                5, 'enabled', '2026-12-01 10:00:00', '2026-12-02 11:00:00', 6, 'test-cover')
        """)
        connection.execute(insert_family, dict(id=1, code="hair", unit="piece", grams=20, grades='["super"]'))
        connection.exec_driver_sql(f"INSERT INTO {ITEMS} (id, display_name, family_id, grade) "
                                   "VALUES (1, 'Hair sample', 1, 'super')")

        def hair_row(table):
            return dict(connection.exec_driver_sql(f"SELECT * FROM {table} WHERE id = 1").mappings().one())

        family, item = hair_row(FAMILIES), hair_row(ITEMS)
        migration.upgrade()
        assert hair_row(FAMILIES) == {**family, "option_axes_json": None}
        assert hair_row(ITEMS) == {**item, "option_values_json": None}
        connection.execute(insert_family, dict(id=2, code="micro_beads", unit=None, grams=None, grades="[]"))
        with pytest.raises(RuntimeError, match="Accessory families exist"):
            migration.downgrade()
        connection.exec_driver_sql(f"DELETE FROM {FAMILIES} WHERE id = 2")

        # Even an empty array is a stored option value and must not be dropped.
        for table, column in ((FAMILIES, "option_axes_json"), (ITEMS, "option_values_json")):
            connection.exec_driver_sql(f"UPDATE {table} SET {column} = '[]' WHERE id = 1")
            with pytest.raises(RuntimeError, match="Accessory families exist"):
                migration.downgrade()
            connection.exec_driver_sql(f"UPDATE {table} SET {column} = NULL WHERE id = 1")

        migration.downgrade()
        assert hair_row(FAMILIES) == family
        assert hair_row(ITEMS) == item
        columns = {column["name"]: column for column in inspect(connection).get_columns(FAMILIES)}
        assert not columns["sale_unit"]["nullable"] and not columns["unit_weight_grams"]["nullable"]
        migration.upgrade()
        assert hair_row(FAMILIES) == {**family, "option_axes_json": None}
        assert hair_row(ITEMS) == {**item, "option_values_json": None}
    engine.dispose()
