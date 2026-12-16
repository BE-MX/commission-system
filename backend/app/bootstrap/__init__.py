"""应用启动期的初始化任务 (DB 探活 / 规则加载 / 数据种子 / 静态文件挂载)"""

from app.bootstrap.database import check_database_connection, load_business_rules
from app.bootstrap.seed_auth import seed_admin_and_permissions
from app.bootstrap.seed_ai import auto_init_ai_presets
from app.bootstrap.seed_asset import seed_asset_dimensions
from app.bootstrap.seed_salary import seed_salary_rules
from app.bootstrap.seed_agent_runtime import seed_agent_runtime_profiles
from app.bootstrap.seed_whatsapp_translation import seed_whatsapp_translation_glossary
from app.bootstrap.seed_knowledge_hub import seed_knowledge_hub_dicts
from app.bootstrap.seed_task import seed_task_modules
from app.bootstrap.static_files import mount_uploads, mount_frontend
from app.bootstrap.portal_outbound import initialize_portal_outbound
from app.bootstrap.resources import check_pdf_export_resources, check_expo_watermark

__all__ = [
    "initialize_portal_outbound",
    "check_expo_watermark",
    "check_database_connection",
    "load_business_rules",
    "seed_admin_and_permissions",
    "auto_init_ai_presets",
    "seed_asset_dimensions",
    "seed_salary_rules",
    "seed_agent_runtime_profiles",
    "seed_whatsapp_translation_glossary",
    "seed_knowledge_hub_dicts",
    "seed_task_modules",
    "mount_uploads",
    "mount_frontend",
    "check_pdf_export_resources",
]
