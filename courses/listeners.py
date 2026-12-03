from django.dispatch import receiver

from hub import bus

from .models import Enrolment


@receiver(bus.payment_confirmed)
def record_payment(sender, order, **kwargs):
    if order.item_type != "enrolment":
        return
    e = Enrolment.objects.get(pk=order.item_id)
    e.paid_kobo += order.amount_kobo
    if e.status == "held":
        e.status = "active"
    e.save(update_fields=["paid_kobo", "status"])
    bus.enrollment_created.send(Enrolment, enrolment=e)
