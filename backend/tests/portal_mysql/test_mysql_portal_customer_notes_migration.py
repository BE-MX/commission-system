"""Execute revision 291 against an owned MySQL process with existing grants."""
from decimal import Decimal
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
import pytest
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError


def test_customer_notes_upgrade_preserves_existing_grants_and_enforces_foreign_keys(mysql_engine):
    path = Path(__file__).resolve().parents[2] / "alembic/versions/291_portal_customer_notes.py"
    spec = spec_from_file_location("portal_notes_migration", path)
    migration = module_from_spec(spec)
    spec.loader.exec_module(migration)
    with mysql_engine.begin() as connection:
        connection.execute(text("CREATE TABLE ark_users (id INT UNSIGNED PRIMARY KEY) ENGINE=InnoDB"))
        connection.execute(text("CREATE TABLE ark_order_portal_customer_access (id BIGINT PRIMARY KEY) ENGINE=InnoDB"))
        connection.execute(text("CREATE TABLE ark_order_portal_catalog_grants "
                                "(id BIGINT PRIMARY KEY, unit_price NUMERIC(12,4)) ENGINE=InnoDB"))
        connection.execute(text("INSERT INTO ark_order_portal_catalog_grants VALUES (1, 112.2567)"))
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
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
