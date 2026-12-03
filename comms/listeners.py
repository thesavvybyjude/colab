from django.dispatch import receiver
from django.urls import reverse

from hub import bus
from hub.models import Approval
from hub.services import on_approve

from .models import Campaign
from .services import SITE, send, send_campaign


@receiver(bus.payment_confirmed)
def receipt(sender, order, **kwargs):
    if order.buyer_email or order.buyer_phone:
        send(
            "receipt",
            order.buyer_email,
            f"Receipt {order.reference}",
            f"Thanks, {order.buyer_name}.\n\nWe received ₦{order.amount_kobo / 100:,.0f} for {order.description}.\nReceipt: {order.reference}",
            to_phone=order.buyer_phone,
        )


@receiver(bus.enrollment_created)
def enrolment_confirmation(sender, enrolment, **kwargs):
    h = enrolment.cohort
    send(
        "enrolment",
        enrolment.email,
        f"You're enrolled: {h.course.title}",
        f"Hi {enrolment.name},\n\n{h} starts {h.starts:%A %d %B} in {h.space}.\nYour courses: {SITE}{reverse('courses:mine')}",
        to_phone=enrolment.phone,
    )


@on_approve(Approval.Kind.CAMPAIGN)
def approved(approval, decider):
    send_campaign(Campaign.objects.get(pk=approval.payload["campaign"]), decider)
