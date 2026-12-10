from decimal import Decimal

import pytest
from sqlalchemy import select
from test_product_images import images, catalog, managed, portal_metadata, auth_context  # noqa: F401
from app.portal import family_service, family_catalog_service, image_service, auth_service
from app.portal.models import ProductFamily, CatalogGrant, AuditEvent, Site
from app.portal.schemas import CatalogImageInput
from app.portal.errors import PortalError


@pytest.fixture
def covered(images):
    ctx, item, asset, permission, token = images
    family = ProductFamily(site_id=ctx.site.id, code='weft', display_name='Weft', sale_unit=item.sale_unit,
        unit_weight_grams=Decimal('20'), min_qty=1, step_qty=1, out_of_stock_below=Decimal('0'),
        allowed_grades=['super'], sort_order=1, status='enabled', row_version=1)
    ctx.db.add(family); ctx.db.flush()
    item.family_id, item.grade = family.id, 'super'
    ctx.db.commit()
    return ctx, item, asset, permission, token, family


def bind(ctx, asset, family):
    result = family_service.bind_family_image(ctx.db, 1, family.code, family.row_version,
        CatalogImageInput(asset_id=str(asset.id), asset_reference=image_service.approved_reference(asset, None), reason='Approved cover'))
    ctx.db.commit()
    return result


def test_bind_remove_preserves_sku_and_quote_versions(covered, monkeypatch):
    ctx, item, asset, _, token, family = covered
    before = (item.row_version, item.image_asset_id, ctx.access.catalog_version)
    def forbidden(*args, **kwargs):
        pytest.fail('Cover changes must never invalidate SKU quotes')
    monkeypatch.setattr(family_service.catalog_admin_service, 'invalidate_items', forbidden)
    monkeypatch.setattr(image_service.catalog_admin_service, '_invalidate', forbidden)
    result = bind(ctx, asset, family)
    assert result['cover_image_asset_id'] == str(asset.id) and result['row_version'] == 2
    assert family_service.get_family(ctx.db, 1, family.code) == result
    assert result['item_counts']['super']['published'] == 1
    assert image_service.customer_family_image(ctx.db, token, family.code, 2).startswith(b'\xff\xd8')
    family_service.bind_family_image(ctx.db, 1, family.code, 2, CatalogImageInput(asset_id=None, reason='Remove'))
    ctx.db.commit()
    assert family.cover_image_asset_id is None and family.row_version == 3
    assert (item.row_version, item.image_asset_id, ctx.access.catalog_version) == before
    events = ctx.db.scalars(select(AuditEvent).where(AuditEvent.action == 'family.image_bound')).all()
    assert len(events) == 2 and events[-1].safe_diff_json['cover_image_asset_id'] is None


@pytest.mark.parametrize('change', ['grant', 'draft', 'grade', 'disabled', 'site', 'asset', 'preview', 'account', 'version'])
def test_cover_rechecks_authorized_visible_member_and_asset(covered, change):
    ctx, item, asset, permission, token, family = covered
    bind(ctx, asset, family)
    if change == 'grant': ctx.db.scalar(select(CatalogGrant).where(CatalogGrant.catalog_item_id == item.id)).status = 'disabled'
    if change == 'draft': item.status = 'draft'
    if change == 'grade': item.grade = 'ultra'
    if change == 'disabled': family.status = 'disabled'
    if change == 'site':
        other = Site(code='other', name='Other', status='enabled', allowed_origin='https://other.example')
        ctx.db.add(other); ctx.db.flush()
        family.site_id = other.id
    if change == 'asset': asset.current_version_id = 99
    if change == 'preview': permission.allow_preview = 0
    if change == 'account': ctx.account.status = 'disabled'
    if change == 'version': family.row_version += 1
    ctx.db.commit()
    with pytest.raises(PortalError): image_service.customer_family_image(ctx.db, token, family.code, 2)


def test_cover_rechecks_after_io(covered, monkeypatch):
    ctx, item, asset, _, token, family = covered
    bind(ctx, asset, family)
    original = image_service.render
    def revoke(ticket):
        assert not ctx.db.in_transaction()
        data = original(ticket)
        ctx.db.scalar(select(CatalogGrant).where(CatalogGrant.catalog_item_id == item.id)).status = 'disabled'
        ctx.db.commit()
        return data
    monkeypatch.setattr(image_service, 'render', revoke)
    with pytest.raises(PortalError): image_service.customer_family_image(ctx.db, token, family.code, 2)


def test_cover_fallback_contract_and_stale_approval(covered):
    ctx, item, asset, _, token, family = covered
    principal, _ = auth_service.authenticate(ctx.db, token)
    item.image_asset_id = image_service.approved_reference(asset, None); ctx.db.commit()
    original = family_catalog_service.list_families(ctx.db, principal)['items'][0]
    assert 'fallback_image_url' not in original
    bind(ctx, asset, family)
    row = family_catalog_service.list_families(ctx.db, principal)['items'][0]
    assert row['image_url'] == '/api/portal/v1/catalog/families/weft/image?version=2'
    assert row['fallback_image_url'] == original['image_url']
    stale = image_service.approved_reference(asset, None)
    asset.current_version_id = 100; ctx.db.commit()
    with pytest.raises(PortalError) as error:
        family_service.bind_family_image(ctx.db, 1, family.code, 2,
            CatalogImageInput(asset_id=str(asset.id), asset_reference=stale, reason='Stale preview'))
    assert error.value.code == 'IMAGE_CHANGED'
    with pytest.raises(PortalError) as error:
        family_service.bind_family_image(ctx.db, 1, family.code, 1, CatalogImageInput(asset_id=None, reason='Stale row'))
    assert error.value.code == 'VERSION_CONFLICT'


