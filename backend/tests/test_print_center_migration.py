"""No configured engines or production URLs are used by these migration checks."""
from io import StringIO
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
import pytest
import sqlalchemy as sa


def versions():
    scripts = ScriptDirectory(str(Path(__file__).resolve().parents[1] / "alembic"))
    return [scripts.get_revision(name).module for name in (
        "302_invoice_shipping", "303_dynamic_print_channels", "304_print_center")]


def test_upgrade_preserves_shipment_history_and_guards_downgrade():
    first, channels, center = versions()
    assert center.down_revision == channels.revision
    with sa.create_engine("sqlite://").begin() as db, Operations.context(MigrationContext.configure(db)):
        db.exec_driver_sql("CREATE TABLE ark_invoices (id BIGINT PRIMARY KEY)")
        first.upgrade()
        channels.upgrade()
        db.exec_driver_sql("INSERT INTO ark_invoice_shipment_print_jobs "
                           "(id,shipment_id,status,source_version,created_by,created_at,updated_at) "
                           "VALUES (17,1,'pending','abc',4,'2026-12-16','2026-12-16')")
        center.upgrade()
        center.downgrade()
        center.upgrade()
        assert db.exec_driver_sql("SELECT id,shipment_id,created_by,external_ref,test_pdf FROM "
                                  "ark_invoice_shipment_print_jobs").one() == (17, 1, 4, None, None)
        assert sa.inspect(db).get_foreign_keys(center.JOBS)[0]["referred_table"] == "ark_invoice_shipments"
        assert db.exec_driver_sql("SELECT COUNT(*) FROM ark_invoice_print_channels "
                                  "WHERE submit_key_hash IS NULL").scalar() == 2
        db.exec_driver_sql("INSERT INTO ark_invoice_shipment_print_jobs "
                           "(channel_code,external_ref,status,source_version,created_at,updated_at) "
                           "VALUES ('QR1','example','sent','abc','2026-12-16','2026-12-16')")
        with pytest.raises(RuntimeError, match="不能回退"):
            center.downgrade()


def test_mysql_sql_preserves_column_types_and_medium_blob():
    center = versions()[-1]
    out = StringIO()
    with Operations.context(MigrationContext.configure(dialect_name="mysql", opts={"as_sql": True, "output_buffer": out})):
        center.upgrade()
    sql = out.getvalue()
    assert "MODIFY shipment_id BIGINT NULL" in sql and "MODIFY created_by INTEGER NULL" in sql
    assert "test_pdf MEDIUMBLOB" in sql and "CREATE UNIQUE INDEX uq_inv_print_external" in sql
