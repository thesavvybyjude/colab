import secrets

from django.conf import settings
from django.db import models
from django.utils import timezone

NETWORKS = [
    ("staff", "CoLab-Staff"),
    ("member", "CoLab-Members"),
    ("guest", "CoLab-Guest"),
    ("event", "CoLab-Event"),
]


class NetworkPolicy(models.Model):
    """Who gets which Wi-Fi and when access ends. No browsing data is ever stored, only totals."""

    network = models.CharField(max_length=10, choices=NETWORKS, unique=True)
    who = models.CharField(max_length=120)
    access_ends = models.CharField(max_length=120)
    on_checkin = models.BooleanField(default=False, help_text="Give a code when someone checks in")
    remove_on_expiry = models.BooleanField(default=True)

    def __str__(self):
        return self.get_network_display()


class Device(models.Model):
    mac = models.CharField(max_length=17, unique=True, help_text="Shown as the last 5 characters only")
    name = models.CharField(max_length=100, blank=True)
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="devices"
    )
    network = models.CharField(max_length=10, choices=NETWORKS)
    known = models.BooleanField(default=False)
    blocked = models.BooleanField(default=False)
    first_seen = models.DateTimeField(default=timezone.now)
    last_seen = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-last_seen"]

    @property
    def mac_tail(self):
        return self.mac[-5:].upper()

    def __str__(self):
        return self.name or f"Device {self.mac_tail}"


class WifiGrant(models.Model):
    """A Wi-Fi code for one person on one network, removed when it expires."""

    network = models.CharField(max_length=10, choices=NETWORKS)
    person = models.CharField(max_length=200)
    code = models.CharField(max_length=12)
    visitor_pass = models.ForeignKey(
        "access.VisitorPass", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    valid_until = models.DateTimeField()
    revoked_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    def save(self, *args, **kwargs):
        if not self.code:
            self.code = (
                "".join(secrets.choice("ABCDEFGHJKMNPQRSTUVWXYZ23456789") for _ in range(4))
                + "-"
                + "".join(secrets.choice("23456789") for _ in range(3))
            )
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.person} · {self.get_network_display()}"

    @property
    def active(self):
        return self.revoked_at is None and self.valid_until > timezone.now()


class HealthSample(models.Model):
    """Totals from one access point at one moment. Never what anyone browsed."""

    at = models.DateTimeField(default=timezone.now, db_index=True)
    access_point = models.CharField(max_length=60)
    devices = models.PositiveIntegerField()
    bandwidth_pct = models.PositiveSmallIntegerField()
    up = models.BooleanField(default=True)

    class Meta:
        ordering = ["-at"]

    def __str__(self):
        return f"{self.access_point} {self.at:%H:%M}"
