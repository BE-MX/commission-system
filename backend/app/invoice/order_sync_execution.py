"""Current authorized ordinary order claims, lock-free POST and original facts."""
import logging
import json
from copy import deepcopy
from datetime import datetime, timedelta
from decimal import Decimal
from time import sleep
from types import SimpleNamespace
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select, or_
from sqlalchemy.exc import SQLAlchemyError

from app.core.time import beijing_now
from app.invoice import edit_authority, linked_sync_service as linked, okki_client, legacy_sending
from app.invoice import order_push_facts as facts, product_service, service, uncertain_recovery, xiaoman_service, outbound_task_service
from app.invoice.lifecycle_guard import ensure_mutable
from app.invoice.models import OkkiOutboundTask, InvoiceLinkedSync
from app.portal.authority import lock_authority, sync_lock_step
from app.portal.errors import PortalError
from app.receipt import invoice_link, remote
from app.receipt.models import Receipt, ReceiptIntent, ReceiptAttachment
from app.semifinished import invoice_service as inventory
from app.semifinished.models import InvoiceAllocation

logger=logging.getLogger(__name__)


def unavailable():
    logger.warning("Order push evidence requires recovery")
    print("[invoice-push] evidence requires recovery", flush=True)
    raise HTTPException(503,"原推单记录暂不可核对，请读取原任务，禁止重复推送") from None


def rows(db,model,invoice_id):
    return db.scalars(select(model).where(model.invoice_id==invoice_id).order_by(model.id)
                      .with_for_update().execution_options(populate_existing=True)).all()


def state(row):
    return tuple(deepcopy(getattr(row,c.name)) for c in row.__table__.columns
                 if c.name not in {"created_at","updated_at"})


def capture(db,invoice,payload):
    dependencies=tuple(tuple(state(row) for row in rows(db,model,invoice.id))
                       for model in (Receipt,ReceiptIntent,InvoiceAllocation,OkkiOutboundTask))
    if invoice.linked_sync_id:
        dependencies += (tuple(state(row) for row in rows(db,InvoiceLinkedSync,invoice.id)),)
    proof_ids={identity for row in rows(db,ReceiptIntent,invoice.id) for identity in (row.attachment_ids or [])}
    proofs=db.scalars(select(ReceiptAttachment).where(or_(ReceiptAttachment.invoice_id==invoice.id,
                      ReceiptAttachment.id.in_(proof_ids))).order_by(ReceiptAttachment.id)
                      .with_for_update().execution_options(populate_existing=True)).all()
    return (state(invoice),tuple(state(item) for item in invoice.items),deepcopy(payload),dependencies,
            tuple(state(proof) for proof in proofs))


def require_valid(issues):
    if issues:
        reasons = list(dict.fromkeys(str(issue.get("message") or issue.get("field") or "未知校验项") for issue in issues))
        raise HTTPException(409, "订单同步校验未通过：" + "；".join(reasons))


def prepare(db,invoice_id,user,linked_id=None,linked_token=None,queue_id=None,queue_token=None):
    with sync_lock_step(db, invoice_id, "order_prepare"):
        invoice,actor=edit_authority.prepare_recovery(db,invoice_id,user,"invoice:sync",allow_portal_delegate=True)
    from app.invoice import order_sync_queue
    order_sync_queue.validate_execution(db,invoice,queue_id,queue_token)
    linked.ensure_idle(invoice,linked_id);ensure_mutable(db,invoice)
    if linked_id:linked.ensure_running(db,invoice,linked_id,linked_token)
    if facts.unresolved(db,invoice):raise HTTPException(409,"原推单存在未核对执行记录，请先恢复原任务")
    require_valid(service.validate_invoice(invoice))
    for item in invoice.items:
        if item.xiaoman_unique_id is not None:
            uncertain_recovery._canonical_uid(item.xiaoman_unique_id)
    removed = json.loads(invoice.xiaoman_removed_lines or "[]")
    if not isinstance(removed, list) or any(not isinstance(row, dict) for row in removed):
        raise ValueError("Invalid removed line identity snapshot")
    removed_ids = [uncertain_recovery._canonical_uid(row.get("unique_id")) for row in removed]
    if len(removed_ids) != len(set(removed_ids)):
        raise ValueError("Duplicate removed line identity")
    # Local projection reconciliation; no external I/O or preparatory invoice claim.
    try:
        with db.begin_nested():product_service.reconcile_custom_products(db)
    except (ValueError,TypeError):
        logger.warning("Local product reconciliation unavailable; existing generic mapping retained")
        print("[invoice-push] local product reconciliation unavailable", flush=True)
    payload,_,issues=xiaoman_service.build_push_payload(db,invoice)
    require_valid(issues)
    identifiers=[row["unique_id"] for row in payload["product_list"] if row.get("unique_id")]
    if len(identifiers)!=len(set(identifiers)):
        raise HTTPException(409,"原推单明细身份重复，请先核对")
    authority = legacy_sending.authorize(db, invoice)
    expected=(capture(db,invoice,payload), authority.epoch)
    db.commit()
    return expected,deepcopy(payload)


