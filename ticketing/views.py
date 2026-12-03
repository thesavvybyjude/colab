import json
from datetime import timedelta

from django import forms
from django.contrib import messages
from django.db.models import Count, Q
from django.http import HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html, format_html_join
from django.views.decorators.http import require_POST

from events.models import Event
from hub import ui
from hub.access import role_required
from hub.services import audit, setting
from hub.views import TODAY_SECTIONS
from payments.services import host_payout, request_refund
from payments.views import FULFILMENT_URLS
from registrations.forms import RegistrationForm
from registrations.models import Registration
from registrations.phone import normalise_phone

from .models import TicketType
from .services import add_walk_in, attendee_csv, buy, cancel, check_in, event_orders, qr_svg

FULFILMENT_URLS["registration"] = lambda o: reverse(
    "ticketing:ticket", args=[o.registrations.first().reference]
)


# ---------- Public ----------
@require_POST
def buy_view(request, pk):
    event = get_object_or_404(Event, pk=pk, status="approved")
    tt = get_object_or_404(TicketType, pk=request.POST.get("ticket_type"), event=event)
    form = RegistrationForm(request.POST)
    if not tt.on_sale:
        form.add_error(None, f"{tt.name} tickets are no longer on sale.")
    elif tt.members_only and not __import__("membership.models", fromlist=["x"]).active_membership(
        request.user
    ):
        form.add_error(None, "Member tickets need a member account. Sign in first.")
    if form.is_valid() and not form.errors:
        outcome, order = buy(event, tt, **form.cleaned_data, user=request.user)
        if outcome.full:
            form.add_error(None, "Sold out.")
        elif outcome.already_registered:
            return redirect("ticketing:ticket", outcome.registration.reference)
        elif order:
            return redirect("payments:start", order.reference)
        else:
            return redirect("ticketing:ticket", outcome.registration.reference)
    return render(
        request,
        "events/detail.html",
        {"event": event, "form": form, "ticket_types": event.ticket_types.all()},
        status=400,
    )


def ticket(request, ref):
    r = get_object_or_404(
        Registration.objects.select_related("event__space", "ticket_type", "order"), reference=ref
    )
    return render(request, "ticketing/ticket.html", {"r": r, "event": r.event, "qr": qr_svg(r.reference)})


def ticket_ics(request, ref):
    r = get_object_or_404(Registration.objects.select_related("event__space"), reference=ref)
    e, f = r.event, "%Y%m%dT%H%M%SZ"
    body = "\r\n".join(
        [
            "BEGIN:VCALENDAR",
            "VERSION:2.0",
            "PRODID:-//CoLab Jos//Hub OS//EN",
            "BEGIN:VEVENT",
            f"UID:{r.reference}@colabjos",
            f"DTSTAMP:{timezone.now().astimezone(timezone.UTC):{f}}",
            f"DTSTART:{e.start.astimezone(timezone.UTC):{f}}",
            f"DTEND:{e.end.astimezone(timezone.UTC):{f}}",
            f"SUMMARY:{e.title}",
            f"LOCATION:{e.space}, CoLab Jos",
            f"DESCRIPTION:Ticket {r.reference}",
            "END:VEVENT",
            "END:VCALENDAR",
            "",
        ]
    )
    resp = HttpResponse(body, content_type="text/calendar")
    resp["Content-Disposition"] = f'attachment; filename="{r.reference}.ics"'
    return resp


class ChangeForm(forms.Form):
    your_phone = forms.CharField(
        label="Your phone number", help_text="The number on the ticket, to confirm it's yours"
    )
    action = forms.ChoiceField(
        choices=[("transfer", "Give my place to someone else"), ("cancel", "Cancel my place")],
        widget=forms.RadioSelect,
    )
    their_name = forms.CharField(required=False, label="Their name")
    their_phone = forms.CharField(required=False, label="Their phone number")


