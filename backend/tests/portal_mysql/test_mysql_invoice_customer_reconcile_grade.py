"""C1: real reconciliation/grade entries on the suite's owned MySQL process.

Synthetic domain schema (indexes retained, historical FKs omitted), real local
authorization and transactions, synthetic provider GETs. Never accepts a URL.
Run with this directory's --confcutdir and explicit owned-server options.
"""
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic, sleep

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import ForeignKeyConstraint, MetaData, create_engine, event
from sqlalchemy.orm import Session, object_session
from sqlalchemy.pool import NullPool

from tests import conftest as registered_models  # noqa: F401
from tests import test_invoice_customer_reconcile as original
from tests.authority_helpers import seed_authority
from app.auth.dependencies import get_current_user
from app.auth.models import ArkUserExternalBinding
from app.client_desk.router import put_grade
from app.client_desk.schemas import GradePut
from app.core import config
from app.core.database import Base, get_db
from app.invoice import customer_reconcile_service as service, okki_client
from app.invoice.customer_reconcile_router import router
from app.invoice.models import CustomerProfile, Invoice, InvoiceCommerceEvent
from app.portal.errors import register_portal_error_handler
from app.system.models import SysDict


def active_isolation(connection):
    return connection.exec_driver_sql('''SELECT e.ISOLATION_LEVEL
        FROM performance_schema.events_transactions_current e
        JOIN performance_schema.threads t ON t.THREAD_ID=e.THREAD_ID
        WHERE t.PROCESSLIST_ID=CONNECTION_ID() AND e.STATE='ACTIVE' ''').scalar_one()


@pytest.fixture(params=['READ COMMITTED', 'REPEATABLE READ'])
def grade_case(mysql_engine, request, monkeypatch):
    engine = mysql_engine.execution_options(isolation_level=request.param)
    schema = MetaData()
    prefixes = ('ark_invoice', 'ark_receipt', 'ark_shipping', 'ark_order_portal',
                'ark_commerce_', 'ark_sales_return', 'ark_permission', 'ark_user_',
                'ark_okki_', 'ark_outbound_', 'ark_shipment_', 'ark_receivable', 'ark_settlement_')
    names = {'ark_users', 'ark_roles', 'ark_permissions', 'ark_user_roles',
             'ark_role_permissions', 'ark_employee_bindings', SysDict.__tablename__}
    for table in Base.metadata.tables.values():
        if not (table.name.startswith(prefixes) or table.name in names):
            continue
        clone = table.to_metadata(schema)
        for constraint in list(clone.constraints):
            if isinstance(constraint, ForeignKeyConstraint):
                clone.constraints.remove(constraint)
        for column in clone.columns:
            column.foreign_keys.clear()
        clone.foreign_keys.clear()
    schema.create_all(engine)
    with engine.begin() as connection:
        for table in schema.tables.values():
            connection.exec_driver_sql('TRUNCATE TABLE `' + table.name + '`')
        connection.exec_driver_sql("UPDATE performance_schema.setup_consumers SET ENABLED='YES' WHERE NAME='events_transactions_current'")
        connection.exec_driver_sql("UPDATE performance_schema.setup_instruments SET ENABLED='YES',TIMED='YES' WHERE NAME='transaction'")
        connection.exec_driver_sql('CREATE DATABASE IF NOT EXISTS lsordertest')
        for name in ('okki_orders', 'okki_outbound_records', 'okki_outbound_record_items'):
            connection.exec_driver_sql('CREATE TABLE IF NOT EXISTS lsordertest.' + name + ' (dummy INT)')
        connection.execute(Base.metadata.tables['ark_commerce_transition_policy'].insert().values(id=1, phase='legacy_only', version=1))
        connection.exec_driver_sql("INSERT INTO ark_order_portal_auth_barriers (code,version) VALUES('authority',1)")
        connection.exec_driver_sql('DROP TABLE IF EXISTS lsordertest.customer_info')
        connection.exec_driver_sql('CREATE TABLE lsordertest.customer_info (company_id BIGINT PRIMARY KEY,company_name VARCHAR(255),country_name VARCHAR(64),owner_user_ids JSON)')
        connection.exec_driver_sql("INSERT INTO lsordertest.customer_info VALUES(82002,'Target','GB','[7008]')")
    settings = config.get_settings().model_copy(update={
        'CLIENT_DESK_ENABLED': True, 'CLIENT_DESK_PILOT_USER_IDS': [8],
        'CLIENT_DESK_SALESPERSON_ACCESS_ENABLED': False})
    monkeypatch.setattr(config, 'get_settings', lambda: settings)
    monkeypatch.setattr(okki_client, 'get_company_availability', lambda *a, **kw:
        {'company_id': '82002', 'status': 'active', 'owner_user_ids': ['7008']})
    with Session(engine, autoflush=False) as db:
        generator = original.case.__wrapped__(db, monkeypatch)
        case = next(generator)
        try:
            seed_authority(db, 8, 'client_desk:read', 'client_desk:write')
            db.add(ArkUserExternalBinding(ark_user_id=8, provider='okki', external_account_id='7008',
                binding_status='active', is_primary=True))
            db.add(SysDict(type='customer_grade', code='B', label='B', is_active=True))
            # Neighbors make the exact missing-key interval observable.
            db.add_all([CustomerProfile(customer_id=key, customer_grade='S') for key in ('82001', '82003')])
            db.commit()
            case.engine, case.patch, case.isolation = engine, monkeypatch, request.param
            yield case
        finally:
            try:
                next(generator)
            except StopIteration:
                pass


