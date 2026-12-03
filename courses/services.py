from django.db import IntegrityError, transaction
from django.db.models import F
from django.utils import timezone

from facilities.services import Clash, book
from hub.services import audit
from payments.services import create_order
from registrations.phone import normalise_phone

from .models import Cohort, Enrolment, Session


def add_session(cohort, number, title, start, end, by=None):
    """A session books the cohort's room; a clash stops it."""
    with transaction.atomic():
        booking = book(
            cohort.space, start, end, f"{cohort.course.title} · session {number}", by, source="course"
        )
        return Session.objects.create(
            cohort=cohort, number=number, title=title, start=start, end=end, booking=booking
        )


class Full(Exception):
    pass


def enrol(cohort, name, phone, email="", user=None, instalment=False):
    """Claim a seat (never past capacity), then open an order for the fee or the first instalment."""
    number = normalise_phone(phone)
    existing = Enrolment.objects.filter(cohort=cohort, phone=number).exclude(status="cancelled").first()
    if existing:
        return existing, None
    try:
        with transaction.atomic():
            if not Cohort.objects.filter(pk=cohort.pk, enrolled_count__lt=F("capacity")).update(
                enrolled_count=F("enrolled_count") + 1
            ):
                raise Full
            e = Enrolment.objects.create(
                cohort=cohort,
                name=name.strip(),
                phone=number,
                email=email,
                user=user if getattr(user, "pk", None) else None,
            )
    except IntegrityError:
        return Enrolment.objects.get(
            cohort=cohort, phone=number, status__in=["held", "active", "completed"]
        ), None
    price = cohort.course.price_kobo
    if price == 0:
        Enrolment.objects.filter(pk=e.pk).update(status="active")
        e.refresh_from_db()
        return e, None
    amount = price // 2 if instalment and cohort.course.instalments else price
    order = create_order(
        "course",
        f"{cohort.course.title} ({cohort.name})" + (": first instalment" if amount < price else ""),
        amount,
        e.name,
        number,
        email,
        user,
        item=("enrolment", e.pk),
        hold=False,
    )
    return e, order


def pay_balance(enrolment):
    return create_order(
        "course",
        f"{enrolment.cohort.course.title}: balance",
        enrolment.owes_kobo,
        enrolment.name,
        enrolment.phone,
        enrolment.email,
        enrolment.user,
        item=("enrolment", enrolment.pk),
        hold=False,
    )


def cancel(enrolment, by=None):
    with transaction.atomic():
        e = Enrolment.objects.select_for_update().get(pk=enrolment.pk)
        if e.status == "cancelled":
            return e
        e.status = "cancelled"
        e.save(update_fields=["status"])
        Cohort.objects.filter(pk=e.cohort_id, enrolled_count__gt=0).update(
            enrolled_count=F("enrolled_count") - 1
        )
    audit(by, "enrolment.cancelled", f"{e.name}'s seat in {e.cohort} given back", target=("enrolment", e.pk))
    return e


def progress(enrolment):
    held = enrolment.cohort.sessions.filter(start__lt=timezone.now()).count()
    present = enrolment.attendance.filter(present=True).count()
    total = enrolment.cohort.sessions.count()
    return {
        "held": held,
        "present": present,
        "total": total,
        "pct": round(100 * present / held) if held else 100,
    }


def completes(enrolment):
    p = progress(enrolment)
    return (
        enrolment.status in ("active", "completed")
        and enrolment.owes_kobo == 0
        and p["held"] == p["total"]
        and p["pct"] >= enrolment.cohort.course.min_attendance_pct
    )


def finish_cohort(cohort, by):
    """Apply the completion rule to everyone; issue certificates if the course gives them."""
    done = []
    for e in cohort.enrolments.filter(status__in=["active", "completed"]):
        if completes(e):
            e.status = "completed"
            if cohort.course.certificates:
                e.issue_certificate()
            e.save(update_fields=["status", "certificate_code"])
            done.append(e)
    audit(
        by,
        "cohort.completed",
        f"{by.display_name} completed {cohort}: {len(done)} finished",
        target=("cohort", cohort.pk),
    )
    return done


__all__ = [
    "Clash",
    "Full",
    "add_session",
    "enrol",
    "cancel",
    "progress",
    "completes",
    "finish_cohort",
    "pay_balance",
]