def ticket_change(request, ref):
    r = get_object_or_404(Registration.objects.select_related("event"), reference=ref)
    form = ChangeForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        if normalise_phone(d["your_phone"]) != r.phone:
            form.add_error("your_phone", "That isn't the number on this ticket.")
        elif r.event.has_ended or r.status == "cancelled":
            form.add_error(None, "This ticket can no longer be changed.")
        elif d["action"] == "cancel":
            cancel(r, reason="cancelled by the ticket holder")
            if r.order and r.order.status == "paid":
                messages.info(
                    request, "Your place is cancelled. Paid tickets are refunded by the CoLab team."
                )
            return render(request, "ticketing/changed.html", {"r": r, "cancelled": True})
        else:
            new = normalise_phone(d["their_phone"])
            if not d["their_name"] or not new:
                form.add_error(None, "Enter their name and a valid phone number.")
            elif Registration.objects.filter(event=r.event, phone=new).exclude(status="cancelled").exists():
                form.add_error("their_phone", "That number already has a place at this event.")
            else:
                old = r.name
                Registration.objects.filter(pk=r.pk).update(name=d["their_name"].strip(), phone=new)
                audit(
                    None,
                    "ticket.transferred",
                    f"{old} gave their place at {r.event} to {d['their_name']}",
                    target=("registration", r.pk),
                )
                return redirect("ticketing:ticket", r.reference)
    return render(request, "ticketing/change.html", {"r": r, "form": form})


# ---------- Front desk ----------
@role_required("reception", "events")
def checkin_pick(request):
    today = timezone.localdate()
    events = Event.objects.filter(
        status="approved",
        end__gte=timezone.now() - timedelta(hours=6),
        start__date__lte=today + timedelta(days=1),
    ).select_related("space")
    if len(events) == 1:
        return redirect("ticketing:checkin", events[0].pk)
    rows = [
        [
            ui.link(e.title, reverse("ticketing:checkin", args=[e.pk])),
            e.time_range,
            str(e.space),
            f"{e.registrations.exclude(status='cancelled').filter(checked_in_at__isnull=False).count()} in",
        ]
        for e in events
    ]
    return ui.page(
        request,
        "Check-in",
        lede="Pick the event at the door.",
        cols=[("Event", ""), ("When", ""), ("Where", ""), ("Arrived", "num")],
        rows=rows,
        empty="No events today.",
    )


@role_required("reception", "events")
def checkin(request, pk):
    event = get_object_or_404(Event, pk=pk)
    if request.method == "POST":
        r = get_object_or_404(Registration, pk=request.POST["registration"], event=event)
        _, problem = check_in(r, request.user)
        messages.error(request, problem) if problem else messages.success(request, f"{r.name} checked in.")
        return redirect(request.get_full_path())
    show, q = request.GET.get("show", "waiting"), request.GET.get("q", "").strip()
    regs = event.registrations.exclude(status="cancelled")
    total, arrived, walk = (
        regs.filter(walk_in=False).count(),
        regs.filter(checked_in_at__isnull=False).count(),
        regs.filter(walk_in=True).count(),
    )
    shown = regs
    if q:
        shown = shown.filter(
            Q(name__icontains=q) | Q(phone__icontains=q.replace(" ", "")) | Q(reference__icontains=q)
        )
    if show == "waiting":
        shown = shown.filter(checked_in_at__isnull=True)
    elif show == "arrived":
        shown = shown.filter(checked_in_at__isnull=False)
    return render(
        request,
        "ticketing/checkin.html",
        {
            "event": event,
            "rows": shown.select_related("ticket_type")[:300],
            "q": q,
            "show": show,
            "total": total,
            "arrived": arrived,
            "walk": walk,
            "pct": round(100 * arrived / total) if total else 0,
        },
    )


class WalkInForm(forms.Form):
    name = forms.CharField(max_length=200)
    phone = forms.CharField(required=False, help_text="Optional, but lets us invite them next time")


