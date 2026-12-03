from datetime import datetime, time, timedelta

from django.db import transaction
from django.utils import timezone

from hub import bus
from hub.models import Approval
from hub.services import audit, request_approval, setting

from .gateways import gateway
from .models import LedgerEntry, Order, ReconciliationRun, Refund, WebhookEvent

CASH_CONFIRM_LIMIT_KOBO = 50_000_00
COLAB_SHARE = 0.10


def create_order(
    kind,
    description,
    amount_kobo,
    buyer_name,
    buyer_phone="",
    buyer_email="",
    user=None,
    item=None,
    hold=True,
    payee=None,
):
    item_type, item_id = item if item else ("", "")
    return Order.objects.create(
        kind=kind,
        description=description,
        amount_kobo=amount_kobo,
        buyer_name=buyer_name,
        buyer_phone=buyer_phone,
        buyer_email=buyer_email,
        user=user if getattr(user, "pk", None) else None,
        item_type=item_type,
        item_id=str(item_id),
        payee=payee,
        method=gateway().name if amount_kobo else "test",
        expires_at=timezone.now() + timedelta(minutes=setting("seat_hold_minutes")) if hold else None,
    )


def confirm(order_ref, verified, source):
    """Mark an order paid after the gateway itself confirmed it. Safe to call twice: the second call does nothing."""
    with transaction.atomic():
        o = Order.objects.select_for_update().get(reference=order_ref)
        if o.status == Order.Status.PAID:
            return o, "already paid"
        if not verified.ok:
            return o, f"not paid: {verified.message}"
        if verified.amount_kobo != o.amount_kobo:
            audit(
                None,
                "payment.mismatch",
                f"{o.reference}: gateway says {verified.amount_kobo}, order is {o.amount_kobo}",
                target=("order", o.pk),
            )
            return o, "amount mismatch"
        o.status, o.paid_at, o.fees_kobo, o.gateway_ref = (
            Order.Status.PAID,
            timezone.now(),
            verified.fees_kobo,
            verified.gateway_ref or o.gateway_ref,
        )
        o.save()
        LedgerEntry.objects.create(
            order=o, type="charge", amount_kobo=o.amount_kobo, memo=f"{o.description} ({source})"
        )
        if o.fees_kobo:
            LedgerEntry.objects.create(
                order=o, type="fee", amount_kobo=-o.fees_kobo, memo=f"{o.get_method_display()} fee"
            )
        audit(
            None,
            "payment.confirmed",
            f"{o.buyer_name} paid {o.amount_kobo / 100:,.0f} naira for {o.description}",
            target=("order", o.pk),
        )
    bus.payment_confirmed.send(Order, order=o)
    return o, "paid"


def verify_and_confirm(reference, source="callback"):
    return confirm(reference, gateway().verify(reference), source)


def record_webhook(provider, event_id, kind, reference, payload):
    """Store first; returns None when this exact event was already stored (so it is never processed twice)."""
    from django.db import IntegrityError

    try:
        with transaction.atomic():
            return WebhookEvent.objects.create(
                provider=provider, event_id=event_id, kind=kind, reference=reference, payload=payload
            )
    except IntegrityError:
        return None


def log_cash(description, payer, amount_kobo, method, by, kind="other", item=None, receipt=None):
    o = create_order(kind, description, amount_kobo, payer, item=item, hold=False)
    o.method, o.status, o.paid_at, o.logged_by = method, Order.Status.PAID, timezone.now(), by
    o.needs_confirmation = amount_kobo > CASH_CONFIRM_LIMIT_KOBO
    if receipt:
        o.receipt = receipt
    o.save()
    LedgerEntry.objects.create(
        order=o,
        type="cash",
        amount_kobo=amount_kobo,
        memo=f"{o.get_method_display()} logged by {by.display_name}",
    )
    audit(
        by,
        "payment.cash",
        f"{by.display_name} logged a {o.get_method_display()} payment of {amount_kobo / 100:,.0f} naira from {payer}",
        target=("order", o.pk),
    )
    if o.needs_confirmation:
        request_approval(
            Approval.Kind.REFUND,
            by,
            f"Confirm {o.get_method_display()} payment {o.reference}",
            detail=f"{payer}: {description}",
            payload={"cash_order": o.reference},
        )
    bus.payment_confirmed.send(Order, order=o)
    return o


