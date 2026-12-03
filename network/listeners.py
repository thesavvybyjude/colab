from datetime import timedelta

from django.dispatch import receiver
from django.utils import timezone

from hub import bus

from .models import NetworkPolicy, WifiGrant


def _policy(net):
    return NetworkPolicy.objects.filter(network=net).first()


@receiver(bus.visitor_signed_in)
def give_guest_wifi(sender, visitor_pass, **kwargs):
    p = _policy("guest")
    if p is None or p.on_checkin:
        WifiGrant.objects.create(
            network="guest",
            person=visitor_pass.name,
            visitor_pass=visitor_pass,
            valid_until=visitor_pass.valid_until,
        )


@receiver(bus.presence_entered)
def give_event_wifi(sender, session, **kwargs):
    if session.kind != "guest":
        return
    p = _policy("event")
    if p is None or p.on_checkin:
        ev = session.registration.event if session.registration_id else None
        until = ev.end + timedelta(minutes=30) if ev else timezone.now() + timedelta(hours=4)
        WifiGrant.objects.create(network="event", person=session.name, valid_until=until)


@receiver(bus.presence_exited)
def remove_on_exit(sender, session, **kwargs):
    if session.visitor_pass_id:
        WifiGrant.objects.filter(visitor_pass_id=session.visitor_pass_id, revoked_at__isnull=True).update(
            revoked_at=timezone.now()
        )
