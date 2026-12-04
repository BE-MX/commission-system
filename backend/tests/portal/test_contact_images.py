from datetime import datetime, timezone
from hashlib import sha256
from io import BytesIO
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
from PIL import Image
import pytest
import qrcode
from sqlalchemy import inspect, select

from app.auth.dependencies import get_current_user
from app.core import time as clock
from app.core.database import get_db
from app.portal import admin_router, contact_image_service as images, router, site_service
from app.portal.models import AuditEvent, ContactImage, Site
from app.portal.schemas import SalesContact
from test_auth_service import send_code, verify
from test_sales_contact import profile
from test_site_service import auth_context, configured, managed, portal_metadata, settings_body


PNG = b"\x89PNG\r\n\x1a\n"
ADMIN = "/api/portal/admin/v1/settings"
CUSTOMER = "/api/portal/v1/sales-contact"


def screenshot(format="PNG", orientation=None):
    qr = qrcode.make("https://wa.me/message/AbC123xyz").convert("RGB").resize((820, 700))
    options = {}
    if orientation:
        exif = qr.getexif()
        exif[274] = orientation
        options["exif"] = exif
    stream = BytesIO()
    qr.save(stream, format=format, **options)
    return stream.getvalue()


@pytest.fixture
def client(configured, monkeypatch):
    ctx = configured
    ctx.settings.PORTAL_TRUSTED_PROXY_IPS = ["127.0.0.1"]
    monkeypatch.setattr(router, "get_settings", lambda: ctx.settings)
    app = FastAPI()
    app.include_router(router.router, prefix="/api/portal/v1")
    app.include_router(admin_router.router, prefix="/api/portal/admin/v1")

    def database():
        try:
            yield ctx.db
        finally:
            ctx.db.rollback()

    app.dependency_overrides[get_db] = database
    app.dependency_overrides[get_current_user] = lambda: {"sub": "1"}
    return TestClient(app, base_url=ctx.settings.PORTAL_ORIGIN, client=("127.0.0.1", 3000),
                      headers={"X-Real-IP": "203.0.113.1"})


def post_image(client, content, kind="whatsapp"):
    return client.post(ADMIN + "/contact-images", data={"kind": kind},
                       files={"file": ("screenshot.png", content, "image/png")})


def save_contact(client, version=1, **values):
    body = settings_body().model_dump()
    body["policy"]["sales_contacts"] = [profile(**values)]
    return client.patch(ADMIN, headers={"If-Match": f'"{version}"'}, json=body)


@pytest.mark.parametrize(("format", "orientation", "size"), [
    ("PNG", None, (640, 546)), ("JPEG", None, (640, 546)), ("JPEG", 6, (546, 640)), ("WEBP", None, (640, 546)),
])
def test_upload_reencodes_and_audits_outside_lock(configured, client, monkeypatch, format, orientation, size):
    reencode = images._reencode

    def unlocked(stream):
        assert not configured.db.in_transaction()
        return reencode(stream)

    monkeypatch.setattr(images, "_reencode", unlocked)
    response = post_image(client, screenshot(format, orientation))
    assert response.status_code == 200, response.text
    data = response.json()["data"]
    assert set(data) == {"id", "kind", "width", "height", "byte_size"}
    assert (data["width"], data["height"]) == size
    preview = client.get(ADMIN + "/contact-images/" + data["id"])
    assert preview.status_code == 200 and preview.headers["content-type"] == "image/png"
    assert preview.content.startswith(PNG)
    with Image.open(BytesIO(preview.content)) as image:
        assert image.size == size and image.mode == "RGB" and not image.getexif()
    db = configured.db
    row = db.scalar(select(ContactImage))
    assert "content" in inspect(row).unloaded
    assert row.public_id == data["id"] and row.uploaded_by == 1 and row.site_id == configured.site.id
    audit = db.scalar(select(AuditEvent).where(AuditEvent.action == "contact_image_uploaded"))
    assert audit.object_type == "site_contact_image" and audit.object_public_id == data["id"]
    assert audit.safe_diff_json == {"kind": "whatsapp", "byte_size": len(preview.content),
        "width": size[0], "height": size[1], "sha256": sha256(preview.content).hexdigest()}
    assert configured.site.row_version == 1