def token(db,force=False):
    try:
        value=okki_client.ensure_access_token(db,force=force)
        db.commit()  # Only provider credential cache; no authority, invoice or stock locks.
        return value
    except (ValueError,okki_client.OkkiApiError,SQLAlchemyError):
        unavailable()
    finally:
        db.rollback();db.expire_all()


def claim(db,invoice_id,user,expected,payload,linked_id=None,linked_token=None,queue_id=None,queue_token=None):
    with sync_lock_step(db, invoice_id, "order_claim"):
        invoice,actor=edit_authority.prepare_recovery(db,invoice_id,user,"invoice:sync",allow_portal_delegate=True)
    from app.invoice import order_sync_queue
    order_sync_queue.validate_execution(db,invoice,queue_id,queue_token)
    linked.ensure_idle(invoice,linked_id);ensure_mutable(db,invoice)
    if linked_id:linked.ensure_running(db,invoice,linked_id,linked_token)
    authority = legacy_sending.authorize(db, invoice, expected[1], confirm=True)
    current_payload,_,issues=xiaoman_service.build_push_payload(db,invoice)
    if issues or capture(db,invoice,current_payload)!=expected[0] or facts.unresolved(db,invoice):
        raise HTTPException(409,"取证期间发票、映射或本地执行资料已变化")
    issue=xiaoman_service._screenshot_sync_issue(db,invoice)
    if issue:  # Keep the concrete reason so the user knows what to check next.
        reason=str(issue.get("message") or "").strip()
        raise HTTPException(409,f"截图订单身份查重未通过：{reason}" if reason else "截图订单身份查重未通过")
    order_only_delegate = edit_authority.portal_delegate_only(invoice, actor)
    if not order_only_delegate and not invoice.xiaoman_order_id and invoice.order_type!='presale' and xiaoman_service.get_settings().OKKI_OUTBOUND_AUTO_ENABLED:
        # Persist original fulfillment intent even if the process dies after
        # the provider accepts; a partial response must never lose enrollment.
        invoice.outbound_auto_requested=1
    receipt_token=None if order_only_delegate else invoice_link.arm(db,invoice,int(actor["id"]))
    operation_key=inventory.prepare_invoice_sync(db,invoice,int(actor["id"]),commit=False)
    inventory.ensure_pending_matches_invoice(db,invoice,operation_key)
    invoice.sync_status=invoice.status="sync_uncertain"
    invoice.sync_attempt={"token":uuid4().hex,"attempt_key":str(uuid4()),"authority_epoch":authority.epoch,
                          "lease_until":(beijing_now()+timedelta(minutes=5)).isoformat()}
    db.flush()
    binding=capture(db,invoice,current_payload)
    attempt=facts.start(db,invoice,int(actor["id"]),binding,payload,operation_key,receipt_token,
                        order_only_delegate=order_only_delegate)
    order_sync_queue.bind_attempt(db,invoice,queue_id,queue_token,attempt.key)
    ticket = legacy_sending.start(db, invoice, f'legacy:order:{attempt.invoice_id}:{attempt.key}:1', 'order_push', payload,
        {'actor_id': attempt.actor_id, 'task_key': attempt.key, 'binding_hash': facts.digest(attempt.binding), 'inventory_operation_key': operation_key, 'command_input': attempt.data['command_input']}, authority.epoch)
    try:db.commit()
    except SQLAlchemyError:
        db.rollback();unavailable()
    return attempt, ticket


