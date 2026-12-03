from django.apps import AppConfig
from django.db.models.signals import post_migrate


class HubConfig(AppConfig):
    name = "hub"
    verbose_name = "Hub OS core"

    def ready(self):
        from . import handlers  # noqa: F401  (registers approval handlers)
        from .db_guards import on_post_migrate

        post_migrate.connect(on_post_migrate, dispatch_uid="hub_guards")
