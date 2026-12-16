"""Exercise only the print feature's migration chain on a private SQLite engine."""
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
import pytest
import sqlalchemy as sa


def test_channel_upgrade_preserves_legacy_jobs_and_blocks_lossy_downgrade():
    versions = ScriptDirectory(str(Path(__file__).resolve().parents[1] / "alembic"))
    old = versions.get_revision("302_invoice_shipping").module
    new = versions.get_revision("303_dynamic_print_channels").module
    assert new.down_revision == old.revision
    engine = sa.create_engine("sqlite://")
    with engine.begin() as connection, Operations.context(MigrationContext.configure(connection)):
        old.upgrade()
        connection.exec_driver_sql("UPDATE ark_invoice_print_channels SET device_id='primary', is_paused=1 "
                                   "WHERE carrier='DHL'")
        connection.exec_driver_sql("INSERT INTO ark_invoice_shipment_print_jobs "
                                   "(shipment_id,status,source_version,created_by,created_at,updated_at) "
                                   "VALUES (1,'pending','sample',1,'2026-12-15','2026-12-15')")
        new.upgrade()
        assert connection.exec_driver_sql("SELECT carrier,device_id,is_paused,route_to,key_hash "
                                          "FROM ark_invoice_print_channels ORDER BY carrier").all() == [
            ("DHL", "primary", 1, None, None), ("FEDEX", None, 0, None, None)]
        assert connection.exec_driver_sql("SELECT status,channel_code FROM ark_invoice_shipment_print_jobs").one() == (
            "pending", None)
        new.downgrade()
        new.upgrade()
        connection.exec_driver_sql("INSERT INTO ark_invoice_print_channels (carrier,is_paused,key_hash) "
                                   "VALUES ('WH2',1,'digest')")
        with pytest.raises(RuntimeError, match="不能回退"):
            new.downgrade()
        assert connection.exec_driver_sql("SELECT COUNT(*) FROM ark_invoice_print_channels").scalar() == 3
    engine.dispose()
