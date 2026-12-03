from django.db.models import F
from django.db.models.signals import post_delete
from django.dispatch import receiver

from events.models import Event

from .models import Registration


@receiver(post_delete, sender=Registration)
def free_the_place(sender, instance, **kwargs):
    """A deleted registration gives its place back, so the count stays true."""
    if not instance.walk_in:
        Event.objects.filter(pk=instance.event_id, registered_count__gt=0).update(
            registered_count=F("registered_count") - 1
        )
