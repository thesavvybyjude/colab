from django.apps import AppConfig


class NetworkConfig(AppConfig):
    name = "network"
    verbose_name = "IT and network"

    def ready(self):
        from . import listeners  # noqa: F401
