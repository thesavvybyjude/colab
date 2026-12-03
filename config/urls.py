from django.conf import settings
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import include, path

from events import views as event_views
from reception import views as reception_views
from registrations import views as registration_views

admin.site.site_header = "CoLab admin"
admin.site.site_title = "CoLab admin"
admin.site.index_title = "Manage CoLab Jos"

urlpatterns = [
    path("", event_views.home, name="home"),
    path("events/<int:pk>/", event_views.event_detail, name="event_detail"),
    path("events/<int:pk>/register/", registration_views.register_view, name="register"),
    path("events/<int:pk>/registered/<str:reference>/", registration_views.registered, name="registered"),
    path("start/", event_views.after_login, name="after_login"),
    path("proposals/", event_views.my_proposals, name="my_proposals"),
    path("proposals/new/", event_views.propose, name="propose"),
    path("proposals/<int:pk>/", event_views.proposal_detail, name="proposal_detail"),
    path("proposals/<int:pk>/edit/", event_views.proposal_edit, name="proposal_edit"),
    path("review/", event_views.review_list, name="review_list"),
    path("review/<int:pk>/", event_views.review_detail, name="review_detail"),
    path("healthz", event_views.healthz, name="healthz"),
    path("login/", auth_views.LoginView.as_view(), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("hub/", include("hub.urls")),
    path("calendar/", include("facilities.urls")),
    path("desk/", include("access.urls")),
    path("inquiries/", include("reception.urls")),
    path("network/", include("network.urls")),
    path("ask/", reception_views.ask, name="ask"),
    path("", include("payments.urls")),
    path("", include("ticketing.urls")),
    path("", include("membership.urls")),
    path("", include("courses.urls")),
    path("", include("comms.urls")),
    path("publicity/", include("publishing.urls")),
    path("reports/", include("reports.urls")),
    path("me/", include("accounts.urls")),
    path("admin/", admin.site.urls),
]

if settings.DEBUG:
    from django.conf.urls.static import static

    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
