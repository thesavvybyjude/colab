"""The numbers each role may see. The assistant only ever reads the areas its asker's roles allow."""

from datetime import timedelta

from django.db.models import Sum
from django.utils import timezone


def _today_bounds():
    now = timezone.localtime()
    start = now.replace(hour=0, minute=0, second=0, microsecond=0)
    return start, start + timedelta(days=1)


def events_area():
    from events.models import Event
    from registrations.models import Registration

    start, end = _today_bounds()
    upcoming = Event.objects.filter(status="approved", start__gte=timezone.now()).order_by("start")[:8]
    return {
        "events_today": [
            {"title": e.title, "time": e.time_range, "space": str(e.space), "registered": e.registered_count}
            for e in Event.objects.filter(status="approved", start__range=(start, end))
        ],
        "upcoming_events": [
            {"title": e.title, "when": e.when, "registered": e.registered_count, "capacity": e.capacity}
            for e in upcoming
        ],
        "proposals_waiting": Event.objects.filter(status="submitted").count(),
        "registrations_last_7_days": Registration.objects.filter(
            created_at__gte=timezone.now() - timedelta(days=7)
        )
        .exclude(status="cancelled")
        .count(),
    }


def occupancy_area():
    from access.services import headcount

    h = headcount()
    return {"inside_now": h["total"], "safe_limit": h["limit"], "inside_by_kind": h["by"]}


def money_area():
    from payments.models import Order, Refund

    m = timezone.localtime().replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    paid = Order.objects.filter(paid_at__gte=m, status__in=["paid", "refunded"])
    return {
        "collected_this_month_naira": (paid.aggregate(s=Sum("amount_kobo"))["s"] or 0) / 100,
        "orders_this_month": paid.count(),
        "refunds_waiting": Refund.objects.filter(status="requested", approval__status="pending").count(),
    }


def courses_area():
    from courses.models import Cohort

    return {
        "cohorts": [
            {
                "cohort": str(h),
                "starts": f"{h.starts:%d %b}",
                "enrolled": h.enrolled_count,
                "capacity": h.capacity,
            }
            for h in Cohort.objects.filter(ends__gte=timezone.localdate()).select_related("course")
        ]
    }


def network_area():
    from network.views import status

    st, aps = status()
    return {"network_status": st, "devices_connected": sum(s.devices for s in aps.values())}


def inquiries_area():
    from reception.models import Inquiry

    return {
        "inquiries_open": Inquiry.objects.exclude(status="done").count(),
        "inquiries_overdue": sum(1 for i in Inquiry.objects.exclude(status="done") if i.overdue),
    }


AREAS = {
    "events": (("events",), events_area),
    "occupancy": (("reception",), occupancy_area),
    "money": (("finance",), money_area),
    "courses": (("courses",), courses_area),
    "network": (("network",), network_area),
    "inquiries": (("reception",), inquiries_area),
}


def allowed_facts(user):
    return {name: fn() for name, (roles, fn) in AREAS.items() if user.has_role(*roles)}
