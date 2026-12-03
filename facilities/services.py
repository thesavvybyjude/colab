from django.db import IntegrityError, transaction
from django.utils import timezone

from events.models import Event, Space

from .models import Booking, ClosedDay


class Clash(Exception):
    def __init__(self, message):
        super().__init__(message)
        self.message = message


def find_clash(space, start, end, exclude_booking=None, exclude_event=None):
    """What already holds this room at this time: an approved event, a booking or a closed day."""
    ev = Event.objects.filter(space=space, status="approved", start__lt=end, end__gt=start)
    if exclude_event:
        ev = ev.exclude(pk=exclude_event.pk)
    if e := ev.first():
        return f"Clashes with “{e.title}” in {space} ({e.when})."
    bk = Booking.objects.filter(space=space, status="confirmed", start__lt=end, end__gt=start)
    if exclude_booking:
        bk = bk.exclude(pk=exclude_booking.pk)
    if b := bk.first():
        s, f = timezone.localtime(b.start), timezone.localtime(b.end)
        return f"{space} is booked for “{b.title}” ({s:%a %d %b %H:%M}–{f:%H:%M})."
    days = {timezone.localtime(start).date(), timezone.localtime(end).date()}
    if (
        c := ClosedDay.objects.filter(date__in=days).filter(space__isnull=True).first()
        or ClosedDay.objects.filter(date__in=days, space=space).first()
    ):
        return f"Closed on {c.date:%a %d %b}: {c.reason}."
    return None


def book(space, start, end, title, by=None, source=Booking.Source.MANUAL, resource=None):
    """Book a room, refusing anything that clashes. Locks the space row so two bookings can't race."""
    with transaction.atomic():
        Space.objects.select_for_update().get(pk=space.pk)
        if msg := find_clash(space, start, end):
            raise Clash(msg)
        try:
            with transaction.atomic():
                return Booking.objects.create(
                    space=space,
                    start=start,
                    end=end,
                    title=title,
                    booked_by=by,
                    source=source,
                    resource=resource,
                )
        except IntegrityError as e:
            raise Clash(f"{space} was just booked by someone else for that time.") from e
