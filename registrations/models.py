from django.db import models

from events.models import Event


class Registration(models.Model):
    """One person's place at an event. Visitors register without an account."""

    event = models.ForeignKey(Event, on_delete=models.PROTECT, related_name="registrations")
    name = models.CharField(max_length=200)
    phone = models.CharField(max_length=20, help_text="Stored as +<country code><number>.")
    email = models.EmailField(blank=True)
    reference = models.CharField(max_length=12, unique=True)
    walk_in = models.BooleanField(default=False)
    checked_in_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["event", "phone"],
                name="one_registration_per_phone_per_event",
                violation_error_message="This phone number is already registered for this event.",
            )
        ]

    def __str__(self):
        return f"{self.name} ({self.reference})"
