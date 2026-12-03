import csv
import io

import segno
from django.db import transaction
from django.db.models import F
from django.utils import timezone

from access.services import enter
from events.models import Event
from hub import bus
from hub.services import audit, setting
from payments.models import Order
from payments.services import create_order, host_payout
from registrations.models import Registration
from registrations.services import new_reference, register


def qr_svg(text, scale=6):
    return segno.make(text, error="m").svg_inline(scale=scale, dark="#1c1b19", light=None)


def buy(event, ticket_type, name, phone, email="", user=None):
    """Hold a place (and a ticket of this type) and open an order. Free types are confirmed at once."""
    outcome = register(
        event, name, phone, email, ticket_type=ticket_type, user=user, held=ticket_type.price_kobo > 0
    )
    if outcome.full or outcome.already_registered or ticket_type.price_kobo == 0:
        return outcome, None
    r = outcome.registration
    order = create_order(
        "ticket",
        f"{event.title}: {ticket_type.name}",
        ticket_type.price_kobo,
        name,
        r.phone,
        email,
        user,
        item=("registration", r.pk),
        payee=event.submitted_by,
    )
    Registration.objects.filter(pk=r.pk).update(order=order)
    return outcome, order


def cancel(registration, by=None, reason="cancelled"):
    """Give the place back (event and ticket type). Safe to call twice."""
    with transaction.atomic():
        r = Registration.objects.select_for_update().get(pk=registration.pk)
        if r.status == "cancelled":
            return r
        r.status = "cancelled"
        r.save(update_fields=["status"])
        if not r.walk_in:
            Event.objects.filter(pk=r.event_id, registered_count__gt=0).update(
                registered_count=F("registered_count") - 1
            )
        if r.ticket_type_id:
            from .models import TicketType

            TicketType.objects.filter(pk=r.ticket_type_id, sold__gt=0).update(sold=F("sold") - 1)
    audit(
        by,
        "ticket.cancelled",
        f"{r.name}'s place at {r.event} given back ({reason})",
        target=("registration", r.pk),
    )
    return r


def check_in(registration, by):
    if registration.status != "confirmed":
        return None, "This ticket isn't confirmed (it may be unpaid or cancelled)."
    if registration.checked_in_at:
        return registration, f"Already checked in at {timezone.localtime(registration.checked_in_at):%H:%M}."
    Registration.objects.filter(pk=registration.pk, checked_in_at__isnull=True).update(
        checked_in_at=timezone.now()
    )
    registration.refresh_from_db()
    enter(registration.name, "guest", by=by, registration=registration)
    bus.ticket_checked_in.send(Registration, registration=registration)
    return registration, None


def add_walk_in(event, name, phone, by):
    from registrations.phone import normalise_phone

    full = (
        event.capacity is not None
        and event.registrations.exclude(status="cancelled").count() >= event.capacity
    )
    if full and not setting("walkins_exceed_capacity") and not by.has_role("events"):
        return None, f"{event.title} is at capacity. An event manager can admit more."
    r = Registration.objects.create(
        event=event,
        name=name.strip(),
        phone=normalise_phone(phone) or f"walkin-{new_reference()}",
        reference=new_reference(),
        walk_in=True,
        checked_in_at=timezone.now(),
    )
    enter(r.name, "guest", by=by, registration=r)
    audit(
        by,
        "ticket.walk_in",
        f"{by.display_name} added walk-in {r.name} to {event.title}",
        target=("registration", r.pk),
    )
    return r, None


def attendee_csv(event, with_phones=True):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(
        [
            "Name",
            "Phone" if with_phones else "Phone (hidden)",
            "Email",
            "Reference",
            "Ticket",
            "Registered",
            "Arrived",
            "Walk-in",
        ]
    )
    for r in event.registrations.exclude(status="cancelled").select_related("ticket_type"):
        w.writerow(
            [
                r.name,
                r.phone if with_phones else "hidden",
                r.email,
                r.reference,
                r.ticket_type.name if r.ticket_type else "Free",
                timezone.localtime(r.created_at).strftime("%Y-%m-%d %H:%M"),
                timezone.localtime(r.checked_in_at).strftime("%H:%M") if r.checked_in_at else "",
                "yes" if r.walk_in else "",
            ]
        )
    return buf.getvalue()


def event_orders(event):
    return list(Order.objects.filter(item_type="registration", registrations__event=event).distinct())


def upcoming_payouts():
    out = []
    for e in (
        Event.objects.filter(status="approved", ticket_types__price_kobo__gt=0)
        .distinct()
        .select_related("submitted_by")
    ):
        p = host_payout(event_orders(e))
        if p["payout"]:
            out.append(
                {
                    "host": e.host_name,
                    "event": e.title,
                    "date": timezone.localtime(e.end).strftime("%-d %b"),
                    "payout": p["payout"],
                }
            )
    return out
