from django.urls import path

from . import views

app_name = "courses"
urlpatterns = [
    path("courses/", views.catalogue, name="catalogue"),
    path("courses/<int:pk>/", views.course_page, name="course"),
    path("courses/enrolled/<str:ref>/", views.enrolled, name="enrolled"),
    path("certificates/<str:code>/", views.certificate, name="certificate"),
    path("manage/courses/", views.staff_list, name="staff_list"),
    path("manage/courses/new/", views.edit, name="new"),
    path("manage/courses/<int:pk>/", views.edit, name="edit"),
    path("manage/cohorts/<int:pk>/", views.cohort, name="cohort"),
    path("manage/sessions/<int:pk>/", views.session_attendance, name="attendance"),
    path("manage/enrolments/", views.enrolments, name="enrolments"),
    path("me/courses/", views.my_courses, name="mine"),
]
