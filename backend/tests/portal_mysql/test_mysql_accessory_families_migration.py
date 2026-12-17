"""Exercise accessory DDL and MySQL CHECK semantics on a fresh owned server."""
from pathlib import Path

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
from sqlalchemy import inspect
from sqlalchemy.exc import DBAPIError


FAMILIES = "ark_order_portal_product_families"
ITEMS = "ark_order_portal_catalog_items"


def _schema(connection):
    return {table: connection.exec_driver_sql(f"SHOW CREATE TABLE {table}").one()[1]
            for table in (FAMILIES, ITEMS)}


def _rows(connection, table):
    return [dict(row) for row in connection.exec_driver_sql(f"SELECT * FROM {table} ORDER BY id").mappings()]


def _assert_units(connection, nullable):
    columns = {column["name"]: column for column in inspect(connection).get_columns(FAMILIES)}
    for name, comment in (("sale_unit", "销售单位，须与成员商品一致"),
                          ("unit_weight_grams", "每销售单位克重，用于总重与运费")):
        assert columns[name]["nullable"] is nullable
        assert columns[name]["comment"] == comment


def test_accessory_upgrade_checks_and_guarded_downgrade(mysql_engine):
    scripts = ScriptDirectory(str(Path(__file__).resolve().parents[2] / "alembic"))
    migration = scripts.get_revision("306_portal_accessory_families").module
    with mysql_engine.begin() as connection, Operations.context(MigrationContext.configure(connection)):
        connection.exec_driver_sql("CREATE TABLE ark_order_portal_sites (id BIGINT PRIMARY KEY) ENGINE=InnoDB")
        connection.exec_driver_sql("INSERT INTO ark_order_portal_sites VALUES (1)")
        connection.exec_driver_sql(f"CREATE TABLE {ITEMS} (id BIGINT PRIMARY KEY, display_name VARCHAR(128)) ENGINE=InnoDB")
        scripts.get_revision("199_portal_catalog_families").module.upgrade()
        scripts.get_revision("298_portal_family_cover").module.upgrade()
        connection.exec_driver_sql(f"""
            INSERT INTO {FAMILIES} (id, public_id, site_id, code, display_name, sale_unit,
                unit_weight_grams, min_qty, step_qty, out_of_stock_below, allowed_grades,
                sort_order, status, created_at, updated_at, row_version, cover_image_asset_id)
            VALUES (1, 'hair-test', 1, 'hair', 'Hair sample', 'piece', 20.125, 2, 3, 4,
                JSON_ARRAY('super'), 5, 'enabled', '2026-12-01 10:00:00', '2026-12-02 11:00:00', 6, 'cover')
        """)
        connection.exec_driver_sql(f"INSERT INTO {ITEMS} (id, display_name, family_id, grade) "
                                   "VALUES (1, 'Hair sample', 1, 'super')")
        _assert_units(connection, nullable=False)
        with pytest.raises(DBAPIError) as error:
            connection.exec_driver_sql(f"UPDATE {FAMILIES} SET unit_weight_grams = NULL WHERE id = 1")
        assert error.value.orig.args[0] == 1048
        hair, = _rows(connection, FAMILIES)
        item, = _rows(connection, ITEMS)

        migration.upgrade()
        _assert_units(connection, nullable=True)
        assert _rows(connection, FAMILIES) == [{**hair, "option_axes_json": None}]
        assert _rows(connection, ITEMS) == [{**item, "option_values_json": None}]
        connection.exec_driver_sql(f"""
            INSERT INTO {FAMILIES} (id, public_id, site_id, code, display_name, sale_unit,
                unit_weight_grams, min_qty, step_qty, out_of_stock_below, allowed_grades,
                sort_order, status, created_at, updated_at, row_version, option_axes_json)
            VALUES (2, 'beads-test', 1, 'micro_beads', 'Beads sample', NULL, NULL, 1, 1, 0,
                JSON_ARRAY(), 1, 'enabled', '2026-12-01 10:00:00', '2026-12-01 10:00:00', 1,
                JSON_ARRAY(JSON_OBJECT('label', 'Size', 'values', JSON_ARRAY('5 mm'))))
        """)
        connection.exec_driver_sql(f"INSERT INTO {ITEMS} (id, display_name, family_id, grade, option_values_json) "
                                   "VALUES (2, 'Beads sample', 2, NULL, JSON_ARRAY('5 mm'))")
        assert connection.exec_driver_sql(
            f"SELECT sale_unit, unit_weight_grams, JSON_LENGTH(allowed_grades), "
            f"option_axes_json->>'$[0].label' FROM {FAMILIES} WHERE id = 2"
        ).one() == (None, None, 0, "Size")
        assert connection.exec_driver_sql(
            f"SELECT family_id, grade, option_values_json->>'$[0]' FROM {ITEMS} WHERE id = 2"
        ).one() == (2, None, "5 mm")
        for statement in (
            f"INSERT INTO {ITEMS} (id, family_id, grade) VALUES (3, NULL, 'super')",
            f"INSERT INTO {ITEMS} (id, family_id, grade) VALUES (3, 2, 'other')",
            f"UPDATE {FAMILIES} SET min_qty = 0 WHERE id = 2",
            f"UPDATE {FAMILIES} SET unit_weight_grams = 0 WHERE id = 2",
        ):
            with pytest.raises(DBAPIError) as error:
                connection.exec_driver_sql(statement)
            assert error.value.orig.args[0] == 3819, statement

        schema = _schema(connection)
        rows = {table: _rows(connection, table) for table in schema}
        with pytest.raises(RuntimeError, match="Accessory families exist"):
            migration.downgrade()
        assert _schema(connection) == schema
        assert {table: _rows(connection, table) for table in schema} == rows

        connection.exec_driver_sql(f"DELETE FROM {ITEMS} WHERE id = 2")
        connection.exec_driver_sql(f"DELETE FROM {FAMILIES} WHERE id = 2")
        migration.downgrade()
        _assert_units(connection, nullable=False)
        assert _rows(connection, FAMILIES) == [hair]
        assert _rows(connection, ITEMS) == [item]
        migration.upgrade()
        _assert_units(connection, nullable=True)
        assert _rows(connection, FAMILIES) == [{**hair, "option_axes_json": None}]
        assert _rows(connection, ITEMS) == [{**item, "option_values_json": None}]
