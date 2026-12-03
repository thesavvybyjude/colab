from django.urls import path

from . import views

app_name = "hub"
urlpatterns = [
    path("today/", views.today, name="today"),
    path("people/", views.people, name="people"),
    path("people/invite/", views.invite, name="invite"),
    path("people/<int:pk>/", views.person, name="person"),
    path("approvals/", views.approvals, name="approvals"),
    path("audit/", views.audit_log, name="audit"),
    path("settings/", views.hub_settings, name="settings"),
]