def owns(db,invoice,attempt):
    current=invoice.sync_attempt or {}
    if (current.get("token")!=attempt.token or current.get("attempt_key")!=attempt.key
            or not current.get("lease_until") or datetime.fromisoformat(current["lease_until"])<=beijing_now()
            or invoice.status in {"cancel_pending","cancelled"}):
        return False
    if invoice.linked_sync_id:
        task=db.get(InvoiceLinkedSync,invoice.linked_sync_id)
        if not task or task.status!="running" or not task.lease_until or task.lease_until<=beijing_now():return False
    payload,_,issues=xiaoman_service.build_push_payload(db,invoice)
    return not issues and capture(db,invoice,payload)==attempt.binding


def authorize_retry(db,attempt,user):
    with sync_lock_step(db, attempt.invoice_id, "order_authorize_retry"):
        invoice,actor=edit_authority.prepare_recovery(db,attempt.invoice_id,user,"invoice:sync",allow_portal_delegate=True)
    facts.validate(db,attempt)
    if not owns(db,invoice,attempt):raise HTTPException(409,"原执行权或完整绑定已变化，停止重发")
    ticket = legacy_sending.start(db, invoice, f'legacy:order:{attempt.invoice_id}:{attempt.key}:2', 'order_push', attempt.payload,
        {'actor_id': attempt.actor_id, 'task_key': attempt.key, 'binding_hash': facts.digest(attempt.binding), 'inventory_operation_key': attempt.inventory_key, 'command_input': attempt.data['command_input']}, attempt.data['authority_epoch'])
    db.commit()
    return ticket


def send(api_token,attempt,round_number,*,db,ticket):
    try:
        result=legacy_sending.invoke(db,ticket,"/v1/invoices/order/push",api_token,deepcopy(attempt.payload),context="订单推送")
        if result is None:return facts.observation(attempt,round_number,"auth_rejected"),None
        if not isinstance(result,dict):return facts.observation(attempt,round_number,"unknown"),None
        try:
            reference=uncertain_recovery._canonical_uid(result.get("order_id"))
            original=attempt.data["original_order_id"]
            if original and reference!=str(original):raise ValueError("Wrong original order identity")
        except ValueError:return facts.observation(attempt,round_number,"unknown",response=result),None
        return facts.observation(attempt,round_number,"accepted",reference,result),deepcopy(result)
    except okki_client.OkkiOutcomeUncertainError:
        return facts.observation(attempt,round_number,"unknown"),None
    except okki_client.OkkiApiError:
        return facts.observation(attempt,round_number,"rejected"),None
    except Exception:
        logger.warning("Order push result unavailable")
        print("[invoice-push] result unavailable", flush=True)
        return facts.observation(attempt,round_number,"unknown"),None


def verified_response(attempt,data):
    response_rows=data.get("product_list")
    if not isinstance(response_rows,list) or any(not isinstance(row,dict) for row in response_rows):
        raise ValueError("Missing response product identities")
    normalized=[{**row,"unique_id":uncertain_recovery._canonical_uid(row.get("unique_id"))} for row in response_rows]
    if len({row["unique_id"] for row in normalized})!=len(normalized):raise ValueError("Duplicate product identity")
    sent=[row for row in attempt.payload["product_list"] if not row.get("remove")]
    if sorted((str(r.get("product_id")),str(r.get("sku_id"))) for r in normalized)!=sorted((str(r["product_id"]),str(r["sku_id"])) for r in sent):
        raise ValueError("Unverified response products")
    by_id={row["unique_id"]:row for row in normalized}
    if any(row.get("unique_id") and (str(row["unique_id"]) not in by_id
           or (str(row["product_id"]),str(row["sku_id"])) !=
              (str(by_id[str(row["unique_id"])].get("product_id")),str(by_id[str(row["unique_id"])].get("sku_id")))) for row in sent):
        raise ValueError("Reassigned original product identity")
    return normalized


