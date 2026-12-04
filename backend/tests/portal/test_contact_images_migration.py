from importlib.util import module_from_spec, spec_from_file_location
from io import StringIO
from pathlib import Path

from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.script import ScriptDirectory
import pytest


def test_mysql_contact_image_ddl_and_downgrade(monkeypatch):
    alembic = Path(__file__).resolve().parents[2] / "alembic"
    config = Config()
    config.set_main_option("script_location", str(alembic))
    script = ScriptDirectory.from_config(config)
    revision = script.get_revision("290_add_portal_contact_images")
    assert len(script.get_heads()) == 1 and revision.down_revision == "289_order_sync_queue"
    spec = spec_from_file_location("contact_images_migration", revision.path)
    migration = module_from_spec(spec)
    spec.loader.exec_module(migration)
    output = StringIO()
    monkeypatch.setattr(migration, "op", Operations(MigrationContext.configure(
        dialect_name="mysql", opts={"as_sql": True, "output_buffer": output})))
    migration.upgrade()
    sql = output.getvalue()
    assert "CREATE TABLE ark_order_portal_contact_images" in sql
    assert "COMMENT='客户下单门户业务员名片二维码上传记录'" in sql
    assert "content MEDIUMBLOB NOT NULL" in sql and "uploaded_by INTEGER UNSIGNED NOT NULL" in sql
    assert "FOREIGN KEY(site_id) REFERENCES ark_order_portal_sites (id) ON DELETE RESTRICT" in sql
    assert "FOREIGN KEY(uploaded_by) REFERENCES ark_users (id) ON DELETE RESTRICT" in sql
    with pytest.raises(RuntimeError, match="Preserve uploaded portal contact images"):
        migration.downgrade()
