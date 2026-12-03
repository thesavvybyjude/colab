from django.urls import path

from . import views

app_name = "ticketing"
urlpatterns = [
    path("me/tickets/", views.my_tickets, name="my_tickets"),
    path("events/<int:pk>/buy/", views.buy_view, name="buy"),
    path("ticket/<str:ref>/", views.ticket, name="ticket"),
    path("ticket/<str:ref>/calendar.ics", views.ticket_ics, name="ics"),
    path("ticket/<str:ref>/change/", views.ticket_change, name="change"),
    path("desk/checkin/", views.checkin_pick, name="checkin_pick"),
    path("desk/checkin/<int:pk>/", views.checkin, name="checkin"),
    path("desk/checkin/<int:pk>/walk-in/", views.walk_in, name="walkin"),
    path("desk/scan/", views.scanner, name="scanner"),
    path("desk/scan/sync/", views.scan, name="scan"),
    path("manage/events/", views.admin_events, name="admin_events"),
    path("manage/events/<int:pk>/", views.manage, name="manage"),
    path("manage/events/<int:pk>/cancel/", views.cancel_event, name="cancel"),
    path("manage/attendance/", views.attendance, name="attendance"),
    path("events/<int:pk>/attendees.csv", views.event_csv, name="csv"),
    path("hosting/<int:pk>/attendees/", views.host_attendees, name="attendees"),
    path("hosting/<int:pk>/tickets/", views.ticket_types, name="types"),
    path("hosting/<int:pk>/sales/", views.sales, name="sales"),
]
