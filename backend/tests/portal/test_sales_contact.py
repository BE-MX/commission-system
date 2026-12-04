from types import SimpleNamespace
import pytest
from pydantic import ValidationError
from test_site_service import configured, managed, portal_metadata, auth_context, settings_body
from app.portal import site_service, contact_service
from app.portal.schemas import SalesContact, SitePolicy, normalize_instagram, normalize_whatsapp
from app.portal.errors import PortalError


def profile(**values):
    return {'user_id': '1', 'display_name': 'April', 'email': 'april@example.com',
            'whatsapp': '+8613800000000', 'approved': True, **values}


def test_profile_is_explicit_current_owner_and_whitelisted(configured):
    ctx = configured
    principal = SimpleNamespace(site=ctx.site, access=ctx.access)
    assert contact_service.contact_view(principal) is None
    body = settings_body()
    body.policy.sales_contacts = [SalesContact(**profile()), SalesContact(**profile(user_id='2', approved=False))]
    result = site_service.update_settings(ctx.db, 1, 1, body); ctx.db.commit()
    assert result['contact_employee_options'][0]['id'] == '1'
    view = contact_service.contact_view(principal)
    assert view == {'display_name': 'April', 'email': 'april@example.com', 'whatsapp': '+8613800000000',
        'whatsapp_link': None, 'instagram': None, 'instagram_qr_url': None,
        'whatsapp_qr_url': '/api/portal/v1/sales-contact/qr/whatsapp?v=g-e910ddcbcbfa9c83'}
    # Changing the selected owner can never return the previous owner's profile.
    other = SimpleNamespace(site=ctx.site, access=SimpleNamespace(sales_user_id=2))
    assert contact_service.contact_view(other) is None
    version = ctx.site.policy_version
    body.policy.sales_contacts[0].approved = False
    site_service.update_settings(ctx.db, 1, 2, body); ctx.db.commit()
    assert contact_service.contact_view(principal) is None
    assert ctx.site.policy_version == version  # Contacts do not change accepted commercial terms.


def test_approved_contact_requires_active_employee(configured, portal_metadata):
    ctx = configured
    body = settings_body(); body.policy.sales_contacts = [SalesContact(**profile(user_id='999'))]
    with pytest.raises(PortalError) as caught: site_service.update_settings(ctx.db, 1, 1, body)
    assert caught.value.code == 'CONTACT_EMPLOYEE_UNAVAILABLE'
    assert ctx.site.row_version == 1
    user = portal_metadata.tables['ark_users']
    ctx.db.execute(user.update().where(user.c.id == 1).values(is_active=False)); ctx.db.commit()
    with pytest.raises(PortalError): contact_service.validate_contacts(ctx.db, ctx.site, [SalesContact(**profile())])


@pytest.mark.parametrize('values', [
    {'display_name': '<script>'}, {'display_name': 'April\nsecret'}, {'email': 'x@example.com?bcc=other@example.com'},
    {'email': 'x@example.com\r\nBcc:x@y.com'}, {'email': 'javascript:alert(1)'},
    {'whatsapp': 'javascript:alert(1)'}, {'whatsapp': '+00123'}, {'email': None, 'whatsapp': None},
])
def test_invalid_public_contact_is_rejected(values):
    with pytest.raises(ValidationError): SalesContact(**profile(**values))


def test_duplicate_owner_profiles_are_rejected():
    with pytest.raises(ValidationError): SitePolicy(sales_contacts=[profile(), profile()])


@pytest.mark.parametrize(('raw', 'expected'), [
    ('wa.me/8613800000000', ('+8613800000000', None)),
    ('api.whatsapp.com/send?phone=8613800000000&text=Hi&type=phone_number&app_absent=0',
     ('+8613800000000', 'https://wa.me/8613800000000?text=Hi')),
    ('https://api.whatsapp.com/SEND?phone=8613800000000', ('+8613800000000', None)),
    ('wa.me/message/AbC123xyz?src=qr', (None, 'https://wa.me/message/AbC123xyz')),
    ('http://www.wa.me/qr/AbC123xyz/?src=qr', (None, 'https://wa.me/qr/AbC123xyz')),
    ('wa.me/8613800000000?text=10% off', ('+8613800000000', 'https://wa.me/8613800000000?text=10%25%20off')),
])
def test_whatsapp_normalization(raw, expected):
    assert normalize_whatsapp(None, raw) == expected
    card = SalesContact(**profile(email=None, whatsapp=None, whatsapp_link=raw))
    assert (card.whatsapp, card.whatsapp_link) == expected


@pytest.mark.parametrize(('raw', 'expected'), [
    ('instagram.com/Shirley.X?igsh=tracking', 'shirley.x'),
    ('instagram.com/_u/abc', 'abc'),
    ('m.instagram.com/_U/abc/?src=anything', 'abc'),
    ('http://instagr.am/Shirley.X', 'shirley.x'),
    ('@Shirley.X', 'shirley.x'),
])
def test_instagram_normalization(raw, expected):
    assert normalize_instagram(raw) == expected
    assert SalesContact(**profile(email=None, whatsapp=None, instagram=raw)).instagram == expected