def test_cover_binding_requires_asset_permission_even_for_removal(covered, monkeypatch):
    ctx, _, _, _, _, family = covered
    original = family_service.admin.employee_principal
    def restricted(db, actor, permission):
        if permission == 'asset:admin': raise PortalError('ACTION_FORBIDDEN', 'Denied', 403)
        return original(db, actor, permission)
    monkeypatch.setattr(family_service.admin, 'employee_principal', restricted)
    with pytest.raises(PortalError) as error:
        family_service.bind_family_image(ctx.db, 1, family.code, 1, CatalogImageInput(asset_id=None, reason='Remove'))
    assert error.value.status == 403


def test_customer_cover_http_authentication_no_cache_and_revocation(covered, monkeypatch):
    import asyncio
    import httpx
    from fastapi import FastAPI
    from app.core.database import get_db
    from app.portal import router as customer_http
    ctx, item, asset, permission, token, family = covered
    bind(ctx, asset, family)
    ctx.settings.PORTAL_TRUSTED_PROXY_IPS = ['127.0.0.1']
    monkeypatch.setattr(customer_http, 'get_settings', lambda: ctx.settings)
    app = FastAPI(); app.include_router(customer_http.router, prefix='/api/portal/v1')
    app.dependency_overrides[get_db] = lambda: ctx.db
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ctx.settings.PORTAL_ORIGIN,
                headers={'X-Real-IP': '203.0.113.1'}) as client:
            path = '/api/portal/v1/catalog/families/weft/image?version=2'
            assert (await client.get(path)).status_code == 401
            client.cookies.set('__Host-portal_session', token)
            response = await client.get(path)
            assert response.status_code == 200 and response.headers['content-type'] == 'image/jpeg'
            assert response.headers['cache-control'] == 'no-store'
            permission.allow_preview = 0; ctx.db.commit()
            assert (await client.get(path)).status_code == 404
    asyncio.run(scenario())


def test_admin_cover_http_versioned_save_and_readback(covered):
    import asyncio
    import httpx
    from fastapi import FastAPI
    from app.auth.dependencies import get_current_user
    from app.core.database import get_db
    from app.portal.admin_router import router
    ctx, _, asset, _, _, family = covered
    app = FastAPI(); app.include_router(router, prefix='/api/portal/admin/v1')
    app.dependency_overrides[get_db] = lambda: ctx.db
    claims = {'sub': '1'}
    app.dependency_overrides[get_current_user] = lambda: claims
    async def scenario():
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
            path = '/api/portal/admin/v1/catalog-families/weft'
            body = {'asset_id': str(asset.id), 'asset_reference': image_service.approved_reference(asset, None), 'reason': 'Approve'}
            assert (await client.patch(path + '/image', json=body)).status_code == 428
            saved = await client.patch(path + '/image', json=body, headers={'If-Match': '"1"'})
            assert saved.status_code == 200
            assert (await client.get(path)).json()['data'] == saved.json()['data']
            assert (await client.patch(path + '/image', json=body, headers={'If-Match': '"1"'})).status_code == 409
            assert (await client.get(path.replace('weft', 'BAD!'))).status_code == 422
            claims['sub'] = '3'
            assert (await client.get(path)).status_code == 403
    asyncio.run(scenario())


def test_cover_migration_is_additive_and_preserves_existing_rows(monkeypatch):
    from importlib.util import module_from_spec, spec_from_file_location
    from pathlib import Path
    from io import StringIO
    from alembic.migration import MigrationContext
    from alembic.operations import Operations
    from sqlalchemy import create_engine, text
    path = Path(__file__).resolve().parents[2] / 'alembic/versions/298_portal_family_cover.py'
    spec = spec_from_file_location('family_cover_migration', path)
    module = module_from_spec(spec); spec.loader.exec_module(module)
    assert module.down_revision == '296_domestic_adjustment_vouchers'
    engine = create_engine('sqlite://')
    with engine.begin() as connection:
        connection.execute(text('CREATE TABLE ark_order_portal_product_families (id INTEGER PRIMARY KEY, row_version INTEGER)'))
        connection.execute(text('INSERT INTO ark_order_portal_product_families VALUES (1, 7)'))
        monkeypatch.setattr(module, 'op', Operations(MigrationContext.configure(connection)))
        module.upgrade()
        assert connection.execute(text('SELECT * FROM ark_order_portal_product_families')).one() == (1, 7, None)
    engine.dispose()
    output = StringIO()
    monkeypatch.setattr(module, 'op', Operations(MigrationContext.configure(dialect_name='mysql',
        opts={'as_sql': True, 'output_buffer': output})))
    module.upgrade()
    sql = output.getvalue()
    assert 'ADD COLUMN cover_image_asset_id VARCHAR(64)' in sql
    assert 'UPDATE' not in sql and 'DROP' not in sql and 'NOT NULL' not in sql
