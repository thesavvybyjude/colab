from datetime import timedelta

from django.core.management.base import BaseCommand
from django.utils import timezone

from payments.services import expire_holds, reconcile


class Command(BaseCommand):
    help = "Nightly: release expired seat holds and reconcile yesterday's gateway payments."

    def handle(self, *args, **opts):
        self.stdout.write(f"{expire_holds()} holds released")
        run = reconcile(timezone.localdate() - timedelta(days=1))
        self.stdout.write(
            f"{run.day}: {run.matched} matched, {len(run.mismatches)} mismatches, {run.manual} manual"
        )
