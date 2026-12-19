"""Isolated SQLite upgrade/downgrade and single-head checks for M-2."""

import importlib.util
import io
from pathlib import Path

from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
import sqlalchemy as sa

from app.knowledge.models import KnowledgeUpdateItem


def _migration():
    path = Path(__file__).resolve().parents[1] / "alembic/versions/312_knowledge_update_items.py"
    spec = importlib.util.spec_from_file_location("kh_update_items_migration", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def test_sqlite_upgrade_downgrade_and_single_head():
    engine = sa.create_engine("sqlite:///:memory:")
    metadata = sa.MetaData()
    sa.Table(
        "ark_users",
        metadata,
        sa.Column("id", sa.Integer(), primary_key=True),
    )
    sa.Table(
        "ark_knowledge_documents",
        metadata,
        sa.Column("id", sa.BigInteger(), primary_key=True),
    )
    metadata.create_all(engine)

    with engine.begin() as conn:
        with Operations.context(MigrationContext.configure(conn)):
            _migration().upgrade()
        reflected = sa.MetaData()
        reflected.reflect(conn)
        table = reflected.tables["ark_knowledge_update_items"]
        assert set(table.c.keys()) == set(KnowledgeUpdateItem.__table__.c.keys())
        assert table.c.created_at.nullable is False
        assert table.c.handled_at.nullable is True
        with Operations.context(MigrationContext.configure(conn)):
            _migration().downgrade()
        reflected_after = sa.MetaData()
        reflected_after.reflect(conn)
        assert "ark_knowledge_update_items" not in reflected_after.tables
    engine.dispose()

    root = Path(__file__).resolve().parents[2]
    scripts = ScriptDirectory.from_config(Config(str(root / "backend/alembic.ini")))
    assert scripts.get_heads() == ["312_knowledge_update_items"]


def test_mysql_ddl_uses_matching_unsigned_user_keys_and_mediumtext():
    mod = _migration()
    assert mod.down_revision == "311_knowledge_hub_batch1"
    assert len(mod.revision) <= 32
    buffer = io.StringIO()
    context = MigrationContext.configure(dialect_name="mysql", opts={"as_sql": True, "output_buffer": buffer})
    with Operations.context(context):
        mod.upgrade()
    ddl = buffer.getvalue()
    assert "ark_knowledge_update_items" in ddl
    assert "MEDIUMTEXT" in ddl
    assert "INTEGER UNSIGNED" in ddl
    assert "FOREIGN KEY(document_id) REFERENCES ark_knowledge_documents (id)" in ddl
    assert "FOREIGN KEY(created_by) REFERENCES ark_users (id)" in ddl
    assert "FOREIGN KEY(handled_by) REFERENCES ark_users (id)" in ddl