@role_required("reception", "events")
def walk_in(request, pk):
    event = get_object_or_404(Event, pk=pk)
    form = WalkInForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        r, problem = add_walk_in(event, form.cleaned_data["name"], form.cleaned_data["phone"], request.user)
        if problem:
            form.add_error(None, problem)
        else:
            messages.success(request, f"{r.name} added and marked arrived.")
            return redirect("ticketing:checkin", pk)
    left = (
        (event.capacity - event.registrations.exclude(status="cancelled").count()) if event.capacity else None
    )
    notices = (
        [
            (
                f"{left} place{'s' if left != 1 else ''} left. Walk-ins can go over capacity only if an admin allows it.",
                "warn",
            )
        ]
        if left is not None and left <= 5
        else []
    )
    return ui.form_page(
        request,
        "Add a walk-in",
        form,
        back=(reverse("ticketing:checkin", args=[pk]), f"Check-in: {event.title}"),
        lede="For people who came without registering. They're counted apart from registrations.",
        submit="Add and mark arrived",
        notices=notices,
    )


@role_required("reception", "events")
def scanner(request):
    return render(
        request,
        "ticketing/scanner.html",
        {"last": Registration.objects.filter(checked_in_at__isnull=False).order_by("-checked_in_at").first()},
    )


@role_required("reception", "events")
@require_POST
def scan(request):
    """Takes one or many references (the offline queue syncs in a batch). Same answer every time for a reference."""
    refs = json.loads(request.body or b"{}").get("refs", [])
    results = []
    for ref in refs[:200]:
        r = (
            Registration.objects.select_related("event", "ticket_type")
            .filter(reference=ref.strip().upper())
            .first()
        )
        if r is None:
            results.append({"ref": ref, "ok": False, "message": "No ticket with this reference."})
            continue
        r2, problem = check_in(r, request.user)
        results.append(
            {
                "ref": ref,
                "ok": problem is None or problem.startswith("Already"),
                "name": r.name,
                "event": r.event.title,
                "ticket": r.ticket_type.name if r.ticket_type else "Free",
                "message": problem or f"Checked in at {timezone.localtime(r2.checked_in_at):%H:%M}",
            }
        )
    return JsonResponse({"results": results})


# ---------- Event manager ----------
@role_required("events")
def admin_events(request):
    show, q = request.GET.get("show", "all"), request.GET.get("q", "").strip()
    qs = (
        Event.objects.select_related("space")
        .annotate(n=Count("registrations", filter=~Q(registrations__status="cancelled")))
        .order_by("-start")
    )
    if show != "all":
        qs = qs.filter(status=show)
    if q:
        qs = qs.filter(Q(title__icontains=q) | Q(host_name__icontains=q))
    base = reverse("ticketing:admin_events")
    rows = [
        [
            ui.link(e.title, reverse("ticketing:manage", args=[e.pk])),
            str(e.space),
            ui.when(e.start, "%d %b %H:%M"),
            e.host_name,
            ui.tag(
                e.get_status_display(),
                {"approved": "good", "rejected": "done", "cancelled": "done"}.get(e.status, "warn"),
            ),
            e.n,
        ]
        for e in qs[:300]
    ]
    return ui.page(
        request,
        "Events",
        lede="Every event record, in the full admin.",
        actions=[("Add event", reverse("propose")), ("Open the full admin", reverse("admin:index"))],
        above=format_html(
            '<form method="get" class="filters"><input type="hidden" name="show" value="{}"><input name="q" value="{}" placeholder="Search title or host" aria-label="Search"></form>',
            show,
            q,
        ),
        filters=[
            (label, f"{base}?show={k}", show == k)
            for k, label in [
                ("all", "All"),
                ("approved", "Approved"),
                ("submitted", "Submitted"),
                ("cancelled", "Cancelled"),
            ]
        ],
        cols=[
            ("Title", ""),
            ("Space", ""),
            ("Start", ""),
            ("Host", ""),
            ("Status", ""),
            ("Registered", "num"),
        ],
        rows=rows,
    )


