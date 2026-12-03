"""Layer 2 modules: 007 Facilities, 005 Access + occupancy, 006 Reception + inquiries, 011 Network ops."""

import json
from datetime import timedelta

import pytest
from django.db import IntegrityError, transaction
from django.urls import reverse
from django.utils import timezone

from access.models import AccessSession
from access.services import close_missed_checkouts, enter, headcount, sign_in_visitor
from events.models import Event, Space
from facilities.models import Booking, ClosedDay
from facilities.services import Clash, book
from hub.services import set_setting
from network.models import Device, WifiGrant
from reception.models import Inquiry

pytestmark = pytest.mark.django_db


def at(days, hour):
    return (timezone.localtime() + timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)


@pytest.fixture
def lab():
    return Space.objects.create(name="Build lab")


# ---- 007 Facilities ----
def test_a_booking_that_clashes_with_an_approved_event_is_refused(lab):
    Event.objects.create(
        title="Flutter Study Group",
        description="x",
        space=lab,
        start=at(2, 15),
        end=at(2, 17),
        host_name="L",
        status="approved",
    )
    with pytest.raises(Clash, match="Flutter Study Group"):
        book(lab, at(2, 16), at(2, 18), "Robotics workshop")


def test_the_database_refuses_overlapping_bookings(lab):
    book(lab, at(3, 10), at(3, 12), "Team meeting")
    with pytest.raises(IntegrityError), transaction.atomic():
        Booking.objects.create(space=lab, start=at(3, 11), end=at(3, 13), title="Sneaky")


def test_closed_days_block_bookings(lab):
    ClosedDay.objects.create(date=at(4, 9).date(), reason="Public holiday")
    with pytest.raises(Clash, match="Public holiday"):
        book(lab, at(4, 10), at(4, 11), "Anything")


def test_calendar_shows_events_and_bookings_to_event_manager_not_finance(make_user, login, lab):
    book(lab, at(0, 18), at(0, 19), "Maintenance check", source="maintenance")
    assert (
        "Maintenance check"
        in login(make_user("ada", "events")).get(reverse("facilities:calendar")).content.decode()
    )
    assert login(make_user("samuel", "finance")).get(reverse("facilities:calendar")).status_code == 403


# ---- 005 Access ----
def test_headcount_and_safe_limit(make_user, login):
    set_setting("safe_occupancy", 2)
    blessing = make_user("blessing", "reception")
    for n in ["A", "B", "C"]:
        enter(n, "member", by=blessing)
    assert headcount()["total"] == 3
    assert "Over the safe limit" in login(blessing).get(reverse("access:inside")).content.decode()


def test_visitor_sign_in_prints_a_pass_with_guest_wifi(make_user, login):
    c = login(make_user("blessing", "reception"))
    resp = c.post(
        reverse("access:visitors"),
        {"name": "Emeka Okafor", "phone": "", "purpose": "tour", "visiting": "Blessing"},
    )
    page = c.get(resp.url).content.decode()
    grant = WifiGrant.objects.get()
    assert "Emeka Okafor" in page and grant.code in page and grant.network == "guest"


def test_signing_a_visitor_out_removes_their_wifi(make_user):
    b = make_user("blessing", "reception")
    vp = sign_in_visitor("Zainab", "", "interview", "Ada", b)
    from access.services import leave

    leave(vp.sessions.get(), b)
    assert not WifiGrant.objects.get().active


def test_missed_checkouts_are_closed_and_audited(make_user):
    b = make_user("blessing", "reception")
    s = enter("Late Leaver", "member", by=b)
    AccessSession.objects.filter(pk=s.pk).update(entered_at=timezone.now() - timedelta(days=1))
    assert close_missed_checkouts(b) == 1
    from hub.models import AuditLog

    assert AuditLog.objects.filter(action="presence.fixed").exists()


# ---- 006 Reception ----
def test_anyone_can_ask_without_an_account_and_reception_sees_it(client, make_user, login):
    client.post(
        reverse("ask"),
        {"name": "Daniel Pam", "phone": "0803 111 2222", "topic": "membership", "question": "Team of 4?"},
    )
    i = Inquiry.objects.get()
    assert i.phone == "+2348031112222" and i.follow_up_on
    c = login(make_user("blessing", "reception"))
    assert "Daniel Pam" in c.get(reverse("reception:inquiries")).content.decode()
    c.post(reverse("reception:inquiry", args=[i.pk]), {"convert": "member"})
    i.refresh_from_db()
    assert i.status == "done" and i.converted_user.phone == "+2348031112222"


def test_hosts_cant_read_inquiries(make_user, login):
    assert login(make_user("lily", "host")).get(reverse("reception:inquiries")).status_code == 403


# ---- 011 Network ----
def test_router_agent_must_send_the_token(client, monkeypatch):
    monkeypatch.setenv("NETWORK_INGEST_TOKEN", "s3cret")
    body = json.dumps(
        {
            "samples": [{"ap": "Main hall AP", "devices": 28, "bandwidth_pct": 70}],
            "devices": [{"mac": "AA:BB:CC:DD:9F:21", "network": "staff"}],
        }
    )
    assert client.post(reverse("network:ingest"), body, content_type="application/json").status_code == 403
    r = client.post(
        reverse("network:ingest"), body, content_type="application/json", HTTP_AUTHORIZATION="Bearer s3cret"
    )
    assert r.status_code == 200 and Device.objects.get().mac_tail == "9F:21"


def test_unknown_staff_device_can_be_blocked_and_only_it_sees_network(make_user, login):
    d = Device.objects.create(mac="aa:bb:cc:dd:9f:21", network="staff")
    c = login(make_user("peter", "network"))
    assert "Unknown device" in c.get(reverse("network:devices")).content.decode()
    c.post(reverse("network:devices"), {"device": d.pk, "action": "block"})
    d.refresh_from_db()
    assert d.blocked
    assert login(make_user("blessing", "reception")).get(reverse("network:health")).status_code == 403


def test_network_models_hold_no_browsing_data():
    fields = {f.name for m in (Device, WifiGrant) for f in m._meta.get_fields()}
    assert not fields & {"url", "domain", "history", "visited"}
