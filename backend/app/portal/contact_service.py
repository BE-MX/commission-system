"""Explicitly approved outward profiles, scoped to the current assigned employee."""
from hashlib import sha256

from sqlalchemy import select

from app.auth.models import ArkUser
from app.portal.contact_models import ContactImage
from app.portal.schemas import SitePolicy
from app.portal.errors import reject


def validate_contacts(db, site, contacts):
    ids = [int(contact.user_id) for contact in contacts if contact.approved]
    if ids:
        active = set(db.scalars(select(ArkUser.id).where(ArkUser.id.in_(ids),
            ArkUser.is_active.is_(True), ArkUser.deleted_at.is_(None))).all())
        if active != set(ids):
            reject('CONTACT_EMPLOYEE_UNAVAILABLE', '只能批准当前启用员工的对外联系方式。', 422)
    references = {(getattr(contact, f"{kind}_qr"), kind) for contact in contacts
                  for kind in ("whatsapp", "instagram") if getattr(contact, f"{kind}_qr")}
    if not references:
        return
    available = set() if site is None else set(db.execute(
        select(ContactImage.public_id, ContactImage.kind).where(ContactImage.site_id == site.id,
            ContactImage.public_id.in_({public_id for public_id, _ in references}))).tuples())
    if not references <= available:
        reject("CONTACT_IMAGE_UNAVAILABLE", "二维码不存在或与当前站点、渠道不匹配，请重新上传。", 422)


def employee_options(db):
    # Site administrators choose a stable employee; private account channels stay private.
    rows = db.execute(select(ArkUser.id, ArkUser.real_name).where(ArkUser.is_active.is_(True),
        ArkUser.deleted_at.is_(None)).order_by(ArkUser.real_name, ArkUser.id)).all()
    return [{'id': str(row.id), 'name': row.real_name or str(row.id)} for row in rows]


def approved_contact(principal):
    # Only call after customer_principal has checked current binding and active owner.
    policy = SitePolicy.model_validate(principal.site.policy_json)
    return next((row for row in policy.sales_contacts
                 if row.user_id == str(principal.access.sales_user_id) and row.approved), None)


def qr_source(contact, kind):
    if kind == "whatsapp":
        public_id = contact.whatsapp_qr
        href = contact.whatsapp_link or (f"https://wa.me/{contact.whatsapp[1:]}" if contact.whatsapp else None)
    else:
        public_id = contact.instagram_qr
        href = f"https://www.instagram.com/{contact.instagram}/" if contact.instagram else None
    version = public_id or ("g-" + sha256(href.encode("utf-8")).hexdigest()[:16] if href else None)
    return public_id, href, version


def _qr_url(contact, kind):
    _, _, version = qr_source(contact, kind)
    return f"/api/portal/v1/sales-contact/qr/{kind}?v={version}" if version else None


def contact_view(principal):
    contact = approved_contact(principal)
    if contact is None:
        return None
    return {"display_name": contact.display_name, "email": contact.email, "whatsapp": contact.whatsapp,
            "whatsapp_link": contact.whatsapp_link, "instagram": contact.instagram,
            "whatsapp_qr_url": _qr_url(contact, "whatsapp"), "instagram_qr_url": _qr_url(contact, "instagram")}