@pytest.mark.parametrize(("size", "status", "code"), [
    (12, 422, "IMAGE_INVALID"),
    (images.MAX_BYTES + 1, 413, "IMAGE_TOO_LARGE"),
])
def test_upload_rejects_invalid_payloads(client, size, status, code):
    response = post_image(client, b"x" * size)
    assert response.status_code == status and response.json()["data"]["error_code"] == code


def test_upload_checks_pixels_before_transposition(client, monkeypatch):
    big = BytesIO()
    Image.new("1", (4001, 4000)).save(big, "PNG")

    def must_not_decode(source):
        pytest.fail("Image must be rejected before transposition")

    monkeypatch.setattr(images.ImageOps, "exif_transpose", must_not_decode)
    rejected = post_image(client, big.getvalue())
    assert rejected.status_code == 422 and rejected.json()["data"]["error_code"] == "IMAGE_INVALID"
    monkeypatch.setattr(Image, "MAX_IMAGE_PIXELS", 1)
    bomb = post_image(client, big.getvalue())
    assert bomb.status_code == 422 and bomb.json()["data"]["error_code"] == "IMAGE_INVALID"


def test_upload_initialization_access_and_body_types(configured, client):
    assert any(isinstance(route, admin_router.AdminUploadRoute) and route.path == ADMIN + "/contact-images"
               for route in client.app.routes)
    assert client.post(ADMIN + "/contact-images", json={"kind": "instagram"}).status_code == 415
    for method, path in [
        ("PATCH", ADMIN), ("POST", "/api/portal/admin/v1/customers"),
        ("PATCH", "/api/portal/admin/v1/accounts/" + str(uuid4())),
    ]:
        assert client.request(method, path, files={"file": ("fake.txt", b"ignored")}).status_code == 415
    assert save_contact(client, instagram=True).status_code == 422
    assert save_contact(client, whatsapp_link=100).status_code == 422
    client.app.dependency_overrides[get_current_user] = lambda: {"sub": "3"}
    assert post_image(client, b"must not be decoded").status_code == 403
    assert client.get(ADMIN + "/contact-images/" + str(uuid4())).status_code == 403
    client.app.dependency_overrides[get_current_user] = lambda: {"sub": "1"}
    configured.settings.PORTAL_SITE_CODE = "missing-site"
    assert post_image(client, b"must not be decoded").status_code == 503
    response = save_contact(client, 0, whatsapp_qr=str(uuid4()))
    assert response.status_code == 422 and response.json()["data"]["error_code"] == "CONTACT_IMAGE_UNAVAILABLE"


def test_upload_rechecks_permission_after_image_work(configured, client, monkeypatch):
    from app.portal.errors import reject

    reencode = images._reencode

    def revoke_while_decoding(stream):
        def revoked(db, actor_id, permission):
            reject("ACTION_FORBIDDEN", "Denied", 403)

        monkeypatch.setattr(images.admin, "employee_principal", revoked)
        return reencode(stream)

    monkeypatch.setattr(images, "_reencode", revoke_while_decoding)
    assert post_image(client, screenshot()).status_code == 403
    assert configured.db.scalar(select(ContactImage)) is None


def test_contact_rejects_missing_wrong_site_and_wrong_channel(configured, client):
    public_id = post_image(client, screenshot()).json()["data"]["id"]
    for values in [{"whatsapp_qr": str(uuid4())}, {"instagram": "april", "instagram_qr": public_id}]:
        result = save_contact(client, **values)
        assert result.status_code == 422 and result.json()["data"]["error_code"] == "CONTACT_IMAGE_UNAVAILABLE"
    ctx = configured
    ctx.db.add(Site(code="other-site", name="Other site", allowed_origin=ctx.settings.PORTAL_ORIGIN))
    ctx.db.commit()
    ctx.settings.PORTAL_SITE_CODE = "other-site"
    result = save_contact(client, whatsapp_qr=public_id)
    assert result.status_code == 422 and result.json()["data"]["error_code"] == "CONTACT_IMAGE_UNAVAILABLE"
    assert client.get(ADMIN + "/contact-images/" + public_id).status_code == 404


