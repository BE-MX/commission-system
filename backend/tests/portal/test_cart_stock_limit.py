from dataclasses import replace
from decimal import Decimal
from uuid import uuid4

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import func, select

from app.core.database import get_db
from app.portal import order_service, quote_service, reorder_service, router
from app.portal.errors import PortalError
from app.portal.models import OrderRequest, Quote
from app.portal.schemas import ReorderInput, SubmitInput
from test_quotes import auth_context, body, catalog, managed, portal_metadata, priced_catalog, quoting


@pytest.mark.asyncio
async def test_cart_checks_total_against_live_stock_without_creating_quote(quoting, monkeypatch):
    ctx = quoting
    item = ctx.items[0]
    item.conversion_factor = Decimal('1')
    item.safety_buffer = Decimal('0')
    ctx.db.commit()
    ctx.observations[item.public_id] = replace(ctx.observations[item.public_id], quantity=Decimal('35'))
    ctx.settings.PORTAL_TRUSTED_PROXY_IPS = ['127.0.0.1']
    monkeypatch.setattr(router, 'get_settings', lambda: ctx.settings)
    app = FastAPI()
    app.include_router(router.router, prefix='/api/portal/v1')
    app.dependency_overrides[get_db] = lambda: ctx.db

    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=ctx.settings.PORTAL_ORIGIN,
            headers={'X-Real-IP': '203.0.113.8', 'Origin': ctx.settings.PORTAL_ORIGIN, 'X-Portal-CSRF': ctx.session_csrf}) as client:
        client.cookies.set('__Host-portal_session', ctx.session_token)
        url = '/api/portal/v1/cart/validate-quantity'
        line = {'item_id': item.public_id, 'quantity': 35}
        response = await client.post(url, json=line)
        assert response.status_code == 200, response.text
        assert response.json()['data'] == {'max_order_qty': 35}
        response = await client.post(url, json={**line, 'quantity': 125})
        assert response.status_code == 409
        assert response.json()['data']['issues'] == [{'item_id': item.public_id, 'code': 'STOCK_CHANGED', 'max_order_qty': 35}]
        assert '35' in response.json()['message']
        response = await client.post(url, json={**line, 'item_id': str(uuid4())})
        assert response.status_code == 404
        assert response.json()['data']['issues'] == []
        response = await client.post('/api/portal/v1/quotes', json=body(ctx, items=[{**line, 'quantity': 125}]).model_dump(mode='json'))
        assert response.status_code == 409
        assert response.json()['data']['issues'][0]['max_order_qty'] == 35
        assert ctx.db.scalar(select(func.count()).select_from(Quote)) == 0

        response = await client.post(url, json=line, headers={'X-Portal-CSRF': 'invalid'})
        assert response.status_code == 403
        ctx.access.can_order = False
        ctx.db.commit()
        response = await client.post(url, json=line)
        assert response.status_code == 403


def test_submit_and_repeat_recheck_after_stock_drops(quoting):
    ctx = quoting
    first = ctx.items[0]
    first.conversion_factor = Decimal('1')
    first.safety_buffer = Decimal('0')
    ctx.db.commit()
    request = body(ctx, items=[{'item_id': first.public_id, 'quantity': 125}])

    def quote_for_submit():
        quote = quote_service.create(ctx.db, ctx.session_token, ctx.session_csrf, request)
        ctx.db.commit()
        return SubmitInput(quote_id=quote['quote_id'], quote_content_hash=quote['content_hash'],
                           customer_po=request.customer_po, remark=request.remark)

    historical = order_service.submit(ctx.db, ctx.session_token, ctx.session_csrf, uuid4(), quote_for_submit())
    ctx.db.commit()
    reviewed = quote_for_submit()
    ctx.observations[first.public_id] = replace(ctx.observations[first.public_id], quantity=Decimal('35'))
    with pytest.raises(PortalError) as submission_error:
        order_service.submit(ctx.db, ctx.session_token, ctx.session_csrf, uuid4(), reviewed)
    ctx.db.rollback()
    with pytest.raises(PortalError) as repeat_error:
        reorder_service.create_quote(ctx.db, ctx.session_token, ctx.session_csrf,
                                     historical['request_id'], ReorderInput())
    ctx.db.rollback()
    for error in (submission_error.value, repeat_error.value):
        assert error.code == 'STOCK_CHANGED'
        assert error.issues == [{'item_id': first.public_id, 'code': 'STOCK_CHANGED', 'max_order_qty': 35}]
    assert ctx.db.scalar(select(func.count()).select_from(OrderRequest)) == 1
    assert ctx.db.scalar(select(func.count()).select_from(Quote)) == 2
