"""Replay the real upgrade from the deployed 186 merge on a fresh owned MySQL."""
from pathlib import Path
from types import SimpleNamespace

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import inspect, text

from app.core import config as application_config


def _prepare_186(connection):
    # As in test_mysql_main_portal_upgrade, supply only the old tables and columns
    # used by subsequent revisions. Alembic creates all post-186 objects itself.
    for table in (
        "ark_domestic_item_units", "ark_domestic_customer_ledger", "ark_battle_reports",
        "ark_customer_media_assets", "ark_order_portal_sites", "ark_order_portal_catalog_items",
        "ark_order_portal_quotes", "ark_order_portal_customer_access", "ark_order_portal_catalog_grants",
        "ark_customer_accounts", "ark_invoice_customer_profiles", "ark_shipping_inspections",
        "shipment_tracking", "ark_salary_period", "ark_receivables", "ark_receipt_batches",
        "ark_semifinished_materials", "order_product_process_progress", "ark_shipment_outbounds",
        "ark_shipment_settlement_items", "ark_settlement_applications", "ark_customer_orders",
        "ark_integration_apps", "ark_agent_runs", "ark_ai_chat_sessions", "ark_sales_public_pool_batches",
        "ark_invoice_delegate_grants",
    ):
        connection.exec_driver_sql(f"CREATE TABLE {table} (id BIGINT PRIMARY KEY)")
    for table in ("ark_users", "ark_roles", "ark_color_palette"):
        connection.exec_driver_sql(f"CREATE TABLE {table} (id INT UNSIGNED PRIMARY KEY)")
    for table in ("ark_domestic_customers", "ark_domestic_orders", "ark_domestic_order_items",
                  "ark_production_orders", "process_route"):
        connection.exec_driver_sql(f"CREATE TABLE {table} (id INT PRIMARY KEY)")

    for statement in (
        "CREATE TABLE ark_domestic_customer_requests (id BIGINT PRIMARY KEY, request_type VARCHAR(20), "
        "CONSTRAINT ck_dom_request_type CHECK (request_type IN ('recharge','adjust')))",
        "CREATE TABLE ark_order_portal_accounts (id BIGINT PRIMARY KEY, password_hash VARCHAR(255))",
        "CREATE TABLE ark_whatsapp_accounts (account_uid VARCHAR(80) PRIMARY KEY, status VARCHAR(20))",
        "CREATE TABLE ark_whatsapp_conversations (id BIGINT PRIMARY KEY, body VARCHAR(80))",
        "CREATE TABLE ark_whatsapp_messages (id BIGINT PRIMARY KEY, body VARCHAR(80))",
        "CREATE TABLE ark_whatsapp_bind_sessions (id BIGINT PRIMARY KEY, qr_code_url TEXT, last_payload JSON)",
        # Later migrations read these columns even when the source tables are empty.
        "CREATE TABLE ark_invoices (id BIGINT PRIMARY KEY, okki_new_deal BOOL)",
        "CREATE TABLE ark_invoice_items (id BIGINT PRIMARY KEY, invoice_id BIGINT, product_kind VARCHAR(24), "
        "created_at DATETIME, model VARCHAR(128))",
        "CREATE TABLE sys_dict (id INT AUTO_INCREMENT PRIMARY KEY, type VARCHAR(64), code VARCHAR(128), "
        "label VARCHAR(255), sort INT, is_active BOOL, remark TEXT, created_at DATETIME, updated_at DATETIME)",
        "CREATE TABLE ark_salary_record (id BIGINT PRIMARY KEY, employee_id BIGINT, snapshot_at DATETIME)",
        "CREATE TABLE ark_salary_employee_profile (id BIGINT PRIMARY KEY, hire_date DATE, insurance_entity VARCHAR(64))",
        "CREATE TABLE synced_payment (id BIGINT PRIMARY KEY, payment_amount DECIMAL(12,2), exchange_rate DECIMAL(12,6))",
        "CREATE TABLE commission_detail (id BIGINT PRIMARY KEY, payment_amount DECIMAL(12,2), "
        "salesperson_commission DECIMAL(12,2), supervisor_commission DECIMAL(12,2), "
        "second_supervisor_commission DECIMAL(12,2))",
        "CREATE TABLE ark_receipts (id BIGINT PRIMARY KEY, amount DECIMAL(14,2), bank_charge DECIMAL(14,2), "
        "source VARCHAR(24), status VARCHAR(24), batch_id BIGINT, receivable_id BIGINT, "
        "UNIQUE KEY uq_receipt_batch_target (batch_id, receivable_id))",
        "CREATE TABLE ark_production_order_items (id INT PRIMARY KEY, product_id BIGINT NOT NULL, "
        "model VARCHAR(100), product_name VARCHAR(255) NOT NULL)",
        "CREATE TABLE ark_aftersales_cases (id BIGINT UNSIGNED PRIMARY KEY, product_name_snapshot VARCHAR(256) NOT NULL)",
        "CREATE TABLE ark_customer_order_items (id BIGINT PRIMARY KEY, product_name VARCHAR(255), "
        "model VARCHAR(128), length VARCHAR(64), product_family VARCHAR(128))",
        "CREATE TABLE ark_customer_order_batch_map (id BIGINT PRIMARY KEY, product_family VARCHAR(128))",
        "CREATE TABLE ark_customer_reorder_windows (id BIGINT PRIMARY KEY, product_family VARCHAR(128))",
        "CREATE TABLE ark_customer_list_projections (id BIGINT PRIMARY KEY, primary_product_family VARCHAR(128))",
        "CREATE TABLE ark_battle_report_members (id BIGINT PRIMARY KEY, okki_user_id VARCHAR(100) NOT NULL)",
        "CREATE TABLE ark_std_prices (id BIGINT PRIMARY KEY, accessory_model VARCHAR(128))",
        "CREATE TABLE ark_safety_stock (id BIGINT PRIMARY KEY, product_id BIGINT NOT NULL)",
        "CREATE TABLE ark_production_cart (id BIGINT PRIMARY KEY, product_id BIGINT NOT NULL, "
        "user_id INT UNSIGNED, product_name VARCHAR(255) NOT NULL, model VARCHAR(100))",
        "CREATE TABLE ark_ai_providers (id INT PRIMARY KEY, is_enabled BOOL)",
        "CREATE TABLE ark_ai_presets (id INT PRIMARY KEY, model VARCHAR(128), parameters JSON, preset_name VARCHAR(128))",
        "CREATE TABLE ark_customer_research_tasks (id BIGINT PRIMARY KEY, created_at DATETIME)",
        "CREATE TABLE ark_ai_chat_messages (id BIGINT PRIMARY KEY, session_id BIGINT NOT NULL, "
        "content TEXT NOT NULL, status VARCHAR(32), UNIQUE KEY (session_id, id))",
        "CREATE TABLE ark_ai_call_logs (id BIGINT PRIMARY KEY, status VARCHAR(32))",
        "CREATE TABLE ark_shipment_settlements (id BIGINT PRIMARY KEY, invoice_id BIGINT, state VARCHAR(32), quote JSON)",
        "CREATE TABLE ark_settlement_events (id BIGINT PRIMARY KEY, settlement_id BIGINT, action VARCHAR(32))",
        "CREATE TABLE alembic_version (version_num VARCHAR(32) PRIMARY KEY)",
        "INSERT INTO alembic_version VALUES ('186_portal_announcement_merge')",
        "INSERT INTO ark_users VALUES (7)",
        "INSERT INTO ark_order_portal_accounts VALUES (1, 'synthetic-password-hash')",
        "INSERT INTO ark_domestic_customer_requests VALUES (1, 'recharge')",
        "INSERT INTO ark_whatsapp_accounts VALUES ('wa_synthetic', 'error')",
        "INSERT INTO ark_whatsapp_messages VALUES (1, 'synthetic retained message')",
        "INSERT INTO ark_whatsapp_conversations VALUES (1, 'synthetic retained conversation')",
        "INSERT INTO ark_whatsapp_bind_sessions VALUES "
        "(1, 'ephemeral', JSON_OBJECT('qr', 'ephemeral', 'qr_code_url', 'ephemeral', 'retained', 'audit'))",
    ):
        connection.exec_driver_sql(statement)