def repeated_products(attempt):
    pairs=[(str(row['product_id']),str(row['sku_id'])) for row in attempt.payload['product_list']
           if not row.get('remove')]
    return len(pairs)!=len(set(pairs))


def check_original_order(db, api_token, payload, *, retry=False):
    reference = payload.get("order_id")
    if not reference:
        return api_token, None
    reference = str(reference)
    context = "更新前原单核对"
    try:
        api_token, data = fetch_order_detail(db, api_token, reference, context=context)
        if data is None:
            raise okki_client.OkkiApiError("订单详情鉴权失败")
        remote.verify_order_identity(data, reference, payload["company_id"], payload["currency"])
        addition = remote.original_addition(data)
    except okki_client.OkkiApiError:
        raise HTTPException(409, "暂时无法读取小满原单的附加费和汇率，本次更新已停止，请核对小满原单") from None
    except remote.OrderAmountMismatch as error:
        return api_token, {"ok": False, "category": linked.INVALID_ORIGINAL_ADDITION, "message": str(error)}
    except remote.OrderReadbackMismatch as error:
        raise HTTPException(409, str(error)) from None
    if addition < 0:
        return api_token, {"ok": False, "category": linked.NEGATIVE_ORIGINAL_ADDITION,
                           "message": f"小满原单附加费为 {addition}（低于 0），方舟不会自动覆盖，请人工核对后处理"}
    try:
        if retry:
            remote.verify_order_exchange_rates(data, payload, stage="重试前原单")
        else:
            payload.update(remote.order_exchange_rates(data, stage="原单"))
    except remote.OrderExchangeRateMismatch as error:
        return api_token, {"ok": False, "category": linked.INVALID_ORIGINAL_EXCHANGE_RATE, "message": str(error)}
    return api_token, None


def read_accepted_order(db, api_token, attempt, observation, post_data, *, commercial):
    """Verify the accepted target outside locks before applying local results."""
    reference = observation["provider_reference"]
    try:
        _, data = fetch_order_detail(db, api_token, reference, context="已受理订单金额核对")
        if data is None:
            return None, {"category": "readback_unavailable",
                          "message": "小满已受理，订单详情鉴权失败，请联系管理员检查小满接口权限"}
        payload = attempt.payload
        remote.verify_order_identity(data, reference, payload["company_id"], payload["currency"])
        sent = [row for row in payload["product_list"] if not row.get("remove")]
        costs = payload.get("cost_list", [])
        if any(row.get("percent_type") != 0 for row in costs):
            raise ValueError("Unsupported original additional cost basis")
        addition = sum((Decimal(str(row["cost"])) for row in costs), Decimal(0))
        if attempt.data.get("action") == "update":
            contract = attempt.data["command_input"]["contract"]
            total = remote.money(contract["total_amount"]) - remote.money(contract["surcharge_amount"] or 0)
        else:
            total = sum((Decimal(str(row["cost_amount"])) for row in sent), addition)
        discrepancies = []
        try:
            remote.verify_order_amounts(data, total, addition=addition if "addition_cost_amount" in payload else None)
        except remote.OrderAmountMismatch as error:
            discrepancies.append(error)
        try:
            remote.verify_order_exchange_rates(data, payload)
        except remote.OrderExchangeRateMismatch as error:
            discrepancies.append(error)
        if discrepancies:
            return None, {"category": discrepancies[0].category, "message": "。".join(map(str, discrepancies))}
        if commercial:
            verify_accepted_products(attempt, data, sent)
        return (data if commercial else post_data), None
    except okki_client.OkkiApiError:
        return None, {"category": "readback_unavailable",
                      "message": "小满已受理，暂时无法读取订单详情，请管理员核对小满原单"}
    except remote.OrderReadbackMismatch as error:
        return None, {"category": error.category, "message": str(error)}
    except (ValueError, KeyError, TypeError, ArithmeticError):
        logger.warning("Accepted order evidence requires manual review")
        print("[invoice-push] accepted order evidence requires manual review", flush=True)
        return None, {"category": "readback_needs_review",
                      "message": "小满已受理，订单明细或金额资料无法核对，请管理员检查小满原单"}


