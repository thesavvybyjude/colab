from django.apps import AppConfig


class TicketingConfig(AppConfig):
    name = "ticketing"
    verbose_name = "Events and ticketing"

    def ready(self):
        from . import listeners  # noqa: F401
