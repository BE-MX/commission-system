"""Execute the additive customer notes and price migrations on owned MySQL."""
from decimal import Decimal
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError


def migrate(connection, revision):
    path = Path(__file__).resolve().parents[2] / "alembic/versions" / f"{revision}.py"
    spec = spec_from_file_location(revision, path)
    migration = module_from_spec(spec)
    spec.loader.exec_module(migration)
    with Operations.context(MigrationContext.configure(connection)):
        migration.upgrade()


def test_notes_and_price_upgrade_preserve_existing_grants_and_enforce_foreign_keys(mysql_engine):
    with mysql_engine.begin() as connection:
        connection.execute(text("CREATE TABLE ark_users (id INT UNSIGNED PRIMARY KEY) ENGINE=InnoDB"))
        connection.execute(text("CREATE TABLE ark_order_portal_customer_access (id BIGINT PRIMARY KEY) ENGINE=InnoDB"))
        connection.execute(text("CREATE TABLE ark_order_portal_catalog_grants "
                                "(id BIGINT PRIMARY KEY, unit_price NUMERIC(12,4)) ENGINE=InnoDB"))
        connection.execute(text("INSERT INTO ark_order_portal_catalog_grants VALUES (1, 112.2567)"))
        migrate(connection, "291_portal_customer_notes")
        schema = inspect(connection)
        assert connection.execute(text("SELECT unit_price, unit_price_set_at FROM ark_order_portal_catalog_grants")).one() == (
            Decimal("112.2567"), None)
        flags = {row["referred_table"] for row in schema.get_foreign_keys("ark_order_portal_customer_notes")}
        assert flags == {"ark_users", "ark_order_portal_customer_access"}
        assert schema.get_unique_constraints("ark_order_portal_customer_note_revisions")[0]["column_names"] == [
            "note_id", "note_version"]
        connection.execute(text("INSERT INTO ark_order_portal_customer_access VALUES (1)"))
        insert_note = text("INSERT INTO ark_order_portal_customer_notes "
            "(public_id, access_id, row_version, content, created_by, created_at, status) "
            "VALUES ('migration-probe', 1, 1, 'probe', 1, '2026-12-04 09:00:00', 'active')")
        with pytest.raises(IntegrityError):
            connection.execute(insert_note)
        connection.execute(text("INSERT INTO ark_users VALUES (1)"))
        connection.execute(insert_note)

        connection.execute(text("CREATE TABLE ark_order_portal_catalog_items (id BIGINT PRIMARY KEY) ENGINE=InnoDB"))
        connection.execute(text("INSERT INTO ark_order_portal_catalog_grants VALUES (2, 1.2670, '2026-12-04 09:00:00')"))
        migrate(connection, "292_portal_price_workbench")
        assert connection.execute(text("SELECT unit_price, unit_price_set_at, price_percentage_json "
            "FROM ark_order_portal_catalog_grants WHERE id=1")).one() == (Decimal("112.2567"), None, None)
        assert connection.execute(text("SELECT unit_price, CAST(unit_price_set_at AS CHAR), price_percentage_json "
            "FROM ark_order_portal_catalog_grants WHERE id=2")).one() == (Decimal("1.2670"), "2026-12-04 09:00:00", None)
        table = "ark_order_portal_catalog_price_changes"
        assert connection.execute(text(f"SELECT count(*) FROM {table}")).scalar_one() == 0
        insert_change = text(f"INSERT INTO {table} "
            "(access_id, catalog_item_id, actor_id, created_at, reason, old_price, new_price, new_markup_percent) "
            "VALUES (1, 1, 1, '2026-12-05 00:00:00', '', 1.2670, 1.2730, 10.250001)")
        with pytest.raises(IntegrityError):
            connection.execute(insert_change)
        connection.execute(text("INSERT INTO ark_order_portal_catalog_items VALUES (1)"))
        connection.execute(insert_change)
        assert connection.execute(text(f"SELECT new_markup_percent FROM {table}")).scalar_one() == Decimal("10.250001")
