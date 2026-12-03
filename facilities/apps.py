from django.apps import AppConfig
from django.db.models.signals import post_migrate


class FacilitiesConfig(AppConfig):
    name = "facilities"
    verbose_name = "Facilities and calendar"

    def ready(self):
        from .db_guards import on_post_migrate

        post_migrate.connect(on_post_migrate, sender=self)