def request(case, token=None, *, allow_unhandled=False):
    """Pin the physical connection through response and subsequent transaction."""
    app = FastAPI()
    app.include_router(router)
    register_portal_error_handler(app)
    app.dependency_overrides[get_current_user] = lambda: case.user
    with case.engine.connect() as connection:
        identity = connection.exec_driver_sql('SELECT CONNECTION_ID()').scalar_one()
        timeout = connection.exec_driver_sql('SELECT @@SESSION.innodb_lock_wait_timeout').scalar_one()
        connection.commit()
        commits = []
        def dependency():
            with Session(connection, autoflush=False) as db:
                event.listen(db, 'after_commit', lambda session: commits.append(monotonic()))
                try:
                    yield db
                finally:
                    db.rollback()
        app.dependency_overrides[get_db] = dependency
        path = f'/api/invoice/invoices/{case.invoice_id}/customer-reconcile/'
        with TestClient(app, raise_server_exceptions=not allow_unhandled) as client:
            response = client.post(path + ('confirm' if token else 'preview'),
                                   json={'confirmation': token} if token else None)
        # A real next table transaction, not just @@SESSION's unchanged default.
        connection.exec_driver_sql('SELECT customer_id FROM ark_invoice_customer_profiles WHERE customer_id=\'82001\' FOR UPDATE').all()
        assert active_isolation(connection) == case.isolation
        assert connection.exec_driver_sql('SELECT @@SESSION.innodb_lock_wait_timeout').scalar_one() == timeout
        assert connection.exec_driver_sql('SELECT CONNECTION_ID()').scalar_one() == identity
        connection.rollback()
        return response, identity, commits


def preview_token(case):
    response, _, _ = request(case)
    assert response.status_code == 200, response.text
    return response.json()['data']['confirmation']


def test_verified_stock_receipt_without_local_order_number(grade_case):
    from tests.test_invoice_customer_reconcile_stock import original_order, verified_receipt
    from app.receipt.models import Receipt, ReceiptIntent

    case = grade_case
    original_order(case)
    verified_receipt(case)
    response, _, _ = request(case)
    assert response.status_code == 200, response.text
    proposal = response.json()['data']
    assert proposal['order_no'] == 'ORDER-A'
    result, _, _ = request(case, proposal['confirmation'])
    assert result.status_code == 200, result.text
    with Session(case.engine) as db:
        invoice = db.get(Invoice, case.invoice_id)
        assert invoice.xiaoman_order_no is None
        assert invoice.customer_id == db.get(Receipt, case.receipt_id).customer_id == '82002'
        assert db.query(ReceiptIntent).one().customer_id == '82002'


def write_grade(case, expected=None, identifiers=None):
    with case.engine.connect() as connection:
        identity = connection.exec_driver_sql('SELECT CONNECTION_ID()').scalar_one()
        connection.commit()
        if identifiers is not None:
            identifiers.append(identity)
        with Session(connection) as db:
            result = put_grade(82002, GradePut(grade='B', expected_grade=expected), db,
                {'id': 8, 'sub': '8', 'roles': [], 'permissions': ['client_desk:write']})
            return result, identity, monotonic()


