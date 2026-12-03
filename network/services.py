from django.utils import timezone

from .models import WifiGrant


def expire_grants():
    """Remove access the moment it lapses. Run every few minutes (cron or the router agent)."""
    return WifiGrant.objects.filter(revoked_at__isnull=True, valid_until__lte=timezone.now()).update(
        revoked_at=timezone.now()
    )