def fetch_order_detail(db, api_token, reference, *, context):
    delays = iter((0.25, 0.5))
    refreshed = False
    while True:
        try:
            data = okki_client._get_json("/v1/invoices/order/info", api_token,
                                         context=context, params={"order_id": reference})
        except okki_client.OkkiReadTemporaryError:
            delay = next(delays, None)
            if delay is None:
                raise
            sleep(delay)
            continue
        if data is not None or refreshed:
            return api_token, data
        try:
            api_token = token(db, force=True)
        except HTTPException as error:
            raise okki_client.OkkiApiError("订单详情鉴权刷新失败") from error
        refreshed = True


def verify_accepted_products(attempt, data, sent):
    if data.get("name") != attempt.payload["name"]:
        raise ValueError("Accepted order name differs from original request")
    actual = verified_response(attempt, data)

    def signature(row):
        return str(row["product_id"]), str(row["sku_id"]), *xiaoman_service._commercial_signature(row)

    if sorted(map(signature, sent)) != sorted(map(signature, actual)):
        raise ValueError("Accepted order commercial evidence differs from original request")
    by_id = {row["unique_id"]: row for row in actual}
    if any(row.get("unique_id") and signature(row) != signature(by_id[str(row["unique_id"])]) for row in sent):
        raise ValueError("Accepted order reassigned an anchored commercial line")


