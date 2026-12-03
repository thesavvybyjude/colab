from django.urls import path

from . import views

app_name = "facilities"
urlpatterns = [
    path("", views.calendar, name="calendar"),
    path("book/", views.new_booking, name="book"),
    path("closed/", views.closed_day, name="closed"),
]
