from django.conf import settings
from django.db import models
from django.utils import timezone


class Preference(models.Model):
    """What a person agreed to hear about. Confirmations and receipts are always sent."""

    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="comms_pref")
    event_news = models.BooleanField(default=True, verbose_name="New events at CoLab")
    course_news = models.BooleanField(default=True, verbose_name="New courses and cohorts")
    newsletter = models.BooleanField(default=False, verbose_name="Monthly newsletter")
    reminders = models.BooleanField(default=True, verbose_name="Reminders before things I signed up for")

    def __str__(self):
        return f"Preferences of {self.user}"


class Suppression(models.Model):
    """Addresses that must never get bulk mail again: unsubscribed or bounced."""

    email = models.EmailField(unique=True)
    reason = models.CharField(max_length=20, choices=[("unsubscribe", "Unsubscribed"), ("bounce", "Bounced")])
    at = models.DateTimeField(default=timezone.now)

    def __str__(self):
        return self.email


class Campaign(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PENDING = "pending", "Waiting for approval"
        SENT = "sent", "Sent"
        DECLINED = "declined", "Declined"

    name = models.CharField(max_length=120)
    subject = models.CharField(max_length=200)
    body = models.TextField(help_text="Plain text. Each email ends with an unsubscribe link.")
    audience = models.CharField(max_length=40)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    approval = models.ForeignKey(
        "hub.Approval", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    sent_at = models.DateTimeField(null=True, blank=True)
    sent_count = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return self.name


class Notification(models.Model):
    """Every message the hub sent, to whom and why."""

    kind = models.CharField(max_length=30)
    to_email = models.EmailField(blank=True)
    to_phone = models.CharField(max_length=20, blank=True)
    subject = models.CharField(max_length=200)
    body = models.TextField()
    campaign = models.ForeignKey(
        Campaign, null=True, blank=True, on_delete=models.SET_NULL, related_name="notifications"
    )
    status = models.CharField(max_length=10, default="sent")
    at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-at"]

    def __str__(self):
        return f"{self.kind} → {self.to_email or self.to_phone}"