def apply(db,invoice,attempt,observation,data,*,readback_failure=None,preflight_block=None):
    result_class=observation["result_class"]
    result={"ok":False,"message":"原订单推送结果待核对，禁止自动重发","issues":[],
            "xiaoman_order_id":invoice.xiaoman_order_id}
    if result_class=="accepted":
        invoice.xiaoman_order_id=observation["provider_reference"]
        # A successful send log records provider acceptance, even when readback or local finalization fails.
        xiaoman_service._write_sync_log(db,invoice,action=attempt.data["action"],success=True,
            payload={xiaoman_service.FIELD_NEW_DEAL: attempt.payload.get(xiaoman_service.FIELD_NEW_DEAL)},
            response={"order_id":invoice.xiaoman_order_id,"attempt_reference":attempt.key},
            error=None,
            operator_id=attempt.actor_id,inventory_operation_key=attempt.inventory_key)
        if readback_failure:
            result.update(readback_failure, okki_accepted=True, inventory_pending=bool(attempt.inventory_key),
                          xiaoman_order_id=invoice.xiaoman_order_id)
            invoice.sync_error=result["message"]
            invoice_link.finish_attempt(db,invoice,attempt.receipt_token)
            return result
        try:
            validated=verified_response(attempt,data)
            _,binding,issues,_=xiaoman_service._build_product_rows(
                db,invoice,xiaoman_service.get_settings_row(db),editing=True,reconciling=True)
            if issues or xiaoman_service._assign_unique_ids(invoice,binding,validated):raise ValueError("Incomplete local assignment")
            with db.begin_nested():inventory.finalize_invoice_sync(db,invoice.id,attempt.inventory_key,attempt.actor_id)
        except (ValueError,RuntimeError,SQLAlchemyError) as error:
            logger.warning('Accepted order local finalization requires recovery (%s)', type(error).__name__)
            print(f'[invoice-push] accepted order finalization requires recovery ({type(error).__name__})', flush=True)
            result.update(okki_accepted=True,inventory_pending=bool(attempt.inventory_key),
                          xiaoman_order_id=invoice.xiaoman_order_id)
            invoice.sync_error=result["message"]
            invoice_link.finish_attempt(db,invoice,attempt.receipt_token)
            return result
        invoice.sync_status=invoice.status="synced";invoice.synced_at=beijing_now();invoice.sync_error=None
        from app.invoice.presale_order_revision import record_synced
        record_synced(invoice)
        invoice.sync_attempt=None
        sent_removals=[row for row in attempt.payload["product_list"] if row.get("remove")]
        if sent_removals:invoice.xiaoman_removed_lines=None
        outbound_enabled=xiaoman_service.get_settings().OKKI_OUTBOUND_AUTO_ENABLED and not attempt.data.get("order_only_delegate")
        if attempt.data["action"]=="create" and outbound_enabled:
            invoice.outbound_auto_requested=int(invoice.order_type!="presale")
        # A partial first acceptance is retried as an update. Complete its
        # existing enrollment after full verification, without resetting tasks.
        try:
            # A queue failure cannot erase a verified supplier order or mutate
            # an existing task partway. Its enrollment survives for recovery.
            with db.begin_nested():
                if invoice.outbound_auto_requested and outbound_enabled:
                    outbound_task_service.enqueue_outbound_task(db,invoice)
                if attempt.data["action"]=="update" and not attempt.data.get("order_only_delegate"):
                    outbound_task_service.requeue_waiting_stock_after_invoice_sync(db,invoice)
        except (ValueError,RuntimeError,SQLAlchemyError) as error:
            logger.warning('Synced order outbound enrollment requires recovery (%s)', type(error).__name__)
            print(f'[invoice-push] outbound enrollment requires recovery ({type(error).__name__})', flush=True)
            result.update(outbound_pending=True,outbound_message='订单已同步；出库任务登记待恢复，请核对后续出库')
        result.update(ok=True,message="已同步到小满",xiaoman_order_id=invoice.xiaoman_order_id)
        if not attempt.data.get("order_only_delegate"):
            result.update(invoice_link.mark_success(db,invoice,attempt.receipt_token))
    elif result_class in {"rejected","auth_rejected"}:
        with db.begin_nested():inventory.release_invoice_sync(db,invoice.id,attempt.inventory_key,attempt.actor_id)
        invoice.sync_status=invoice.status="sync_failed";invoice.sync_attempt=None
        if preflight_block:
            result.update(preflight_block)
        else:
            result["message"]="小满明确拒绝原推单，请核对后重试"
        invoice.sync_error=result["message"]
        if not attempt.data.get("order_only_delegate"):
            invoice_link.release_rejected(db,invoice,attempt.receipt_token)
        xiaoman_service._write_sync_log(db,invoice,action=attempt.data["action"],success=False,payload=None,
            response=None,error=invoice.sync_error,operator_id=attempt.actor_id,inventory_operation_key=attempt.inventory_key)
    else:
        invoice.sync_error=result["message"]
        result["inventory_pending"]=bool(attempt.inventory_key)
        xiaoman_service._write_sync_log(db,invoice,action=attempt.data["action"],success=False,
            payload=None,response=None,error=invoice.sync_error,operator_id=attempt.actor_id,
            inventory_operation_key=attempt.inventory_key)
    invoice_link.finish_attempt(db,invoice,attempt.receipt_token)
    return result


def record_original(db,attempt,observations):
    for retry in range(3):
        db.rollback();db.expire_all()
        try:
            with sync_lock_step(db, attempt.invoice_id, "order_record_original"):
                lock_authority(db,force=True)
            from app.invoice.models import Invoice
            from app.commerce_transition import service as transition
            transition.lock_policy(db)
            transition._lock_authority(db, attempt.invoice_id)
            db.scalar(select(Invoice).where(Invoice.id == attempt.invoice_id).with_for_update())
            facts.validate(db,attempt)
            for observation in observations:facts.record(db,attempt,observation)
            db.commit()
            return
        except (SQLAlchemyError,PortalError,ValueError):
            db.rollback();logger.warning("Order push fact persistence retry %s",retry+1)
            print(f"[invoice-push] fact persistence retry {retry+1}", flush=True)
    unavailable()


