"""Isolated SQLite + MySQL DDL verification for M-1 (303_knowledge_hub_batch1)."""

import importlib.util
import io
from pathlib import Path

from alembic.migration import MigrationContext
from alembic.operations import Operations
import sqlalchemy as sa

from app.knowledge.models import (
    KnowledgeDisclosure,
    KnowledgeIndexState,
    KnowledgeRevisionFlag,
    KnowledgeRevisionMeta,
    KnowledgeSection,
    KnowledgeSectionMeta,
)


def _migration():
    path = Path(__file__).resolve().parents[1] / "alembic/versions/303_knowledge_hub_batch1.py"
    spec = importlib.util.spec_from_file_location("kh_batch1_migration", path)
    module = importlib.util.module_from_spec(spec)
    assert spec.loader is not None
    spec.loader.exec_module(module)
    return module


def _create_prereq_tables(metadata: sa.MetaData) -> None:
    sa.Table(
        "ark_knowledge_libraries",
        metadata,
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("managed_by", sa.String(32), nullable=True),
        sa.Column("category", sa.String(16), nullable=False),
    )
    sa.Table(
        "ark_knowledge_documents",
        metadata,
        sa.Column("id", sa.Integer(), primary_key=True),
    )
    sa.Table(
        "ark_knowledge_revisions",
        metadata,
        sa.Column("id", sa.Integer(), primary_key=True),
    )


def test_migration_upgrade_backfills_company_visibility_and_downgrades_cleanly():
    engine = sa.create_engine("sqlite:///:memory:")
    metadata = sa.MetaData()
    _create_prereq_tables(metadata)
    metadata.create_all(engine)

    with engine.begin() as conn:
        conn.execute(
            sa.text(
                "INSERT INTO ark_knowledge_libraries (id, name, managed_by, category) VALUES "
                "(1, 'Company', NULL, 'company'), "
                "(2, 'Announcements', 'announcement', 'company'), "
                "(3, 'Dept', NULL, 'department')"
            )
        )
        with Operations.context(MigrationContext.configure(conn)):
            _migration().upgrade()

        vis = dict(conn.execute(sa.text("SELECT id, visibility FROM ark_knowledge_libraries")).fetchall())
        assert vis == {1: "all_readers", 2: "members", 3: "members"}

        idx_row = conn.execute(
            sa.text(
                "SELECT id, generation, is_disclosures_imported, has_skipped_mandatory, disclosures_version "
                "FROM ark_knowledge_index_states"
            )
        ).fetchone()
        assert idx_row == (1, 1, 0, 0, 1)

        reflected = sa.MetaData()
        reflected.reflect(conn)
        expected_tables = {
            "ark_knowledge_sections": KnowledgeSection,
            "ark_knowledge_index_states": KnowledgeIndexState,
            "ark_knowledge_revision_metas": KnowledgeRevisionMeta,
            "ark_knowledge_section_metas": KnowledgeSectionMeta,
            "ark_knowledge_disclosures": KnowledgeDisclosure,
            "ark_knowledge_revision_flags": KnowledgeRevisionFlag,
        }
        for tbl_name, model_cls in expected_tables.items():
            assert tbl_name in reflected.tables
            assert set(reflected.tables[tbl_name].c.keys()) == set(model_cls.__table__.c.keys())

        with Operations.context(MigrationContext.configure(conn)):
            _migration().downgrade()

        reflected_after = sa.MetaData()
        reflected_after.reflect(conn)
        assert "visibility" not in reflected_after.tables["ark_knowledge_libraries"].c
        for tbl_name in expected_tables:
            assert tbl_name not in reflected_after.tables
    engine.dispose()


def test_mysql_ddl_and_revision_metadata():
    mod = _migration()
    assert mod.down_revision == "299_invoice_delegate_receipt"
    assert len(mod.revision) <= 32

    buffer = io.StringIO()
    ctx = MigrationContext.configure(dialect_name="mysql", opts={"as_sql": True, "output_buffer": buffer})
    with Operations.context(ctx):
        mod.upgrade()
    ddl = buffer.getvalue()
    assert "ALTER TABLE ark_knowledge_libraries ADD COLUMN visibility VARCHAR(16) NOT NULL" in ddl
    assert "DEFAULT 'members'" in ddl
    assert "INSERT INTO ark_knowledge_index_states" in ddl
    assert "UPDATE ark_knowledge_libraries SET visibility = 'all_readers'" in ddl
    assert "MEDIUMTEXT" in ddl
    assert "TINYINT(1)" in ddl
    assert "INTEGER UNSIGNED" in ddl
    assert "ark_knowledge_sections" in ddl
    assert "ark_knowledge_index_states" in ddl
    assert "is_disclosures_imported" in ddl
    assert "has_skipped_mandatory" in ddl
    assert "disclosures_version" in ddl
    assert "ark_knowledge_revision_metas" in ddl
    assert "has_empty_sections" in ddl
    assert "ark_knowledge_section_metas" in ddl
    assert "ark_knowledge_disclosures" in ddl
    assert "ark_knowledge_revision_flags" in ddl
