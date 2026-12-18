"""Manual staff knowledge-update submissions from a paired extension device."""

from app.knowledge import update_item_service
from app.knowledge.service import KnowledgeError
from app.whatsapp_translation.errors import WhatsAppTranslationError
from app.whatsapp_translation.knowledge_cards import _live_knowledge_actor


def submit_update(db, identity, payload) -> dict:
    # Rebuild the live employee grant after device authentication; the shared
    # service then enforces knowledge:read and any referenced document ACL.
    try:
        actor = _live_knowledge_actor(db, identity)
        return update_item_service.submit_staff(db, actor, **payload.model_dump())
    except KnowledgeError as exc:
        code = {
            403: "knowledge_permission_denied",
            404: "knowledge_document_not_found",
            422: "knowledge_update_invalid_request",
        }.get(exc.status_code, "knowledge_update_failed")
        raise WhatsAppTranslationError(exc.status_code, code, str(exc)) from exc
