from django.conf import settings
from django.db import models
from django.utils import timezone

from events.models import Space


class Resource(models.Model):
    """Gear or desks that can be booked: projectors, speakers, flex desks."""

    name = models.CharField(max_length=100, unique=True)
    kind = models.CharField(max_length=20, choices=[("gear", "Gear"), ("desk", "Desk")], default="gear")

    def __str__(self):
        return self.name


class Booking(models.Model):
    """A room (and optionally gear) held for a time. Approved events and course sessions book rooms too."""

    class Source(models.TextChoices):
        MANUAL = "manual", "Booking"
        COURSE = "course", "Course session"
        MAINTENANCE = "maintenance", "Maintenance"

    space = models.ForeignKey(Space, on_delete=models.PROTECT, related_name="bookings")
    resource = models.ForeignKey(
        Resource, null=True, blank=True, on_delete=models.PROTECT, related_name="bookings"
    )
    title = models.CharField(max_length=200)
    start = models.DateTimeField()
    end = models.DateTimeField()
    source = models.CharField(max_length=12, choices=Source.choices, default=Source.MANUAL)
    status = models.CharField(
        max_length=10, choices=[("confirmed", "Confirmed"), ("cancelled", "Cancelled")], default="confirmed"
    )
    booked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["start"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(end__gt=models.F("start")), name="booking_end_after_start"
            )
        ]
        # No two confirmed bookings overlap in one space: exclusion constraint (PostgreSQL) or triggers (SQLite).

    def __str__(self):
        return f"{self.title} · {self.space}"


class ClosedDay(models.Model):
    """A day the hub (or one space) is closed: holidays, maintenance."""

    date = models.DateField()
    space = models.ForeignKey(
        Space, null=True, blank=True, on_delete=models.CASCADE, help_text="Empty means the whole hub"
    )
    reason = models.CharField(max_length=200)

    class Meta:
        ordering = ["date"]

    def __str__(self):
        return f"{self.date}: {self.reason}"
