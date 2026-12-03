import secrets

from django.conf import settings
from django.db import models
from django.utils import timezone


def new_order_ref():
    return "HUB-" + "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(8))


class Order(models.Model):
    """Anything sold at the hub. Amounts are kobo. An order is paid only after the server verifies it."""

    class Kind(models.TextChoices):
        TICKET = "ticket", "Event ticket"
        COURSE = "course", "Course fee"
        MEMBERSHIP = "membership", "Membership"
        OTHER = "other", "Other"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        PAID = "paid", "Paid"
        FAILED = "failed", "Failed"
        EXPIRED = "expired", "Expired"
        REFUNDED = "refunded", "Refunded"

    class Method(models.TextChoices):
        PAYSTACK = "paystack", "Paystack"
        FLUTTERWAVE = "flutterwave", "Flutterwave"
        CASH = "cash", "Cash"
        POS = "pos", "POS terminal"
        TRANSFER = "transfer", "Bank transfer"
        TEST = "test", "Test gateway"

    reference = models.CharField(max_length=20, unique=True, default=new_order_ref)
    kind = models.CharField(max_length=12, choices=Kind.choices)
    description = models.CharField(max_length=200)
    amount_kobo = models.PositiveBigIntegerField()
    fees_kobo = models.PositiveBigIntegerField(default=0)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    method = models.CharField(max_length=12, choices=Method.choices, default=Method.PAYSTACK)
    buyer_name = models.CharField(max_length=200)
    buyer_phone = models.CharField(max_length=20, blank=True)
    buyer_email = models.EmailField(blank=True)
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="orders"
    )
    item_type = models.CharField(max_length=30, blank=True)
    item_id = models.CharField(max_length=40, blank=True)
    payee = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name="+",
        help_text="Host paid out after the event",
    )
    created_at = models.DateTimeField(default=timezone.now)
    expires_at = models.DateTimeField(null=True, blank=True)
    paid_at = models.DateTimeField(null=True, blank=True)
    gateway_ref = models.CharField(max_length=60, blank=True)
    logged_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    receipt = models.FileField(upload_to="receipts/", blank=True)
    needs_confirmation = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=models.Q(amount_kobo__gt=0), name="order_amount_positive")
        ]

    def __str__(self):
        return f"{self.reference} · {self.description}"

    @property
    def refunded_kobo(self):
        return sum(r.amount_kobo for r in self.refunds.filter(status="paid"))


class LedgerEntry(models.Model):
    """Append-only money record (the database refuses updates and deletes). Corrections are new entries."""

    class Type(models.TextChoices):
        CHARGE = "charge", "Charge"
        FEE = "fee", "Gateway fee"
        REFUND = "refund", "Refund"
        PAYOUT = "payout", "Payout to host"
        CASH = "cash", "Cash or POS"
        CORRECTION = "correction", "Correction"

    at = models.DateTimeField(default=timezone.now)
    order = models.ForeignKey(Order, null=True, blank=True, on_delete=models.PROTECT, related_name="ledger")
    type = models.CharField(max_length=12, choices=Type.choices)
    amount_kobo = models.BigIntegerField(help_text="Positive in, negative out")
    memo = models.CharField(max_length=200, blank=True)

    class Meta:
        ordering = ["-at", "-id"]

    def __str__(self):
        return f"{self.type} {self.amount_kobo}"


class WebhookEvent(models.Model):
    """Every gateway webhook, stored before processing. One gateway event is processed once."""

    provider = models.CharField(max_length=20)
    event_id = models.CharField(max_length=80)
    kind = models.CharField(max_length=60)
    reference = models.CharField(max_length=60, blank=True)
    payload = models.JSONField()
    received_at = models.DateTimeField(default=timezone.now)
    processed_at = models.DateTimeField(null=True, blank=True)
    result = models.CharField(max_length=200, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["provider", "event_id"], name="one_webhook_per_event")]

    def __str__(self):
        return f"{self.provider} {self.kind} {self.reference}"


class Refund(models.Model):
    class Status(models.TextChoices):
        REQUESTED = "requested", "Needs approval"
        APPROVED = "approved", "Approved"
        PAID = "paid", "Refunded"
        DECLINED = "declined", "Declined"

    order = models.ForeignKey(Order, on_delete=models.PROTECT, related_name="refunds")
    amount_kobo = models.PositiveBigIntegerField()
    reason = models.CharField(max_length=300)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.REQUESTED)
    requested_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    approval = models.ForeignKey(
        "hub.Approval", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Refund {self.amount_kobo} on {self.order.reference}"


class ReconciliationRun(models.Model):
    at = models.DateTimeField(default=timezone.now)
    day = models.DateField()
    matched = models.PositiveIntegerField(default=0)
    manual = models.PositiveIntegerField(default=0)
    mismatches = models.JSONField(default=list)
    resolved = models.BooleanField(default=False)

    class Meta:
        ordering = ["-at"]

    def __str__(self):
        return f"Reconciliation {self.day}"
