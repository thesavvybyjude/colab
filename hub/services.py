"""Audit, approvals and settings: the shared core every module calls."""

from django.db import transaction
from django.utils import timezone

from .models import Approval, AuditLog, HubSetting

SETTINGS = {
    # key: (default, type, label, help)
    "hub_name": ("CoLab Jos", str, "Hub name", ""),
    "safe_occupancy": (120, int, "Safe occupancy limit", "Most people inside the building at once"),
    "refund_second_approval": (20000, int, "Refund limit before a second approval (₦)", ""),
    "seat_hold_minutes": (15, int, "Seat hold during checkout (minutes)", ""),
    "audit_retention_months": (12, int, "Audit log retention (months)", ""),
    "hosts_see_phones": (True, bool, "Hosts can see attendee phone numbers", "Only for their own events"),
    "walkins_exceed_capacity": (
        False,
        bool,
        "Walk-ins can exceed capacity",
        "Needs an admin each time when off",
    ),
}


def setting(key):
    default, kind, *_ = SETTINGS[key]
    row = HubSetting.objects.filter(key=key).first()
    if row is None:
        return default
    if kind is bool:
        return row.value == "1"
    return kind(row.value)


def set_setting(key, value, actor=None):
    old = setting(key)
    stored = ("1" if value else "0") if SETTINGS[key][1] is bool else str(value)
    HubSetting.objects.update_or_create(key=key, defaults={"value": stored})
    if old != value:
        audit(
            actor,
            "setting.changed",
            f"Changed {SETTINGS[key][2].lower()}",
            target=("setting", key),
            before={"value": old},
            after={"value": value},
        )


def audit(actor, action, summary, target=None, before=None, after=None):
    t_type, t_id = target if target else ("", "")
    return AuditLog.objects.create(
        actor=actor if getattr(actor, "pk", None) else None,
        actor_name=getattr(actor, "display_name", "") or "System",
        action=action,
        summary=summary[:300],
        target_type=t_type,
        target_id=str(t_id),
        before=before,
        after=after,
    )


# Handlers run when an approval is approved. Modules register theirs at import time.
HANDLERS = {}


def on_approve(kind):
    def wrap(fn):
        HANDLERS[kind] = fn
        return fn

    return wrap


def request_approval(kind, requested_by, title, detail="", payload=None):
    a = Approval.objects.create(
        kind=kind, requested_by=requested_by, title=title, detail=detail, payload=payload or {}
    )
    audit(
        requested_by,
        "approval.requested",
        f"{requested_by.display_name} asked for approval: {title}",
        target=("approval", a.pk),
    )
    return a


class NotAllowed(Exception):
    pass


def decide(approval, user, approve, note=""):
    """Approve or decline. The requester can't decide (the database also refuses it)."""
    if approval.status != Approval.Status.PENDING:
        raise NotAllowed("Already decided.")
    if approval.requested_by_id == user.pk:
        raise NotAllowed("You asked for this, so someone else has to decide.")
    with transaction.atomic():
        approval.status = Approval.Status.APPROVED if approve else Approval.Status.DECLINED
        approval.decided_by, approval.decided_at, approval.note = user, timezone.now(), note
        approval.save()
        if approve and approval.kind in HANDLERS:
            HANDLERS[approval.kind](approval, user)
        verb = "approved" if approve else "declined"
        audit(
            user,
            f"approval.{verb}",
            f"{user.display_name} {verb} {approval.title}",
            target=("approval", approval.pk),
        )
    return approval
