from django.urls import path

from . import views

app_name = "access"
urlpatterns = [
    path("visitors/", views.visitors, name="visitors"),
    path("visitors/<int:pk>/pass/", views.visitor_pass, name="pass"),
    path("inside/", views.inside, name="inside"),
]