def persist(db,attempt,observations,data,*,finish=True,readback_failure=None,preflight_block=None):
    record_original(db,attempt,observations)  # Facts independently commit before business application.
    if not finish:return None
    for retry in range(3):
        db.rollback();db.expire_all()
        try:
            with sync_lock_step(db, attempt.invoice_id, "order_persist"):
                invoice,actor=edit_authority.prepare_recovery(db,attempt.invoice_id,{"id":attempt.actor_id},"invoice:sync",allow_portal_delegate=True)
            facts.validate(db,attempt)
            completed=facts.get(db,invoice.id,attempt.key,facts.FINISH)
            if completed and completed.safe_diff_json.get("final_fingerprint")==facts.digest(capture(db,invoice,xiaoman_service.build_push_payload(db,invoice)[0])):
                result=deepcopy(completed.safe_diff_json["result"])
                db.commit();return result
            owned=owns(db,invoice,attempt)
            result=apply(db,invoice,attempt,observations[-1],data,readback_failure=readback_failure,
                         preflight_block=preflight_block) if owned else {
                "ok":False,"message":"原推单事实已保存，执行权已变化，请核对当前任务","issues":[],
                "xiaoman_order_id":invoice.xiaoman_order_id,"execution_changed":True}
            db.flush()
            db.refresh(invoice)  # Freeze persisted DATETIME precision for commit-ack recovery.
            payload=xiaoman_service.build_push_payload(db,invoice)[0]
            final=facts.digest(capture(db,invoice,payload))
            facts.append(db,invoice.id,attempt.key,facts.FINISH,{"result":result,"final_fingerprint":final,
                "resolved":owned and (bool(result.get("ok")) or observations[-1]["result_class"] in {"rejected","auth_rejected"}),
                "observation_fingerprint":facts.observation_fingerprint(db,invoice.id,attempt.key)},
                attempt.object_id,attempt.access_id)
            from app.invoice import order_sync_queue
            order_sync_queue.record_order_result(db,invoice,attempt.key)
            legacy_sending.observe_formal(db, f'legacy:order:{attempt.invoice_id}:{attempt.key}:{observations[-1]["round"]}',
                'legacy.order.push', 'accepted' if result.get('ok') else 'rejected' if observations[-1]['result_class'] in {'rejected','auth_rejected'} else 'unknown',
                result_row=invoice if result.get('ok') else None, actor_id=attempt.actor_id,
                evidence_ref={'original_attempt_key': attempt.key, 'facts_fingerprint': final})
            db.commit();return result
        except (SQLAlchemyError,PortalError,ValueError):
            db.rollback();logger.warning("Order push business recovery retry %s",retry+1)
            print(f"[invoice-push] business recovery retry {retry+1}", flush=True)
    unavailable()


def response(db,invoice_id,user,result):
    with sync_lock_step(db, invoice_id, "order_response"):
        _,actor=edit_authority.prepare_recovery(db,invoice_id,user,"invoice:sync",allow_portal_delegate=True)
    db.commit()
    return result


from app.invoice.stock_reservations import fenced


