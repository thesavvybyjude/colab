from datetime import datetime, time, timedelta

from django import forms
from django.contrib import messages
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone

from events.models import Event, Space
from hub import ui
from hub.access import role_required
from hub.services import audit

from .models import Booking, ClosedDay, Resource
from .services import Clash, book


class BookingForm(forms.Form):
    title = forms.CharField(max_length=200)
    space = forms.ModelChoiceField(Space.objects.all())
    resource = forms.ModelChoiceField(Resource.objects.all(), required=False, label="Gear (optional)")
    start = forms.DateTimeField(
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")
    )
    end = forms.DateTimeField(
        widget=forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")
    )
    maintenance = forms.BooleanField(required=False, label="This is maintenance")

    def clean(self):
        d = super().clean()
        if d.get("start") and d.get("end") and d["end"] <= d["start"]:
            raise forms.ValidationError("End must be after start.")
        return d


class ClosedDayForm(forms.ModelForm):
    class Meta:
        model = ClosedDay
        fields = ["date", "space", "reason"]
        widgets = {"date": forms.DateInput(attrs={"type": "date"})}


def _week_start(request):
    try:
        d = datetime.strptime(request.GET.get("week", ""), "%Y-%m-%d").date()
    except ValueError:
        d = timezone.localdate()
    return d - timedelta(days=d.weekday())


@role_required("events", "courses", "host", "reception")
def calendar(request):
    monday = _week_start(request)
    days = [monday + timedelta(days=i) for i in range(7)]
    tz = timezone.get_current_timezone()
    start, end = (
        datetime.combine(monday, time.min, tz),
        datetime.combine(monday + timedelta(days=7), time.min, tz),
    )
    events = Event.objects.filter(status="approved", start__lt=end, end__gt=start).select_related("space")
    bookings = Booking.objects.filter(status="confirmed", start__lt=end, end__gt=start).select_related(
        "space"
    )
    closed = ClosedDay.objects.filter(date__in=days)
    grid = []
    for sp in Space.objects.all():
        row = {"space": sp, "cells": []}
        for d in days:
            items = []
            for c in closed:
                if c.date == d and c.space_id in (None, sp.pk):
                    items.append({"text": f"Closed: {c.reason}", "kind": "closed"})
            for e in events:
                if e.space_id == sp.pk and timezone.localtime(e.start).date() == d:
                    items.append({"text": f"{e.title} {timezone.localtime(e.start):%H:%M}", "kind": "event"})
            for b in bookings:
                if b.space_id == sp.pk and timezone.localtime(b.start).date() == d:
                    items.append({"text": f"{b.title} {timezone.localtime(b.start):%H:%M}", "kind": b.source})
            row["cells"].append(items)
        grid.append(row)
    can_book = request.user.has_role("events", "courses")
    return render(
        request,
        "facilities/calendar.html",
        {
            "days": days,
            "grid": grid,
            "can_book": can_book,
            "today": timezone.localdate(),
            "prev": (monday - timedelta(days=7)).isoformat(),
            "next": (monday + timedelta(days=7)).isoformat(),
        },
    )


@role_required("events", "courses")
def new_booking(request):
    form = BookingForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            b = book(
                d["space"],
                d["start"],
                d["end"],
                d["title"],
                request.user,
                Booking.Source.MAINTENANCE if d["maintenance"] else Booking.Source.MANUAL,
                d["resource"],
            )
        except Clash as e:
            form.add_error(None, e.message)
        else:
            audit(
                request.user,
                "booking.confirmed",
                f"{request.user.display_name} booked {b.space} for {b.title}",
                target=("booking", b.pk),
            )
            messages.success(request, f"{b.space} booked.")
            return redirect("facilities:calendar")
    return ui.form_page(
        request,
        "Book a room",
        form,
        back=(reverse("facilities:calendar"), "Hub calendar"),
        lede="Clashes with events, other bookings and closed days are caught before it's saved.",
        submit="Book",
    )


@role_required("events")
def closed_day(request):
    form = ClosedDayForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        c = form.save()
        audit(
            request.user,
            "closed_day.added",
            f"{request.user.display_name} closed {c.space or 'the hub'} on {c.date}: {c.reason}",
        )
        messages.success(request, "Closed day added.")
        return redirect("facilities:calendar")
    return ui.form_page(
        request, "Close a day", form, back=(reverse("facilities:calendar"), "Hub calendar"), submit="Close it"
    )
