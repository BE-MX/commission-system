"""Database connections owned only by the background snapshot refresher.

Socket timeouts bound individual blocking I/O, not the total job duration.
NullPool discards connections after each transaction; no delivery/request pool
or global driver settings are changed.
"""
from functools import lru_cache

from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from app.core.config import get_settings
from app.core.database import _set_mysql_session_timezone

CONNECT_TIMEOUT_SECONDS = 5
READ_TIMEOUT_SECONDS = 15
WRITE_TIMEOUT_SECONDS = 15


def _create_engine(url):
    engine = create_engine(
        url,
        connect_args={
            "connect_timeout": CONNECT_TIMEOUT_SECONDS,
            "read_timeout": READ_TIMEOUT_SECONDS,
            "write_timeout": WRITE_TIMEOUT_SECONDS,
        },
        poolclass=NullPool,
        # Session.close already rolls back. No second reset on return to a
        # pool that never reuses connections (including failed connections).
        pool_reset_on_return=None,
        echo=False,
        hide_parameters=True,
    )
    event.listen(engine, "connect", _set_mysql_session_timezone)
    return engine


@lru_cache(maxsize=1)
def _engine():
    return _create_engine(get_settings().commission_db_url)


def refresh_session():
    """Include connect, SELECT, DML, COMMIT, ROLLBACK and close in one scope."""
    return Session(bind=_engine(), autocommit=False, autoflush=False)
