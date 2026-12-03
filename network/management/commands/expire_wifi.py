from django.core.management.base import BaseCommand

from network.services import expire_grants


class Command(BaseCommand):
    help = "Remove Wi-Fi codes that have expired. Run every few minutes."

    def handle(self, *args, **opts):
        self.stdout.write(f"{expire_grants()} removed")