@fenced
def _send_order(db,invoice_id,user,expected,payload,api_token,*,linked_id=None,linked_token=None,queue_id=None,queue_token=None):
    try:
        attempt,ticket=claim(db,invoice_id,user,expected,payload,linked_id,linked_token,queue_id,queue_token)
        observations=[]
        observation,data=send(api_token,attempt,1,db=db,ticket=ticket);observations.append(observation)
        if observation["result_class"]=="auth_rejected":
            persist(db,attempt,tuple(observations),None,finish=False)
            try:
                api_token=token(db,force=True)
                api_token, blocked = check_original_order(db, api_token, attempt.payload, retry=True)
                if blocked:
                    result = persist(db, attempt, tuple(observations), None, preflight_block=blocked)
                    return result, bool(attempt.data.get("order_only_delegate"))
                ticket=authorize_retry(db,attempt,user)
            except HTTPException:
                persist(db,attempt,tuple(observations),None)
                raise
            observation,data=send(api_token,attempt,2,db=db,ticket=ticket);observations.append(observation)
        readback_failure = None
        if observation["result_class"] == "accepted":
            commercial = repeated_products(attempt) or attempt.data.get("requires_commercial_readback")
            persist(db,attempt,tuple(observations),None,finish=False)
            data, readback_failure = read_accepted_order(db, api_token, attempt, observation, data, commercial=commercial)
        result=persist(db,attempt,tuple(observations),data,readback_failure=readback_failure)
        return result, bool(attempt.data.get("order_only_delegate"))
    except linked.LinkedSyncPending as error:
        db.rollback()
        raise HTTPException(409, str(error), headers={
            "Cache-Control": "private, no-store", "X-Ark-Linked-Sync": "pending",
            "X-Ark-Linked-Sync-Id": error.identity}) from None
    except invoice_link.ReceiptSyncBlocked as error:
        db.rollback()
        logger.warning("Receipt preflight blocks order push")
        print("[invoice-push] receipt preflight blocks push", flush=True)
        raise HTTPException(409, str(error), headers={"Cache-Control":"private, no-store"}) from None
    except ValueError:
        logger.warning("Current invoice, inventory or receipt state rejects order push")
        print("[invoice-push] current state rejects push", flush=True)
        raise HTTPException(409,"当前订单、库存或回款资料不允许推送",headers={"Cache-Control":"private, no-store"}) from None
    except HTTPException as error:
        error.headers={**(error.headers or {}),"Cache-Control":"private, no-store"}
        raise
    finally:
        # Release business row locks before the named-lock connection is returned.
        db.rollback(); db.expire_all()


def _run_order(db,invoice_id,user,*,linked_id=None,linked_token=None,queue_id=None,queue_token=None):
    try:
        expected,payload=prepare(db,invoice_id,user,linked_id,linked_token,queue_id,queue_token)
        api_token=token(db)
        api_token, blocked = check_original_order(db, api_token, payload)
        if blocked:
            return blocked, False
        return _send_order(db,invoice_id,user,expected,payload,api_token,
            linked_id=linked_id,linked_token=linked_token,queue_id=queue_id,queue_token=queue_token)
    except linked.LinkedSyncPending as error:
        raise HTTPException(409,str(error),headers={'Cache-Control':'private, no-store',
            'X-Ark-Linked-Sync':'pending','X-Ark-Linked-Sync-Id':error.identity}) from None
    except HTTPException as error:
        error.headers={**(error.headers or {}),'Cache-Control':'private, no-store'}
        raise
    except ValueError:
        logger.warning('Current invoice preparation rejects order push')
        print('[invoice-push] current preparation rejects push',flush=True)
        raise HTTPException(409,'当前订单、库存或回款资料不允许推送',headers={'Cache-Control':'private, no-store'}) from None
    finally:
        db.rollback(); db.expire_all()


def run(db,invoice_id,user,*,linked_id=None,linked_token=None,follow_outbound=True,queue_id=None,queue_token=None):
    from app.invoice import deleted_outbound_recovery
    deleted_outbound_recovery.before_sync(db, invoice_id, user,
        linked_id=linked_id, linked_token=linked_token)
    result, order_only_delegate = _run_order(db,invoice_id,user,linked_id=linked_id,linked_token=linked_token,queue_id=queue_id,queue_token=queue_token)
    if result.get("ok") and follow_outbound and not order_only_delegate:
        with sync_lock_step(db, invoice_id, "order_run"):
            invoice,actor=edit_authority.prepare_recovery(db,invoice_id,user,"invoice:sync",allow_portal_delegate=True)
        reference=SimpleNamespace(id=invoice.id)
        db.commit()
        from app.invoice import outbound_followup_service
        result["outbound_sync"]=outbound_followup_service.safely_run(
            db,reference,actor,force_authority=True,continuation=(queue_id,queue_token) if queue_id else None)
        db.rollback();db.expire_all()
    return response(db,invoice_id,user,result)
