from django.urls import path

from . import views

app_name = "network"
urlpatterns = [
    path("", views.health, name="health"),
    path("devices/", views.devices, name="devices"),
    path("wifi/", views.wifi, name="wifi"),
    path("ingest/", views.ingest, name="ingest"),
]
