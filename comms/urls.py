from django.urls import path

from . import views

app_name = "comms"
urlpatterns = [
    path("manage/email/", views.campaigns, name="campaigns"),
    path("manage/email/new/", views.campaign, name="new"),
    path("manage/email/<int:pk>/", views.campaign, name="campaign"),
    path("manage/audiences/", views.audiences, name="audiences"),
    path("unsubscribe/<str:token>/", views.unsubscribe, name="unsubscribe"),
    path("me/notifications/", views.preferences, name="preferences"),
]
