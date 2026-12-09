from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError


def test_adjustment_voucher_migration_on_mysql(mysql_engine):
    source = Path(__file__).resolve().parents[2] / 'alembic/versions/296_domestic_adjustment_vouchers.py'
    spec = spec_from_file_location('adjustment_voucher_migration', source)
    migration = module_from_spec(spec)
    spec.loader.exec_module(migration)
    with mysql_engine.begin() as conn:
        conn.exec_driver_sql('CREATE TABLE ark_domestic_customer_requests (id BIGINT PRIMARY KEY, amount DECIMAL(14,2)) ENGINE=InnoDB')
        conn.exec_driver_sql('CREATE TABLE ark_domestic_customer_ledger (id BIGINT PRIMARY KEY, amount DECIMAL(14,2)) ENGINE=InnoDB')
        conn.exec_driver_sql('INSERT INTO ark_domestic_customer_requests VALUES (1, 25.00)')
        conn.exec_driver_sql('INSERT INTO ark_domestic_customer_ledger VALUES (1, 25.00)')
        migration.op = Operations(MigrationContext.configure(conn))
        migration.upgrade()

        assert conn.exec_driver_sql('SELECT amount, adjustment_vouchers FROM ark_domestic_customer_requests').one() == (25, None)
        assert conn.exec_driver_sql('SELECT amount, adjustment_request_id FROM ark_domestic_customer_ledger').one() == (25, None)
        assert [index['name'] for index in inspect(conn).get_indexes('ark_domestic_customer_ledger')] == [
            'idx_dom_ledger_adjustment_request',
        ]
        conn.exec_driver_sql("""INSERT INTO ark_domestic_adjustment_vouchers
            (id, customer_id, created_by, created_at, file_path, content_type, sha256)
            VALUES ('demo', 1, 1, '2026-12-08 10:00:00', 'adjustment-vouchers/demo.webp', 'image/webp', 'hash')""")
        assert conn.exec_driver_sql('SELECT discard_pending FROM ark_domestic_adjustment_vouchers').scalar_one() == 0
        conn.exec_driver_sql("UPDATE ark_domestic_adjustment_vouchers SET bound_request_id=1 WHERE id='demo'")
        assert conn.exec_driver_sql('SELECT bound_request_id FROM ark_domestic_adjustment_vouchers').scalar_one() == 1
        with pytest.raises(IntegrityError):
            conn.exec_driver_sql("UPDATE ark_domestic_adjustment_vouchers SET bound_request_id=999 WHERE id='demo'")

        with pytest.raises(RuntimeError, match='Adjustment voucher evidence must be preserved'):
            migration.downgrade()
        assert conn.exec_driver_sql('SELECT bound_request_id FROM ark_domestic_adjustment_vouchers').scalar_one() == 1
        conn.exec_driver_sql('DELETE FROM ark_domestic_adjustment_vouchers')

        conn.exec_driver_sql("UPDATE ark_domestic_customer_requests SET adjustment_vouchers=JSON_ARRAY('demo.webp')")
        with pytest.raises(RuntimeError, match='Adjustment voucher evidence must be preserved'):
            migration.downgrade()
        assert inspect(conn).has_table('ark_domestic_adjustment_vouchers')
        conn.exec_driver_sql('UPDATE ark_domestic_customer_requests SET adjustment_vouchers=NULL')

        conn.exec_driver_sql('UPDATE ark_domestic_customer_ledger SET adjustment_request_id=1')
        with pytest.raises(RuntimeError, match='Adjustment voucher evidence must be preserved'):
            migration.downgrade()
        assert inspect(conn).has_table('ark_domestic_adjustment_vouchers')
        conn.exec_driver_sql('UPDATE ark_domestic_customer_ledger SET adjustment_request_id=NULL')

        migration.downgrade()
        schema = inspect(conn)
        assert not schema.has_table('ark_domestic_adjustment_vouchers')
        assert [column['name'] for column in schema.get_columns('ark_domestic_customer_requests')] == ['id', 'amount']
        assert [column['name'] for column in schema.get_columns('ark_domestic_customer_ledger')] == ['id', 'amount']
        assert conn.exec_driver_sql('SELECT * FROM ark_domestic_customer_requests').one() == (1, 25)
        assert conn.exec_driver_sql('SELECT * FROM ark_domestic_customer_ledger').one() == (1, 25)
