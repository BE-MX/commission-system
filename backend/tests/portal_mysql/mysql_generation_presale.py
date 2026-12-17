"""Legacy OKKI presale fixtures. The supplier acknowledgement is synthetic."""
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import Column, MetaData, Table, select
from sqlalchemy.orm import Session

from app.core.time import beijing_today
from app.invoice import service, settlement_policy
from app.invoice.models import CustomerProfile, Invoice, InvoiceItem
from app.invoice.schemas import InvoiceCreate, InvoiceItemPayload
from app.invoice.settlement_models import Receivable, SettlementApplication, SettlementItem, ShipmentSettlement
from app.receipt import invoice_link
from app.receipt.models import Receipt, ReceiptIntent
from app.receipt.schemas import ReceiptDraft
from app.sales_return.models import SalesReturn


def create_presale(c, monkeypatch, *, product='81', surcharge='0', gross='108', charge='8',
                   purpose='presale_deposit', submit=True):
    settings=c.app.settings
    settings.PRESALE_SETTLEMENT_ENABLED=settings.PRESALE_DELIVERY_ENABLED=True
    settings.OKKI_PRESALE_WAREHOUSE_ID=17
    monkeypatch.setattr(settlement_policy,'get_settings',lambda:settings)
    metadata=MetaData()
    for model in (CustomerProfile,SettlementItem,ShipmentSettlement,SettlementApplication,Receivable,SalesReturn):
        Table(model.__tablename__,metadata,*(Column(col.name,col.type,primary_key=col.primary_key)
              for col in model.__table__.columns))
    metadata.create_all(c.ctx.engine)
    with Session(c.ctx.engine) as db:
        original=db.get(Invoice,c.invoice_id)
        db.delete(invoice_link.get_intent(db,original.id))
        item=db.scalar(select(InvoiceItem).where(InvoiceItem.invoice_id==original.id))
        draft=None
        if gross is not None:
            c.proofs['intent']=c.proofs['unbound']
            draft=ReceiptDraft(amount=gross,bank_charge=charge,purpose=purpose,collection_date=beijing_today(),
                               payment_type='T/T',attachment_ids=[c.proofs['intent']])
        body=InvoiceCreate(invoice_no='PRE-'+uuid4().hex,order_type='presale',transaction_route='legacy',
            customer_id=original.customer_id,customer_name=original.customer_name,invoice_date=beijing_today(),
            currency='USD',shipping_fee=0,internal_accessory=0,surcharge_amount=surcharge,
            okki_new_deal=0,okki_free_shipping=1,okki_first_return=0,receipt_draft=draft,
            items=[InvoiceItemPayload(product_id=item.product_id,sku_id=item.sku_id,
                product_name=item.product_name,product_display=item.product_display,
                net_weight_grams='20g',color='1',length='20',quantity=1,price_per_piece=product)])
        invoice=service.create_invoice(db,body,user_id=c.ctx.actor)
        c.invoice_id=invoice.id
        c.intent_invoices.add(invoice.id)
        assert invoice.transaction_mode=='legacy' and invoice.shipping_fee==0
        assert len(invoice.items)==1 and invoice.items[0].total_price==invoice.product_amount==Decimal(product)
        assert invoice.total_amount==Decimal(product)+Decimal(surcharge)
        assert not db.scalar(select(Receipt.id).where(Receipt.invoice_id==invoice.id))
        intent=invoice_link.get_intent(db,invoice.id)
        assert intent.status=='draft'
        if charge is None and gross is not None:
            # Only historical intents lack the actual charge. New drafts default to zero.
            intent.bank_charge=None
            db.flush()
        if submit:
            token=invoice_link.arm(db,invoice,c.ctx.actor)
            assert intent.status==('armed' if gross else 'draft')
            invoice.status=invoice.sync_status='synced'
            invoice.xiaoman_order_id=str(invoice.id+1000000)
            invoice.items[0].xiaoman_unique_id=str(invoice.items[0].id+2000000)
            invoice_link.mark_success(db,invoice,token)
            invoice_link.finish_attempt(db,invoice,token)
            assert intent.status==('ready' if gross else 'draft')
            assert bool(intent.eligible)==bool(gross)
        db.commit()
