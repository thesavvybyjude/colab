from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models

# Every staff role in Hub OS. The ops manager is the super admin and passes every role check.
ROLES = [
    ("ops", "Ops manager"),
    ("events", "Event manager"),
    ("reception", "Reception"),
    ("courses", "Course coordinator"),
    ("media", "Media and comms"),
    ("finance", "Finance"),
    ("network", "IT and network"),
    ("host", "Host"),
    ("member", "Member"),
]
ROLE_LABELS = dict(ROLES)


class User(AbstractUser):
    """A person with a CoLab account. The public never needs one."""

    class Role(models.TextChoices):
        # The v1 primary role. Extra roles come from RoleGrant, so one person can hold several.
        ADMIN = "admin", "Admin"
        HOST = "host", "Host"
        MEMBER = "member", "Member"

    role = models.CharField(max_length=10, choices=Role.choices, default=Role.HOST)
    phone = models.CharField(max_length=20, blank=True)

    @property
    def roles(self):
        if not hasattr(self, "_roles"):
            base = {"admin": {"ops", "events"}, "host": {"host"}, "member": {"member"}}.get(self.role, set())
            granted = set(self.role_grants.values_list("role", flat=True)) if self.pk else set()
            self._roles = base | granted | ({"ops"} if self.is_superuser else set())
        return self._roles

    def has_role(self, *keys):
        """True when the person holds any of these roles. The ops manager holds every role."""
        return self.is_active and ("ops" in self.roles or any(k in self.roles for k in keys))

    @property
    def is_ops(self):
        return self.has_role("ops")

    @property
    def is_colab_admin(self):
        """May review and decide events (the v1 admin, now the event manager)."""
        return self.role == self.Role.ADMIN or self.is_superuser or self.has_role("events")

    @property
    def is_hub_staff(self):
        return bool(self.roles - {"member", "host"}) or self.is_superuser

    @property
    def display_name(self):
        return self.get_full_name() or self.username

    @property
    def initials(self):
        parts = (self.get_full_name() or self.username).split()
        return "".join(p[0] for p in parts[:2]).upper()

    def role_labels(self):
        order = [k for k, _ in ROLES]
        return [ROLE_LABELS[r] for r in sorted(self.roles, key=order.index) if r in ROLE_LABELS]

    def save(self, *args, **kwargs):
        # Admin-site access follows the ops role both ways.
        self.is_staff = self.role == self.Role.ADMIN or self.is_superuser
        update_fields = kwargs.get("update_fields")
        if update_fields is not None and "role" in update_fields:
            kwargs["update_fields"] = {*update_fields, "is_staff"}
        super().save(*args, **kwargs)


class RoleGrant(models.Model):
    """One extra role held by one person. Changes go through a second admin's approval."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="role_grants")
    role = models.CharField(max_length=12, choices=ROLES)
    granted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["user", "role"], name="one_grant_per_role")]

    def __str__(self):
        return f"{self.user} · {ROLE_LABELS.get(self.role, self.role)}"
