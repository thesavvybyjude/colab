from django.utils import timezone

from hub import bus
from hub.services import audit, setting

from .models import AccessSession, VisitorPass


def inside_now():
    return AccessSession.objects.filter(exited_at__isnull=True)


def headcount():
    qs = inside_now()
    by = {k: qs.filter(kind=k).count() for k, _ in AccessSession.Kind.choices}
    return {"total": sum(by.values()), "by": by, "limit": setting("safe_occupancy")}


def enter(name, kind, by=None, user=None, visitor_pass=None, registration=None):
    open_ = AccessSession.objects.filter(exited_at__isnull=True)
    if registration and (s := open_.filter(registration=registration).first()):
        return s
    if user and (s := open_.filter(user=user).first()):
        return s
    s = AccessSession.objects.create(
        name=name, kind=kind, entered_by=by, user=user, visitor_pass=visitor_pass, registration=registration
    )
    bus.presence_entered.send(AccessSession, session=s)
    return s


def leave(session, by=None, note=""):
    if session.exited_at is None:
        session.exited_at, session.exit_note = timezone.now(), note
        session.save(update_fields=["exited_at", "exit_note"])
        bus.presence_exited.send(AccessSession, session=session)
    return session


def sign_in_visitor(name, phone, purpose, visiting, by):
    vp = VisitorPass.objects.create(name=name, phone=phone, purpose=purpose, visiting=visiting, created_by=by)
    enter(name, AccessSession.Kind.VISITOR, by=by, visitor_pass=vp)
    bus.visitor_signed_in.send(VisitorPass, visitor_pass=vp)
    audit(
        by,
        "visitor.signed_in",
        f"{by.display_name} signed in {name} ({vp.get_purpose_display().lower()})",
        target=("visitor_pass", vp.pk),
    )
    return vp


def close_missed_checkouts(by):
    """Close sessions left open from before today. Every fix is audited."""
    start_of_day = timezone.localtime().replace(hour=0, minute=0, second=0, microsecond=0)
    stale = list(inside_now().filter(entered_at__lt=start_of_day))
    for s in stale:
        leave(s, by, note="Missed check-out, closed by staff")
    if stale:
        audit(
            by,
            "presence.fixed",
            f"{by.display_name} closed {len(stale)} missed check-out{'s' if len(stale) != 1 else ''}",
        )
    return len(stale)
