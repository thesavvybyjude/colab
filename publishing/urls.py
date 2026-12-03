from django.urls import path

from . import views

app_name = "publishing"
urlpatterns = [
    path("", views.home, name="home"),
    path("templates/", views.templates, name="templates"),
    path("approvals/", views.approvals, name="approvals"),
    path("schedule/", views.schedule, name="schedule"),
    path("event/<int:pk>/", views.for_event, name="event"),
    path("course/<int:pk>/", views.for_course, name="course"),
    path("<int:pk>/", views.open_pub, name="open"),
    path("<int:pk>/<str:size>.svg", views.svg_file, name="svg"),
]