def request_refund(order, amount_kobo, reason, by):
    if order.status != Order.Status.PAID:
        raise ValueError("Only paid orders can be refunded.")
    if amount_kobo > order.amount_kobo - order.refunded_kobo:
        raise ValueError("That's more than what's left to refund.")
    r = Refund.objects.create(order=order, amount_kobo=amount_kobo, reason=reason, requested_by=by)
    if amount_kobo > setting("refund_second_approval") * 100:
        r.approval = request_approval(
            Approval.Kind.REFUND,
            by,
            f"Refund {amount_kobo / 100:,.0f} naira: {order.description} ({order.buyer_name})",
            detail=reason,
            payload={"refund": r.pk},
        )
        r.save(update_fields=["approval"])
    else:
        r = pay_refund(r, by, "auto-approved under the limit")
    return r


def pay_refund(refund, by, note=""):
    with transaction.atomic():
        r = Refund.objects.select_for_update().get(pk=refund.pk)
        if r.status == Refund.Status.PAID:
            return r
        gateway().refund(r.order, r.amount_kobo) if r.order.method in ("paystack", "flutterwave") else None
        r.status = Refund.Status.PAID
        r.save(update_fields=["status"])
        LedgerEntry.objects.create(
            order=r.order, type="refund", amount_kobo=-r.amount_kobo, memo=f"Refund: {r.reason}"[:200]
        )
        if r.order.refunded_kobo >= r.order.amount_kobo:
            Order.objects.filter(pk=r.order.pk).update(status=Order.Status.REFUNDED)
        audit(
            by,
            "refund.paid",
            f"Refunded {r.amount_kobo / 100:,.0f} naira to {r.order.buyer_name} ({note})",
            target=("refund", r.pk),
        )
    bus.payment_refunded.send(Refund, refund=r)
    return r


def expire_holds():
    """Unpaid orders past their hold lapse, and whatever they held is released by listeners."""
    n = 0
    for o in Order.objects.filter(status=Order.Status.PENDING, expires_at__lt=timezone.now()):
        Order.objects.filter(pk=o.pk, status=Order.Status.PENDING).update(status=Order.Status.EXPIRED)
        bus.payment_refunded.send(Order, expired_order=o)
        n += 1
    return n


def reconcile(day):
    tz = timezone.get_current_timezone()
    start, end = datetime.combine(day, time.min, tz), datetime.combine(day, time.max, tz)
    remote = gateway().list_paid(start, end)
    ours = {
        o.reference: o
        for o in Order.objects.filter(paid_at__range=(start, end)).exclude(
            method__in=["cash", "pos", "transfer"]
        )
    }
    mismatches = []
    for ref, amount in remote.items():
        o = ours.get(ref) or Order.objects.filter(reference=ref).first()
        if o is None or o.status not in ("paid", "refunded"):
            mismatches.append(
                {
                    "ref": ref,
                    "amount": amount,
                    "problem": "Paid at the gateway but not paid in Hub OS. The webhook may have failed.",
                }
            )
        elif o.amount_kobo != amount:
            mismatches.append(
                {
                    "ref": ref,
                    "amount": amount,
                    "problem": f"Amounts differ: gateway {amount}, Hub OS {o.amount_kobo}",
                }
            )
    for ref, o in ours.items():
        if ref not in remote:
            mismatches.append(
                {"ref": ref, "amount": o.amount_kobo, "problem": "Paid in Hub OS but missing at the gateway."}
            )
    manual = Order.objects.filter(paid_at__range=(start, end), method__in=["cash", "pos", "transfer"]).count()
    return ReconciliationRun.objects.create(
        day=day,
        matched=len(set(remote) & set(ours))
        - sum(1 for m in mismatches if m["problem"].startswith("Amounts")),
        manual=manual,
        mismatches=mismatches,
    )


def host_payout(event_orders):
    """Sales, gateway fees, CoLab's share and what the host receives, in kobo."""
    paid = [o for o in event_orders if o.status in ("paid", "refunded")]
    sales = sum(o.amount_kobo - o.refunded_kobo for o in paid)
    fees = sum(o.fees_kobo for o in paid)
    share = round(sales * COLAB_SHARE)
    return {
        "sales": sales,
        "fees": fees,
        "share": share,
        "payout": max(sales - fees - share, 0),
        "count": len(paid),
    }