@role_required("events")
def manage(request, pk):
    e = get_object_or_404(Event, pk=pk)
    links = [
        ("Check-in", reverse("ticketing:checkin", args=[pk])),
        ("Attendee list (CSV)", reverse("ticketing:csv", args=[pk])),
        ("Ticket types", reverse("ticketing:types", args=[pk])),
        ("Sales and payout", reverse("ticketing:sales", args=[pk])),
    ]
    try:
        links.append(("Publicity", reverse("publishing:event", args=[pk])))
    except Exception:  # noqa: BLE001
        pass
    if e.status == "approved":
        links.append(("Cancel this event", reverse("ticketing:cancel", args=[pk])))
    below = format_html(
        "<div class='actions'>{}</div>",
        format_html_join("", '<a class="button secondary" href="{}">{}</a>', ((u, t) for t, u in links)),
    )
    regs = e.registrations.exclude(status="cancelled")
    return ui.page(
        request,
        e.title,
        lede=f"{e.when} · {e.space} · {e.host_name}",
        back=(reverse("ticketing:admin_events"), "Events"),
        stats=[
            ("Status", e.get_status_display(), ""),
            (
                "Registered",
                regs.filter(walk_in=False).count(),
                f"of {e.capacity}" if e.capacity else "no limit",
            ),
            ("Arrived", regs.filter(checked_in_at__isnull=False).count(), ""),
            ("Walk-ins", regs.filter(walk_in=True).count(), ""),
        ],
        below=below,
    )


@role_required("events")
def attendance(request):
    events = (
        Event.objects.filter(status__in=["approved", "cancelled"])
        .annotate(
            reg=Count(
                "registrations",
                filter=Q(registrations__walk_in=False) & ~Q(registrations__status="cancelled"),
            ),
            came=Count("registrations", filter=Q(registrations__checked_in_at__isnull=False)),
        )
        .order_by("-start")[:100]
    )
    rows = [
        [
            ui.link(e.title, reverse("ticketing:manage", args=[e.pk])),
            ui.when(e.start, "%d %b"),
            e.reg,
            e.came if e.start < timezone.now() else "—",
            f"{round(100 * e.came / e.reg)}%" if e.reg and e.start < timezone.now() else "—",
            ui.link("CSV", reverse("ticketing:csv", args=[e.pk])),
        ]
        for e in events
    ]
    return ui.page(
        request,
        "Attendance",
        lede="Registered against who came, per event.",
        cols=[
            ("Event", ""),
            ("Date", ""),
            ("Registered", "num"),
            ("Came", "num"),
            ("Show rate", "num"),
            ("", ""),
        ],
        rows=rows,
    )


def _can_see_event(user, event):
    return user.has_role("events") or (user.has_role("host") and event.submitted_by_id == user.pk)


def event_csv(request, pk):
    e = get_object_or_404(Event, pk=pk)
    if not request.user.is_authenticated or not (_can_see_event(request.user, e)):
        return render(request, "403.html", status=403)
    phones = request.user.has_role("events") or setting("hosts_see_phones")
    resp = HttpResponse(attendee_csv(e, phones), content_type="text/csv")
    resp["Content-Disposition"] = f'attachment; filename="attendees-{e.pk}.csv"'
    audit(
        request.user,
        "attendees.exported",
        f"{request.user.display_name} exported attendees of {e.title}",
        target=("event", e.pk),
    )
    return resp


class CancelForm(forms.Form):
    reason = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 3}), label="Reason (shown on the event page)"
    )


