"""Store private contact PNGs and render the current approved contact's QR codes."""
from hashlib import sha256
from io import BytesIO
import logging
from uuid import uuid4

from PIL import Image, ImageOps, UnidentifiedImageError
import qrcode
from sqlalchemy import select

from app.portal import admin_service as admin
from app.portal.auth_service import authenticate
from app.portal.contact_service import approved_contact, qr_source
from app.portal.errors import reject
from app.portal.models import AuditEvent, ContactImage


logger = logging.getLogger(__name__)
MAX_BYTES = 5 * 1024 * 1024
MAX_PIXELS = 16_000_000
MAX_EDGE = 640


def _reencode(stream):
    try:
        original = stream.read(MAX_BYTES + 1)
        if len(original) > MAX_BYTES:
            reject("IMAGE_TOO_LARGE", "二维码截图不能超过 5 MB。", 413)
        with Image.open(BytesIO(original), formats=("PNG", "JPEG", "WEBP")) as source:
            if source.width * source.height > MAX_PIXELS:
                raise ValueError("Contact image exceeds the pixel limit")
            image = ImageOps.exif_transpose(source)
            image.thumbnail((MAX_EDGE, MAX_EDGE))
            rgba = image.convert("RGBA")
            clean = Image.new("RGB", rgba.size, "white")
            clean.paste(rgba, mask=rgba.getchannel("A"))
            output = BytesIO()
            clean.save(output, format="PNG", optimize=True)
            return output.getvalue(), clean.width, clean.height
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError, ValueError) as error:
        message = f"Portal contact image rejected ({type(error).__name__})"
        logger.warning(message)
        print(message, flush=True)
        reject("IMAGE_INVALID", "请上传有效的 PNG / JPG / WEBP 截图，像素总数不能超过 1600 万。", 422)


def upload(db, actor_id, kind, stream):
    admin.begin(db, actor_id, "portal_site:admin")
    admin.site_for_admin(db)
    db.commit()

    content, width, height = _reencode(stream)
    changes = {"kind": kind, "byte_size": len(content), "width": width, "height": height,
               "sha256": sha256(content).hexdigest()}

    actor = admin.begin(db, actor_id, "portal_site:admin")
    site = admin.site_for_admin(db)
    public_id = str(uuid4())
    db.add(ContactImage(public_id=public_id, site_id=site.id, uploaded_by=actor["id"], content=content, **changes))
    db.add(AuditEvent(actor_type="employee", actor_id=actor["id"], object_type="site_contact_image",
        object_public_id=public_id, action="contact_image_uploaded", trace_id=str(uuid4()), safe_diff_json=changes))
    db.commit()
    return {"id": public_id, "kind": kind, "width": width, "height": height, "byte_size": len(content)}


def admin_image(db, actor_id, public_id):
    admin.begin(db, actor_id, "portal_site:admin")
    site = admin.site_for_admin(db)
    content = db.scalar(select(ContactImage.content).where(
        ContactImage.site_id == site.id, ContactImage.public_id == str(public_id)))
    db.commit()
    if content is None:
        reject("IMAGE_UNAVAILABLE", "二维码截图不存在。", 404)
    return content


def _generate_qr(href):
    qr = qrcode.QRCode(error_correction=qrcode.constants.ERROR_CORRECT_M, border=4)
    qr.add_data(href)
    output = BytesIO()
    qr.make_image().save(output, format="PNG")
    return output.getvalue()


def customer_qr(db, token, kind, version):
    principal, _ = authenticate(db, token)
    contact = approved_contact(principal)
    if contact is None:
        reject("IMAGE_UNAVAILABLE", "This contact image is not available.", 404)
    public_id, href, expected = qr_source(contact, kind)
    if version != expected:
        reject("IMAGE_UNAVAILABLE", "This contact image is not available.", 404)
    site_id = principal.site.id
    db.commit()

    if not public_id:
        return _generate_qr(href)
    content = db.scalar(select(ContactImage.content).where(ContactImage.site_id == site_id,
        ContactImage.kind == kind, ContactImage.public_id == public_id))
    db.commit()
    if content is None:
        reject("IMAGE_UNAVAILABLE", "This contact image is not available.", 404)
    return content