def test_accessory_columns_after_186_to_head(mysql_engine, monkeypatch):
    assert inspect(mysql_engine).get_table_names() == [], "Run this history test alone on a fresh MySQL instance"
    with mysql_engine.begin() as connection:
        _prepare_186(connection)

    monkeypatch.setattr(application_config, "get_settings", lambda: SimpleNamespace(commission_db_url=mysql_engine.url))
    config = Config()
    config.set_main_option("script_location", str(Path(__file__).resolve().parents[2] / "alembic"))
    heads = ScriptDirectory.from_config(config).get_heads()
    assert len(heads) == 1
    command.upgrade(config, "head")

    with mysql_engine.connect() as connection:
        assert connection.execute(text("SELECT version_num FROM alembic_version")).scalar_one() == heads[0]
        assert connection.scalar(text("SELECT password_hash FROM ark_order_portal_accounts WHERE id = 1")) == (
            "synthetic-password-hash"
        )
        schema = inspect(connection)
        families = {col["name"]: col for col in schema.get_columns("ark_order_portal_product_families")}
        items = {col["name"]: col for col in schema.get_columns("ark_order_portal_catalog_items")}
        assert families["option_axes_json"]["nullable"]
        assert items["option_values_json"]["nullable"]
        assert families["sale_unit"]["nullable"]
        assert families["unit_weight_grams"]["nullable"]
