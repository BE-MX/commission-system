"""A second invoice completes while another employee's historical read is stalled."""
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import httpx
from sqlalchemy.orm import Session

from app.invoice import linked_outbound_service, okki_client, order_sync_queue, service
from app.invoice.schemas import InvoiceCreate
from mysql_current_fixture import current_queue_schema  # noqa: F401
from test_mysql_linked_execution import prepared, request


def test_new_order_finishes_before_old_history_returns(editor, monkeypatch, tmp_path):
    old = prepared(editor, monkeypatch, tmp_path)
    name = f'ORDINARY-WHILE-HISTORY-{editor.invoice_id}'
    fields = {key: value for key, value in editor.body.items() if key in InvoiceCreate.model_fields
              and key not in service._SOURCE_FIELDS}
    fields.update(invoice_no=name, source_type='manual', sales_user_id=None,
                  items=[{**item, 'id': None} for item in fields['items']])
    with Session(editor.ctx.engine) as db:
        second_id = service.create_invoice(db, InvoiceCreate(**fields), user_id=editor.ctx.actor).id
        db.commit()

    reading, resume = Event(), Event()
    summarize = linked_outbound_service.summarize
    def slow_history(*args, **kwargs):
        reading.set()
        assert resume.wait(30)
        return summarize(*args, **kwargs)
    monkeypatch.setattr(linked_outbound_service, 'summarize', slow_history)
    ordinary_posts = []
    def provider(url, *, headers, json, timeout):
        if json['name'] != name:
            return old.post(url, headers=headers, json=json, timeout=timeout)
        ordinary_posts.append(json['name'])
        data = {**old.accepted(json), 'order_id': str(980000 + second_id)}
        return httpx.Response(200, json={'code': 200, 'data': data})
    monkeypatch.setattr(okki_client.httpx, 'post', provider)
    actor = {'sub': str(editor.ctx.actor)}
    with ThreadPoolExecutor(max_workers=1) as pool:
        original = pool.submit(request, old)
        try:
            assert reading.wait(15)
            with Session(editor.ctx.engine) as db:
                queued = order_sync_queue.accept(db, second_id, actor)
                assert queued['status'] == 'pending'
                result = order_sync_queue.execute(db, queued['id'])
                assert result['status'] == 'done', result
                assert order_sync_queue.accept(db, second_id, actor)['id'] == queued['id']
            assert ordinary_posts == [name] and not original.done()
        finally:
            resume.set()
        response = original.result(timeout=20)
    assert response.status_code == 200, response.text
    assert len(old.posts) == 1
