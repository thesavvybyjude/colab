from django.core.management.base import BaseCommand

from membership.services import expire_and_remind


class Command(BaseCommand):
    help = "Daily: expire lapsed memberships and remind people whose plan ends within 7 days."

    def handle(self, *args, **opts):
        try:
            from comms.services import notify_membership_expiring as notify
        except ImportError:
            notify = None
        expired, reminded = expire_and_remind(notify)
        self.stdout.write(f"{expired} expired, {reminded} reminded")
