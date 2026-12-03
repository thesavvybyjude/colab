from datetime import timedelta

from django.conf import settings
from django.db import models
from django.utils import timezone


class MembershipPlan(models.Model):
    class Kind(models.TextChoices):
        DESK = "desk", "Desk"
        COMMUNITY = "community", "Community"
        STUDENT = "student", "Student"

    name = models.CharField(max_length=80)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    price_kobo = models.PositiveBigIntegerField()
    period_days = models.PositiveIntegerField(default=30)
    desk_days = models.PositiveIntegerField(
        null=True, blank=True, help_text="Desk days per period; empty means every day"
    )
    description = models.CharField(max_length=300)
    active = models.BooleanField(default=True)

    class Meta:
        ordering = ["price_kobo"]

    def __str__(self):
        return self.name

    @property
    def price_naira(self):
        return self.price_kobo // 100

    @property
    def price_label(self):
        return f"₦{self.price_kobo // 100:,}" if self.price_kobo else "Free"


class Membership(models.Model):
    """One person on one plan for one period at a time. Renewing extends the end date."""

    class Status(models.TextChoices):
        PENDING = "pending", "Waiting for payment"
        ACTIVE = "active", "Active"
        PAUSED = "paused", "Paused"
        EXPIRED = "expired", "Expired"

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="memberships")
    plan = models.ForeignKey(MembershipPlan, on_delete=models.PROTECT, related_name="memberships")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    starts = models.DateField(null=True, blank=True)
    ends = models.DateField(null=True, blank=True)
    desk_days_used = models.PositiveIntegerField(default=0)
    last_desk_day = models.DateField(null=True, blank=True)
    paused_on = models.DateField(null=True, blank=True)
    reminded_on = models.DateField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["user"],
                condition=models.Q(status__in=["active", "paused"]),
                name="one_live_membership_per_person",
            ),
        ]

    def __str__(self):
        return f"{self.user} · {self.plan}"

    @property
    def days_left(self):
        return max((self.ends - timezone.localdate()).days, 0) if self.ends else 0

    @property
    def desk_days_left(self):
        return None if self.plan.desk_days is None else max(self.plan.desk_days - self.desk_days_used, 0)

    def activate_period(self):
        today = timezone.localdate()
        start = self.ends + timedelta(days=1) if self.ends and self.ends >= today else today
        self.starts = self.starts or start
        self.ends = start + timedelta(days=self.plan.period_days - 1)
        if not self.ends or start == today or self.status != self.Status.ACTIVE:
            self.desk_days_used = 0
        self.status = self.Status.ACTIVE


def active_membership(user):
    if not getattr(user, "pk", None):
        return None
    return (
        Membership.objects.filter(user=user, status="active", ends__gte=timezone.localdate())
        .select_related("plan")
        .first()
    )