def test_contact_image_timestamp_is_beijing_and_immutable(configured, client, monkeypatch):
    class FrozenTime(datetime):
        @classmethod
        def now(cls, tz=None):
            instant = cls(2026, 12, 3, 16, 0, 1, tzinfo=timezone.utc)
            return instant.replace(tzinfo=None) if tz is None else instant.astimezone(tz)

    monkeypatch.setattr(clock, "datetime", FrozenTime)
    assert post_image(client, screenshot()).status_code == 200
    db = configured.db
    row = db.scalar(select(ContactImage))
    assert row.created_at == datetime(2026, 12, 4, 0, 0, 1)
    row.width = 2
    with pytest.raises(ValueError, match="immutable"):
        db.flush()
    db.rollback()
    db.delete(row)
    with pytest.raises(ValueError, match="retained"):
        db.flush()
    db.rollback()


def test_customer_qr_uses_current_approval_and_versions(configured, client, monkeypatch):
    uploaded = post_image(client, screenshot()).json()["data"]["id"]
    screenshot_bytes = client.get(ADMIN + "/contact-images/" + uploaded).content
    assert save_contact(client, whatsapp_qr=uploaded, instagram="instagram.com/_u/April").status_code == 200
    challenge, code = send_code(configured)
    _, _, token = verify(configured, challenge, code)
    client.cookies.set("__Host-portal_session", token)
    generate = images._generate_qr

    def generate_unlocked(href):
        assert not configured.db.in_transaction()
        assert href == "https://www.instagram.com/april/"
        return generate(href)

    monkeypatch.setattr(images, "_generate_qr", generate_unlocked)
    contact = client.get(CUSTOMER).json()["data"]["contact"]
    whatsapp_url, instagram_url = contact["whatsapp_qr_url"], contact["instagram_qr_url"]
    assert whatsapp_url.endswith(uploaded) and instagram_url.startswith(CUSTOMER + "/qr/instagram?v=g-")
    for path in (whatsapp_url, instagram_url):
        response = client.get(path)
        assert response.status_code == 200 and response.content.startswith(PNG)
        assert response.headers["content-type"] == "image/png"
        assert response.headers["cache-control"] == "private, no-store"
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["content-security-policy"] == "default-src 'none'"
    assert client.get(whatsapp_url).content == screenshot_bytes
    assert client.get(CUSTOMER + "/qr/instagram").status_code == 422
    assert client.get(CUSTOMER + "/qr/instagram?v=" + "a" * 65).status_code == 422
    assert client.get(CUSTOMER + "/qr/other?v=bad").status_code == 422
    assert client.get(CUSTOMER + "/qr/whatsapp?v=bad").json()["data"]["error_code"] == "IMAGE_UNAVAILABLE"

    replacement = post_image(client, screenshot()).json()["data"]["id"]
    assert save_contact(client, 2, whatsapp_qr=replacement, instagram="different").status_code == 200
    assert client.get(instagram_url).status_code == 404
    assert client.get(whatsapp_url).status_code == 404
    new_url = client.get(CUSTOMER).json()["data"]["contact"]["whatsapp_qr_url"]
    assert new_url.endswith(replacement)
    assert save_contact(client, 3, whatsapp_qr=replacement, approved=False).status_code == 200
    assert client.get(new_url).status_code == 404


def test_customer_qr_hides_unavailable_upload(configured, client):
    ctx = configured
    ctx.site.policy_json = {**settings_body().policy.model_dump(), "sales_contacts": [
        SalesContact(**profile(whatsapp_qr=str(uuid4()))).model_dump()]}
    ctx.db.commit()
    challenge, code = send_code(ctx)
    _, _, token = verify(ctx, challenge, code)
    client.cookies.set("__Host-portal_session", token)
    path = client.get(CUSTOMER).json()["data"]["contact"]["whatsapp_qr_url"]
    response = client.get(path)
    assert response.status_code == 404 and response.json()["data"]["error_code"] == "IMAGE_UNAVAILABLE"
