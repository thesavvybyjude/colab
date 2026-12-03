from django.urls import path

from . import views

app_name = "membership"
urlpatterns = [
    path("membership/", views.plans, name="plans"),
    path("membership/welcome/<str:ref>/", views.welcome, name="welcome"),
    path("me/membership/", views.mine, name="mine"),
    path("finance/members/", views.members, name="members"),
    path("finance/members/plan/", views.new_plan, name="new_plan"),
]