@role_required("events")
def cancel_event(request, pk):
    e = get_object_or_404(Event, pk=pk, status="approved")
    form = CancelForm(request.POST or None)
    paid = [o for o in event_orders(e) if o.status == "paid"]
    if request.method == "POST" and form.is_valid():
        e.status, e.decision_reason = "cancelled", form.cleaned_data["reason"]
        e.save(update_fields=["status", "decision_reason"])
        for o in paid:
            request_refund(o, o.amount_kobo - o.refunded_kobo, f"Event cancelled: {e.title}", request.user)
        audit(
            request.user,
            "event.cancelled",
            f"{request.user.display_name} cancelled {e.title}: {e.decision_reason}",
            target=("event", e.pk),
        )
        messages.success(
            request,
            f"{e.title} cancelled. The room is free{', and refunds were started' if paid else ''}. Download contacts to tell everyone.",
        )
        return redirect("ticketing:manage", pk)
    aside = format_html(
        "<dl class='facts'><dt>Event</dt><dd>{}</dd><dt>Registered</dt><dd>{} people</dd><dt>Paid tickets</dt><dd>{}</dd></dl><p class='meta'>After cancelling: <a href='{}'>export contacts (CSV)</a> to message everyone.</p>",
        f"{e.title}, {e.when}",
        e.registrations.exclude(status="cancelled").count(),
        len(paid) or "None",
        reverse("ticketing:csv", args=[pk]),
    )
    return ui.form_page(
        request,
        "Cancel this event?",
        form,
        back=(reverse("ticketing:manage", args=[pk]), e.title),
        submit="Cancel event",
        lede="It leaves the public list, the room is freed, paid tickets are refunded, and you get the attendees' contacts.",
        aside=aside,
    )


# ---------- Hosts (own events only) and event managers ----------
def _host_event(request, pk):
    e = get_object_or_404(Event, pk=pk)
    return e if request.user.is_authenticated and _can_see_event(request.user, e) else None


@role_required("host", "events")
def host_attendees(request, pk):
    if (e := _host_event(request, pk)) is None:
        return render(request, "403.html", status=403)
    q = request.GET.get("q", "").strip()
    regs = e.registrations.exclude(status="cancelled")
    if q:
        regs = regs.filter(Q(name__icontains=q) | Q(phone__icontains=q))
    phones = request.user.has_role("events") or setting("hosts_see_phones")
    rows = [
        [
            r.name,
            (r.phone if phones else "hidden"),
            ui.when(r.created_at, "%d %b"),
            "Arrived" if r.checked_in_at else "—",
        ]
        for r in regs
    ]
    all_regs = e.registrations.exclude(status="cancelled")
    return ui.page(
        request,
        f"Attendees: {e.title}",
        lede=e.when,
        back=(
            reverse("proposal_detail", args=[pk])
            if not request.user.has_role("events")
            else reverse("ticketing:manage", args=[pk]),
            "Back",
        ),
        stats=[
            (
                "Registered",
                all_regs.filter(walk_in=False).count(),
                f"of {e.capacity} places" if e.capacity else "",
            ),
            ("Checked in", all_regs.filter(checked_in_at__isnull=False).count(), ""),
            ("Walk-ins", all_regs.filter(walk_in=True).count(), "added at the door"),
        ],
        actions=[("Export CSV", reverse("ticketing:csv", args=[pk]))],
        above=format_html(
            '<form method="get" class="filters"><input name="q" value="{}" placeholder="Search by name or phone" aria-label="Search"></form>',
            q,
        ),
        cols=[("Name", ""), ("Phone", ""), ("Registered", ""), ("Arrived", "")],
        rows=rows,
        empty="Nobody has registered yet.",
    )


class TicketTypeForm(forms.ModelForm):
    price = forms.IntegerField(min_value=0, label="Price (₦)")

    class Meta:
        model = TicketType
        fields = ["name", "places", "sales_end", "members_only"]
        widgets = {"sales_end": forms.DateTimeInput(attrs={"type": "datetime-local"})}


