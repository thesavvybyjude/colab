from datetime import timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone

from hub.services import audit
from payments.services import create_order
from registrations.phone import normalise_phone

from .models import Membership


def person_for(name, phone, email="", user=None):
    if getattr(user, "pk", None):
        return user
    User = get_user_model()
    number = normalise_phone(phone)
    u = User.objects.filter(phone=number).first()
    if u is None:
        first, _, last = name.strip().partition(" ")
        u = User(
            username=f"m{number.lstrip('+')}",
            first_name=first,
            last_name=last,
            phone=number,
            email=email,
            role="member",
        )
        u.set_unusable_password()
        u.save()
    return u


def join(plan, user):
    """Open (or reuse) a membership waiting for payment and an order for one period."""
    m = (
        Membership.objects.filter(user=user, status__in=["active", "paused"]).first()
        or Membership.objects.filter(user=user, status="pending", plan=plan).first()
        or Membership.objects.create(user=user, plan=plan)
    )
    if m.plan_id != plan.pk and m.status == "pending":
        m.plan = plan
        m.save(update_fields=["plan"])
    order = create_order(
        "membership",
        f"Membership: {m.plan.name}",
        m.plan.price_kobo,
        user.display_name,
        user.phone,
        user.email,
        user,
        item=("membership", m.pk),
        hold=False,
    )
    return m, order


def pause(m, by):
    if m.status == "active":
        m.status, m.paused_on = "paused", timezone.localdate()
        m.save(update_fields=["status", "paused_on"])
        audit(
            by, "membership.paused", f"{m.user.display_name}'s membership paused", target=("membership", m.pk)
        )


def resume(m, by):
    if m.status == "paused":
        m.ends = m.ends + timedelta(days=(timezone.localdate() - m.paused_on).days)
        m.status, m.paused_on = "active", None
        m.save(update_fields=["status", "paused_on", "ends"])
        audit(
            by,
            "membership.resumed",
            f"{m.user.display_name}'s membership resumed to {m.ends:%d %b}",
            target=("membership", m.pk),
        )


def expire_and_remind(notify=None):
    today = timezone.localdate()
    expired = Membership.objects.filter(status="active", ends__lt=today).update(status="expired")
    due = (
        Membership.objects.filter(status="active", ends__lte=today + timedelta(days=7))
        .exclude(reminded_on__gte=today - timedelta(days=6))
        .select_related("plan", "user")
    )
    reminded = 0
    for m in due:
        if notify:
            notify(m)
        m.reminded_on = today
        m.save(update_fields=["reminded_on"])
        reminded += 1
    return expired, reminded
