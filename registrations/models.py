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
    status = models.CharField(
        max_length=10,
        choices=[("confirmed", "Confirmed"), ("held", "Held while paying"), ("cancelled", "Cancelled")],
        default="confirmed",
    )
    ticket_type = models.ForeignKey(
        "ticketing.TicketType", null=True, blank=True, on_delete=models.PROTECT, related_name="registrations"
    )
    order = models.ForeignKey(
        "payments.Order", null=True, blank=True, on_delete=models.SET_NULL, related_name="registrations"
    )
    user = models.ForeignKey(
        "accounts.User", null=True, blank=True, on_delete=models.SET_NULL, related_name="registrations"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["event", "phone"],
                condition=~models.Q(status="cancelled"),
                name="one_registration_per_phone_per_event",
                violation_error_message="This phone number is already registered for this event.",
            )
        ]

    def __str__(self):
        return f"{self.name} ({self.reference})"