@pytest.mark.parametrize('values', [
    *({'whatsapp_link': link} for link in [
        'https://evil.example/wa.me/8613800000000', 'https://wa.me.evil.com/message/AbC123xyz',
        'https://user@wa.me/8613800000000', 'https://wa.me:8443/8613800000000',
        'https://wa.me:443/8613800000000', 'https://wa.me:/8613800000000',
        'https://wa.me\\evil.test/8613800000000', 'https://wa.me/\t8613800000000', 'javascript:alert(1)',
        'api.whatsapp.com/send/foo?phone=8613800000000', 'wa.me/other/../8613800000000',
        'wa.me/8613800000000?text=%0Ahello', 'wa.me/8613800000000?text=' + 'x' * 101,
        'wa.me/8613800000000?text=' + '好' * 31,
        'wa.me/441234567890?text=Hi',
    ]),
    *({'instagram': handle} for handle in [
        'instagram.com/p/xxx', 'instagram.com/share/', 'instagram.com/abc/p/123',
        '.abc', 'abc.', 'a..b', 'https://instagram.com:443/abc', 'https://instagram.com/x/../abc',
    ]),
    {'whatsapp': None, 'email': None, 'whatsapp_qr': '1f9fc8fc-0905-4d31-bfcc-927c689c0bf3'},
    {'instagram_qr': '1f9fc8fc-0905-4d31-bfcc-927c689c0bf3'},
    {'whatsapp_qr': 'not-a-uuid'},
])
def test_social_contact_rejects_invalid_values(values):
    with pytest.raises(ValidationError):
        SalesContact(**profile(**values))


@pytest.mark.parametrize('field', ['email', 'whatsapp', 'whatsapp_link', 'instagram', 'whatsapp_qr', 'instagram_qr'])
@pytest.mark.parametrize('value', [123, True])
def test_social_contact_fields_keep_strict_types(field, value):
    with pytest.raises(ValidationError):
        SalesContact(**profile(**{field: value}))


def test_sales_contact_import_builds_validation_schema():
    assert SalesContact.model_json_schema()['properties']['instagram']


@pytest.mark.parametrize('number', ['+8613800000000', None])
def test_customer_contact_http_session_and_revoked_approval(configured, monkeypatch, number):
    import asyncio
    import httpx
    from fastapi import FastAPI
    from test_auth_service import send_code, verify
    from app.core.database import get_db
    from app.portal import router as customer_http
    ctx = configured
    ctx.settings.PORTAL_TRUSTED_PROXY_IPS = ['127.0.0.1']
    monkeypatch.setattr(customer_http, 'get_settings', lambda: ctx.settings)
    old_profile = profile(whatsapp=number)
    body = settings_body()
    # Simulate persisted records predating all four fields, bypassing input serialization.
    ctx.site.policy_json = {**body.policy.model_dump(), 'sales_contacts': [old_profile]}
    ctx.db.commit()
    assert site_service.read_settings(ctx.db, 1)['policy']['sales_contacts'] == [{
        **old_profile, 'whatsapp_link': None, 'instagram': None, 'whatsapp_qr': None, 'instagram_qr': None}]
    body.policy = SitePolicy.model_validate(ctx.site.policy_json)
    saved = site_service.update_settings(ctx.db, 1, 1, body); ctx.db.commit()
    assert saved['policy']['sales_contacts'][0]['whatsapp'] == number
    challenge, code = send_code(ctx)
    _, _, token = verify(ctx, challenge, code)
    app = FastAPI(); app.include_router(customer_http.router, prefix='/api/portal/v1')
    app.dependency_overrides[get_db] = lambda: ctx.db
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ctx.settings.PORTAL_ORIGIN,
                headers={'X-Real-IP': '203.0.113.1'}) as client:
            path = '/api/portal/v1/sales-contact'
            assert (await client.get(path)).status_code == 401
            client.cookies.set('__Host-portal_session', token)
            response = await client.get(path, params={'user_id': '999'})
            assert response.status_code == 200 and response.headers['cache-control'] == 'no-store'
            contact = response.json()['data']['contact']
            assert contact['display_name'] == 'April'
            assert contact['email'] == old_profile['email'] and contact['whatsapp'] == number
            assert contact['instagram'] is contact['whatsapp_link'] is contact['instagram_qr_url'] is None
            if number:
                assert contact['whatsapp_qr_url'].startswith(path + '/qr/whatsapp?v=g-')
                image = await client.get(contact['whatsapp_qr_url'])
                assert image.status_code == 200 and image.headers['content-type'] == 'image/png'
            else:
                assert contact['whatsapp_qr_url'] is None
            assert 'user_id' not in response.text and 'contact_employee_options' not in response.text
            body.policy.sales_contacts[0].approved = False
            site_service.update_settings(ctx.db, 1, 2, body); ctx.db.commit()
            assert (await client.get(path)).json()['data']['contact'] is None
            ctx.account.status = 'disabled'; ctx.db.commit()
            assert (await client.get(path)).status_code == 401
    asyncio.run(scenario())
