from django.urls import path

from . import views

app_name = "reception"
urlpatterns = [
    path("", views.inquiries, name="inquiries"),
    path("new/", views.new_inquiry, name="new"),
    path("<int:pk>/", views.inquiry, name="inquiry"),
]
