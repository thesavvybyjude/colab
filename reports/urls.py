from django.urls import path

from . import views

app_name = "reports"
urlpatterns = [
    path("", views.home, name="home"),
    path("<str:key>.csv", views.download, name="download"),
    path("announce/<int:pk>/", views.announce, name="announce"),
]
