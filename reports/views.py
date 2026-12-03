import csv
from datetime import timedelta

from django import forms
from django.db.models import Count, Q, Sum
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from hub.access import role_required
from hub.services import audit

from .assistant import answer, draft_announcement
from .facts import allowed_facts
from .models import Question


class AskForm(forms.Form):
    question = forms.CharField(
        max_length=500,
        label="Ask about the hub",
        widget=forms.TextInput(attrs={"placeholder": "e.g. What's happening today?"}),
    )


@role_required("events", "finance", "courses", "network", "reception")
def home(request):
    form = AskForm(request.POST or None)
    reply = None
    if request.method == "POST" and form.is_valid():
        text, areas, by_model = answer(request.user, form.cleaned_data["question"])
        reply = Question.objects.create(
            user=request.user, text=form.cleaned_data["question"], answer=text, areas=areas, by_model=by_model
        )
    facts = allowed_facts(request.user)
    reports = [(k, label) for k, label, roles in REPORTS if request.user.has_role(*roles)]
    return render(
        request,
        "reports/home.html",
        {
            "form": form,
            "reply": reply,
            "facts": facts,
            "reports": reports,
            "recent": Question.objects.filter(user=request.user)[:5],
        },
    )


def _csv(name, header, rows):
    resp = HttpResponse(content_type="text/csv")
    resp["Content-Disposition"] = f'attachment; filename="{name}-{timezone.localdate()}.csv"'
    w = csv.writer(resp)
    w.writerow(header)
    w.writerows(rows)
    return resp


def events_report():
    from events.models import Event

    qs = (
        Event.objects.filter(status="approved")
        .annotate(
            reg=Count(
                "registrations",
                filter=Q(registrations__walk_in=False) & ~Q(registrations__status="cancelled"),
            ),
            came=Count("registrations", filter=Q(registrations__checked_in_at__isnull=False)),
        )
        .order_by("-start")
    )
    return ["Event", "Date", "Space", "Host", "Registered", "Came"], [
        [e.title, f"{timezone.localtime(e.start):%Y-%m-%d}", str(e.space), e.host_name, e.reg, e.came]
        for e in qs
    ]


def courses_report():
    from courses.models import Cohort

    return ["Cohort", "Starts", "Enrolled", "Capacity", "Completed"], [
        [str(h), h.starts, h.enrolled_count, h.capacity, h.enrolments.filter(status="completed").count()]
        for h in Cohort.objects.select_related("course")
    ]


def occupancy_report():
    from access.models import AccessSession

    days = [timezone.localdate() - timedelta(days=i) for i in range(29, -1, -1)]
    return ["Day", "People in", "Members", "Visitors", "Event guests"], [
        [
            d,
            *(
                AccessSession.objects.filter(entered_at__date=d, **({"kind": k} if k else {})).count()
                for k in ("", "member", "visitor", "guest")
            ),
        ]
        for d in days
    ]


def money_report():
    from payments.models import Order

    rows = (
        Order.objects.filter(status__in=["paid", "refunded"])
        .values("kind")
        .annotate(n=Count("id"), total=Sum("amount_kobo"), fees=Sum("fees_kobo"))
    )
    return ["Kind", "Orders", "Total (₦)", "Fees (₦)"], [
        [r["kind"], r["n"], r["total"] / 100, (r["fees"] or 0) / 100] for r in rows
    ]


REPORTS = [
    ("events", "Events: registered and attended", ("events",)),
    ("courses", "Courses: enrolment and completion", ("courses",)),
    ("occupancy", "Occupancy: last 30 days", ("reception",)),
    ("money", "Money by kind", ("finance",)),
]
BUILDERS = {
    "events": events_report,
    "courses": courses_report,
    "occupancy": occupancy_report,
    "money": money_report,
}


def download(request, key):
    roles = next((r for k, _, r in REPORTS if k == key), None)
    if roles is None or not request.user.is_authenticated or not request.user.has_role(*roles):
        return render(request, "403.html", status=403)
    header, rows = BUILDERS[key]()
    audit(request.user, "report.downloaded", f"{request.user.display_name} downloaded the {key} report")
    return _csv(key, header, rows)


@role_required("events", "media")
def announce(request, pk):
    from comms.models import Campaign
    from events.models import Event

    e = get_object_or_404(Event, pk=pk, status="approved")
    if request.method == "POST" and request.user.has_role("media"):
        c = Campaign.objects.create(
            name=f"Announce {e.title}",
            subject=e.title,
            body=request.POST["text"],
            audience="newsletter",
            created_by=request.user,
        )
        return redirect("comms:campaign", c.pk)
    return render(
        request,
        "reports/announce.html",
        {"e": e, "text": draft_announcement(e), "can_email": request.user.has_role("media")},
    )


def needs_attention(request):
    """Ops 'Today' card: everything waiting on a person, with a link to fix it."""
    from django.urls import reverse
    from django.utils.html import format_html, format_html_join

    from hub.models import Approval
    from network.models import Device
    from payments.models import ReconciliationRun
    from reception.models import Inquiry

    items = []
    if n := Approval.objects.filter(status="pending").count():
        items.append((f"{n} approval{'s' if n != 1 else ''} waiting", reverse("hub:approvals")))
    if n := sum(1 for i in Inquiry.objects.exclude(status="done") if i.overdue):
        items.append(
            (
                f"{n} inquir{'ies' if n != 1 else 'y'} past their follow-up date",
                reverse("reception:inquiries"),
            )
        )
    if n := Device.objects.filter(network="staff", known=False, blocked=False).count():
        items.append(
            (f"{n} unknown device{'s' if n != 1 else ''} on the staff network", reverse("network:devices"))
        )
    run = ReconciliationRun.objects.first()
    if run and run.mismatches and not run.resolved:
        items.append(
            (
                f"{len(run.mismatches)} payment mismatch{'es' if len(run.mismatches) != 1 else ''} from {run.day:%d %b}",
                reverse("payments:reconcile"),
            )
        )
    if not items:
        return None
    return (
        "Needs attention",
        format_html(
            "<ul class='event-list'>{}</ul>",
            format_html_join(
                "",
                "<li class='checkin-row'><span>{}</span><a class='button secondary' href='{}'>Open</a></li>",
                items,
            ),
        ),
    )


from hub.views import TODAY_SECTIONS  # noqa: E402

TODAY_SECTIONS.insert(0, needs_attention)