def wait_for_grade_lock(engine, identifiers):
    deadline = monotonic() + 4
    while monotonic() < deadline:
        with engine.connect() as connection:
            rows = connection.exec_driver_sql('''SELECT t.PROCESSLIST_ID,l.OBJECT_NAME
                FROM performance_schema.data_lock_waits w
                JOIN performance_schema.data_locks l ON l.ENGINE_LOCK_ID=w.REQUESTING_ENGINE_LOCK_ID
                JOIN performance_schema.threads t ON t.THREAD_ID=w.REQUESTING_THREAD_ID''').all()
        if any(identity in identifiers and name == CustomerProfile.__tablename__ for identity, name in rows):
            return
        sleep(.02)
    raise AssertionError('Writer did not wait on the actual customer grade index')


@pytest.mark.parametrize('existing', [None, 'S'])
def test_grade_writer_waits_for_final_reconcile_commit(grade_case, existing):
    case = grade_case
    if existing:
        with Session(case.engine) as db:
            db.add(CustomerProfile(customer_id='82002', customer_grade=existing))
            db.commit()
    token = preview_token(case)
    entered, release = Event(), Event()
    plan = service.scope.photo_plan
    def paused(state, live):
        db = object_session(state.invoice)
        assert active_isolation(db.connection()) == 'REPEATABLE READ'
        locks = db.connection().exec_driver_sql('''SELECT l.INDEX_NAME,l.LOCK_MODE
            FROM performance_schema.data_locks l
            JOIN performance_schema.threads t ON t.THREAD_ID=l.THREAD_ID
            WHERE t.PROCESSLIST_ID=CONNECTION_ID()
              AND l.OBJECT_NAME='ark_invoice_customer_profiles' AND l.LOCK_TYPE='RECORD' ''').all()
        assert len(locks) == 1 and locks[0][0] == 'PRIMARY', locks
        assert locks[0][1] == ('X,GAP' if existing is None else 'X,REC_NOT_GAP'), locks
        entered.set()
        assert release.wait(10)
        return plan(state, live)
    case.patch.setattr(service.scope, 'photo_plan', paused)
    identifiers = []
    with ThreadPoolExecutor(2) as executor:
        first = executor.submit(request, case, token)
        try:
            if not entered.wait(5):
                first.result(timeout=1)  # Surface a failed assertion in the paused request.
                pytest.fail('Confirmation did not reach its final grade snapshot')
            second = executor.submit(write_grade, case, existing, identifiers)
            wait_for_grade_lock(case.engine, identifiers)
            assert not second.done()
            # No table-wide lock: an existing neighbor and a key outside the
            # missing target's (82001, 82003) gap can commit independently.
            with case.engine.begin() as connection:
                connection.exec_driver_sql("UPDATE ark_invoice_customer_profiles SET customer_grade='A' WHERE customer_id='82001'")
                connection.exec_driver_sql("INSERT INTO ark_invoice_customer_profiles(customer_id,customer_grade) VALUES('90000','A')")
        finally:
            release.set()
        response, first_id, commits = first.result(timeout=10)
        result, second_id, committed_at = second.result(timeout=10)
    assert response.status_code == 200, response.text
    assert result['data']['grade'] == 'B'
    assert commits and commits[-1] <= committed_at
    observer_engine = create_engine(case.engine.url, poolclass=NullPool, hide_parameters=True)
    try:
        with observer_engine.connect() as observer, Session(observer) as db:
            third_id = observer.exec_driver_sql('SELECT CONNECTION_ID()').scalar_one()
            assert len({first_id, second_id, third_id}) == 3
            assert db.get(Invoice, case.invoice_id).customer_grade == existing
            assert db.get(CustomerProfile, '82002').customer_grade == 'B'
            assert db.query(InvoiceCommerceEvent).filter_by(action=service.APPLY).count() == 1
    finally:
        observer_engine.dispose()


