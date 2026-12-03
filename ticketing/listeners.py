from django.dispatch import receiver

from hub import bus
from registrations.models import Registration

from .services import cancel


@receiver(bus.payment_confirmed)
def confirm_ticket(sender, order, **kwargs):
    if order.item_type == "registration":
        Registration.objects.filter(pk=order.item_id, status="held").update(status="confirmed")


@receiver(bus.payment_refunded)
def release_ticket(sender, refund=None, expired_order=None, **kwargs):
    order = expired_order or (refund.order if refund and refund.order.status == "refunded" else None)
    if order is None:
        if refund:
            refund.order.refresh_from_db()
            order = refund.order if refund.order.status == "refunded" else None
        if order is None:
            return
    if order.item_type == "registration":
        for r in Registration.objects.filter(pk=order.item_id).exclude(status="cancelled"):
            cancel(r, reason="refunded" if refund else "payment not completed")
