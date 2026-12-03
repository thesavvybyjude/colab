from django.db.models import F
from django.dispatch import receiver
from django.utils import timezone

from accounts.models import RoleGrant
from hub import bus
from hub.services import audit

from .models import Membership


@receiver(bus.payment_confirmed)
def activate(sender, order, **kwargs):
    if order.item_type != "membership":
        return
    m = Membership.objects.select_related("plan", "user").get(pk=order.item_id)
    m.activate_period()
    m.save()
    RoleGrant.objects.get_or_create(user=m.user, role="member")
    audit(
        None,
        "membership.activated",
        f"{m.user.display_name} is on {m.plan.name} until {m.ends:%d %b %Y}",
        target=("membership", m.pk),
    )
    bus.membership_activated.send(Membership, membership=m)


@receiver(bus.presence_entered)
def count_desk_day(sender, session, **kwargs):
    """A member's first entry on a day uses one desk day."""
    if not session.user_id:
        return
    today = timezone.localdate()
    Membership.objects.filter(user_id=session.user_id, status="active").exclude(last_desk_day=today).update(
        desk_days_used=F("desk_days_used") + 1, last_desk_day=today
    )