@pytest.mark.parametrize('existing', [None, 'S'])
def test_real_grade_writer_during_remote_read_commits_then_rejects(grade_case, existing):
    case = grade_case
    if existing:
        with Session(case.engine) as db:
            db.add(CustomerProfile(customer_id='82002', customer_grade=existing))
            db.commit()
    token = preview_token(case)
    entered, release = Event(), Event()
    read = service.evidence.remote.read
    def paused(*args, **kwargs):
        entered.set()
        assert release.wait(10)
        return read(*args, **kwargs)
    case.patch.setattr(service.evidence.remote, 'read', paused)
    with ThreadPoolExecutor(2) as executor:
        first = executor.submit(request, case, token)
        try:
            assert entered.wait(5)
            result, writer_id, _ = executor.submit(write_grade, case, existing).result(timeout=3)
            assert result['data']['grade'] == 'B'
        finally:
            release.set()
        response, reader_id, _ = first.result(timeout=10)
    assert writer_id != reader_id
    assert response.status_code == 409, response.text
    with Session(case.engine) as db:
        assert db.get(Invoice, case.invoice_id).customer_id == '82001'
        assert db.query(InvoiceCommerceEvent).filter_by(action=service.APPLY).count() == 0


@pytest.mark.parametrize('point', ['start', 'authorization', 'audit', 'commit'])
def test_final_transaction_failure_restores_connection_and_rolls_back(grade_case, point):
    case = grade_case
    token = preview_token(case)
    from sqlalchemy.exc import OperationalError
    from fastapi import HTTPException
    def fail_sql(connection, cursor, statement, parameters, context, many):
        if ((point == 'start' and statement == 'START TRANSACTION') or
                (point == 'audit' and statement.startswith('INSERT INTO ark_invoice_commerce_events'))):
            raise OperationalError(statement, {}, Exception('Synthetic local failure'))
    capture = service.scope.capture
    counter = [0]
    def fail_authority(*args, **kwargs):
        counter[0] += 1
        state = capture(*args, **kwargs)
        if point == 'authorization' and counter[0] == 2:
            raise HTTPException(403, 'Synthetic revocation after final transaction begins')
        return state
    def fail_commit(db):
        if point == 'commit':
            raise OperationalError('COMMIT', {}, Exception('Synthetic pre-commit failure'))
    event.listen(case.engine, 'before_cursor_execute', fail_sql)
    event.listen(Session, 'before_commit', fail_commit)
    case.patch.setattr(service.scope, 'capture', fail_authority)
    try:
        response, _, _ = request(case, token, allow_unhandled=point == 'start')
    finally:
        event.remove(case.engine, 'before_cursor_execute', fail_sql)
        event.remove(Session, 'before_commit', fail_commit)
    # Authority's generic unavailable exception has no global HTTP mapping;
    # this injected begin failure remains a closed 500, not a successful write.
    expected_status = {'authorization': 403, 'start': 500}.get(point, 503)
    assert response.status_code == expected_status, response.text
    with Session(case.engine) as db:
        assert db.get(Invoice, case.invoice_id).customer_id == '82001'
        assert db.get(CustomerProfile, '82002') is None
        assert db.query(InvoiceCommerceEvent).filter_by(action=service.APPLY).count() == 0
    # Same token can still complete after the injected failure is removed.
    response, _, _ = request(case, token)
    assert response.status_code == 200, response.text


def test_final_grade_wait_is_bounded_and_retryable(grade_case):
    case = grade_case
    from app.portal import authority
    settings = authority.get_settings().model_copy(update={'PORTAL_LOCK_WAIT_SECONDS': 1})
    case.patch.setattr(authority, 'get_settings', lambda: settings)
    token = preview_token(case)
    entered, release = Event(), Event()
    read = service.evidence.remote.read
    def paused(*args, **kwargs):
        entered.set()
        assert release.wait(10)
        return read(*args, **kwargs)
    case.patch.setattr(service.evidence.remote, 'read', paused)
    with case.engine.connect() as blocker, ThreadPoolExecutor(1) as executor:
        first = executor.submit(request, case, token)
        assert entered.wait(5)
        blocker.exec_driver_sql("INSERT INTO ark_invoice_customer_profiles(customer_id,customer_grade) VALUES('82002','B')")
        started = monotonic()
        release.set()
        try:
            response, _, _ = first.result(timeout=5)
            elapsed = monotonic() - started
            assert response.status_code == 503, response.text
            assert .8 <= elapsed < 3.5, elapsed
        finally:
            blocker.rollback()
    with Session(case.engine) as db:
        assert db.get(Invoice, case.invoice_id).customer_id == '82001'
        assert db.query(InvoiceCommerceEvent).filter_by(action=service.APPLY).count() == 0
    response, _, _ = request(case, token)
    assert response.status_code == 200, response.text
