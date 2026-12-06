"""Customer-owned delivery and grant prices; never write the business mirror."""
from copy import deepcopy
from sqlalchemy import select
from app.invoice.models import CustomerProfile, Invoice
from app.portal import admin_service as admin
from app.portal.domain import require_version


def delivery_view(db, access, account=None):
    profile = db.get(CustomerProfile, access.okki_company_id, populate_existing=True)
    delivery = profile.delivery_json if profile else None
    if delivery is None and account is not None:
        delivery = account.delivery_json
    if delivery is None:
        row = db.execute(select(Invoice.contact_name, Invoice.contact_phone, Invoice.delivery_address).where(Invoice.customer_id == access.okki_company_id,
            Invoice.delivery_address.is_not(None), Invoice.delivery_address != "", Invoice.status != "deleted")
            .order_by(Invoice.created_at.desc(), Invoice.id.desc()).limit(1)).first()
        if row is not None:
            # Free-text history cannot reliably be split into city/country fields.
            delivery = dict(contact_name=row.contact_name or "", phone=row.contact_phone or "",
                address_line1=row.delivery_address, address_line2="", city="", region="", postal_code="", country_code="")
    return {"delivery": deepcopy(delivery), "row_version": profile.delivery_version if profile else 1}


def save_delivery(db, access, expected, delivery, *, actor_id=None):
    current = delivery_view(db, access)
    require_version(current["row_version"], expected)
    profile = db.get(CustomerProfile, access.okki_company_id, populate_existing=True)
    if profile is None:
        profile = CustomerProfile(customer_id=access.okki_company_id, delivery_version=1)
        db.add(profile)
    profile.delivery_json = delivery.model_dump()
    profile.delivery_version = current["row_version"] + 1
    profile.updated_by = actor_id
    db.flush()
    return delivery_view(db, access)


def get_delivery(db, actor_id, public_id):
    actor = admin.begin(db, actor_id, "portal_access:read")
    access = admin.scoped_access(db, public_id, actor)
    return delivery_view(db, access)


def update_delivery(db, actor_id, public_id, expected, body):
    actor = admin.begin(db, actor_id)
    access = admin.scoped_access(db, public_id, actor)
    result = save_delivery(db, access, expected, body.delivery, actor_id=actor_id)
    admin.audit(db, actor, access, access, "customer_delivery.updated", changes={"delivery_version": result["row_version"]})
    return result
