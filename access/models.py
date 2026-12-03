import secrets
from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone


class VisitorPass(models.Model):
    """A paper or phone pass for someone visiting for something other than an event."""

    class Purpose(models.TextChoices):
        MEETING = "meeting", "Meeting a member"
        TOUR = "tour", "Hub tour"
        INTERVIEW = "interview", "Interview"
        DELIVERY = "delivery", "Delivery"
        OTHER = "other", "Something else"

    name = models.CharField(max_length=200)
    phone = models.CharField(max_length=20, blank=True)
    purpose = models.CharField(max_length=12, choices=Purpose.choices, default=Purpose.MEETING)
    visiting = models.CharField(max_length=200, blank=True, help_text="Host or person visiting")
    code = models.CharField(max_length=10, unique=True)
    valid_until = models.DateTimeField()
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now)

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = "V-" + "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(5))
        if not self.valid_until:
            self.valid_until = timezone.now() + timedelta(hours=8)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.code})"


class AccessSession(models.Model):
    """One person inside the building, from entry to exit."""

    class Kind(models.TextChoices):
        MEMBER = "member", "Member"
        VISITOR = "visitor", "Visitor"
        GUEST = "guest", "Event guest"
        STAFF = "staff", "Staff"

    name = models.CharField(max_length=200)
    kind = models.CharField(max_length=10, choices=Kind.choices)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    visitor_pass = models.ForeignKey(
        VisitorPass, null=True, blank=True, on_delete=models.SET_NULL, related_name="sessions"
    )
    registration = models.ForeignKey(
        "registrations.Registration",
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="sessions",
    )
    entered_at = models.DateTimeField(default=timezone.now)
    exited_at = models.DateTimeField(null=True, blank=True)
    entered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    exit_note = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-entered_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(exited_at__isnull=True) | models.Q(exited_at__gte=models.F("entered_at")),
                name="exit_after_entry",
            ),
        ]

    @property
    def inside(self):
        return self.exited_at is None

    def __str__(self):
        return f"{self.name} ({self.get_kind_display()})"