@role_required("host", "events")
def ticket_types(request, pk):
    if (e := _host_event(request, pk)) is None:
        return render(request, "403.html", status=403)
    form = TicketTypeForm(request.POST or None)
    room = e.capacity or e.space.capacity
    taken = sum(t.places for t in e.ticket_types.all())
    if request.method == "POST" and form.is_valid():
        if room and taken + form.cleaned_data["places"] > room:
            form.add_error("places", f"Totals can't exceed the room's {room} places ({room - taken} left).")
        else:
            t = form.save(commit=False)
            t.event, t.price_kobo = e, form.cleaned_data["price"] * 100
            t.save()
            audit(
                request.user,
                "ticket_type.added",
                f"{request.user.display_name} added {t.name} tickets to {e.title}",
                target=("event", e.pk),
            )
            return redirect("ticketing:types", pk)
    rows = [
        [
            t.name,
            f"₦{t.price_naira:,}" if t.price_kobo else "Free",
            t.places,
            t.sold,
            ui.when(t.sales_end, "%d %b %H:%M") if t.sales_end else "Until it starts",
        ]
        for t in e.ticket_types.all()
    ]
    from django.template.loader import render_to_string

    below = render_to_string("ticketing/type_form.html", {"form": form}, request=request)
    return ui.page(
        request,
        "Ticket types",
        lede=f"{e.title}. Set what people can buy. Totals can't exceed the room's {room or 'unlimited'} places.",
        cols=[("Type", ""), ("Price", "num"), ("Places", "num"), ("Sold", "num"), ("Sales end", "")],
        rows=rows,
        empty="Free registration only.",
        below=below,
    )


@role_required("host", "events")
def sales(request, pk):
    if (e := _host_event(request, pk)) is None:
        return render(request, "403.html", status=403)
    orders = event_orders(e)
    p = host_payout(orders)
    days = [timezone.localdate() - timedelta(days=i) for i in range(6, -1, -1)]
    counts = [sum(1 for o in orders if o.paid_at and timezone.localtime(o.paid_at).date() == d) for d in days]
    top = max(counts + [1])
    bars = format_html_join(
        "",
        '<div class="hour{}"><span class="v">{}</span><i style="height:{}%"></i><span class="meta">{}</span></div>',
        (
            (" now" if i == 6 else "", c, round(100 * c / top), f"{d:%d}")
            for i, (c, d) in enumerate(zip(counts, days, strict=True))
        ),
    )
    below = format_html(
        "<div class='panel'><h2>Tickets sold per day, last 7 days</h2><div class='hours' style='grid-template-columns:repeat(7,1fr)'>{}</div></div><p class='notice' style='margin-top:16px'>Payouts go to your bank account within 3 working days after the event, once CoLab confirms attendance.</p>",
        bars,
    )
    return ui.page(
        request,
        f"Sales: {e.title}",
        lede=e.when,
        stats=[
            ("Ticket sales", ui.naira(p["sales"]), f"{p['count']} tickets"),
            ("Gateway fees", ui.naira(p["fees"]), "Paystack"),
            ("CoLab share", ui.naira(p["share"]), "10%"),
            ("Your payout", ui.naira(p["payout"]), "after the event"),
        ],
        below=below,
    )


# ---------- Members ----------
def my_registrations(user):
    q = Q(user=user)
    if user.phone and (n := normalise_phone(user.phone)):
        q |= Q(phone=n)
    return (
        Registration.objects.filter(q)
        .exclude(status="cancelled")
        .select_related("event__space", "ticket_type")
        .order_by("event__start")
    )


def my_tickets(request):
    if not request.user.is_authenticated:
        return redirect(f"{reverse('login')}?next={request.path}")
    regs = list(my_registrations(request.user))
    now = timezone.now()
    tab = request.GET.get("tab", "upcoming")
    shown = [r for r in regs if (r.event.end >= now) == (tab == "upcoming")]
    first = shown[0] if shown and tab == "upcoming" else None
    return render(
        request,
        "ticketing/my_tickets.html",
        {"regs": shown, "tab": tab, "first": first, "qr": qr_svg(first.reference) if first else ""},
    )


def today_events(request):
    evs = Event.objects.filter(status="approved", start__date=timezone.localdate()).select_related("space")
    if not evs:
        return None
    items = format_html_join(
        "",
        "<li style='padding:12px 0'><strong>{}</strong><br><span class='meta'>{} · {} · {} registered</span></li>",
        ((e.title, e.time_range, e.space, e.registered_count) for e in evs),
    )
    return ("Happening today", format_html("<ul class='event-list'>{}</ul>", items))


TODAY_SECTIONS.append(today_events)
