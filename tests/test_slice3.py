"""User Story 3: a visitor registers for an event."""

import threading
from datetime import timedelta

import pytest
from django.db import IntegrityError, connection, transaction
from django.urls import reverse
from django.utils import timezone

from events.models import Event, Space
from registrations.models import Registration
from registrations.phone import normalise_phone
from registrations.services import register

pytestmark = pytest.mark.django_db


@pytest.fixture
def space():
    return Space.objects.create(name="Main hall")


def at(days, hour, minute=0):
    day = timezone.localtime() + timedelta(days=days)
    return day.replace(hour=hour, minute=minute, second=0, microsecond=0)


def make_event(space, capacity=None, mode=Event.RegistrationMode.REGISTRATION, **extra):
    fields = {
        "title": "Design Jam",
        "description": "Bring a laptop.",
        "space": space,
        "start": at(3, 10),
        "end": at(3, 12),
        "host_name": "Lily",
        "status": Event.Status.APPROVED,
        "registration_mode": mode,
        "capacity": capacity,
    }
    fields.update(extra)
    return Event.objects.create(**fields)


def sign_up(client, event, name="Amaka Obi", phone="0803 123 4567", email=""):
    return client.post(
        reverse("register", args=[event.pk]), {"name": name, "phone": phone, "email": email}, follow=True
    )


# Scenario 1
def test_visitor_with_free_places_registers_and_gets_a_unique_reference(client, space):
    event = make_event(space, capacity=10)

    first = sign_up(client, event, name="Amaka Obi", phone="08031234567")
    second = sign_up(client, event, name="Tunde Bello", phone="08099998888")

    assert first.status_code == second.status_code == 200
    refs = list(Registration.objects.filter(event=event).values_list("reference", flat=True))
    assert len(refs) == 2 and len(set(refs)) == 2
    amaka = Registration.objects.get(name="Amaka Obi")
    page = first.content.decode()
    assert amaka.reference in page
    assert "Design Jam" in page
    assert amaka.phone == "+2348031234567"


# Scenario 2
def test_event_at_capacity_shows_full_and_no_form(client, space):
    event = make_event(space, capacity=1)
    sign_up(client, event, phone="08031234567")

    page = client.get(reverse("event_detail", args=[event.pk])).content.decode()

    assert "Full" in page
    assert 'name="phone"' not in page
    late = sign_up(client, event, name="Late Comer", phone="08055555555")
    assert "Full" in late.content.decode()
    assert Registration.objects.filter(event=event).count() == 1


def test_spec_independent_test_capacity_two_three_visitors(client, space):
    event = make_event(space, capacity=2)
    sign_up(client, event, name="A One", phone="08010000001")
    sign_up(client, event, name="B Two", phone="08010000002")
    third = sign_up(client, event, name="C Three", phone="08010000003")

    assert Registration.objects.filter(event=event).count() == 2
    assert "Full" in third.content.decode()


# Scenario 3: the guarantee lives in the database, so prove it there on every backend...
def test_database_refuses_more_registrations_than_capacity(space):
    event = make_event(space, capacity=1)
    register(event, name="First", phone="08010000001")
    with pytest.raises(IntegrityError), transaction.atomic():
        Event.objects.filter(pk=event.pk).update(registered_count=2)


def test_a_stale_view_of_free_places_still_cannot_overbook(space):
    """Two requests both saw one place left; the second to write must lose."""
    event = make_event(space, capacity=1)
    stale_copy = Event.objects.get(pk=event.pk)  # loaded before anyone registered

    assert register(event, name="First", phone="08010000001").created
    outcome = register(stale_copy, name="Second", phone="08010000002")

    assert outcome.full and not outcome.created
    assert Registration.objects.filter(event=event).count() == 1


# ...and with real simultaneous requests on PostgreSQL (CI), where requests truly run in parallel.
@pytest.mark.django_db(transaction=True)
def test_two_visitors_submitting_at_the_last_place_only_one_succeeds(space):
    if connection.vendor != "postgresql":
        pytest.skip("Needs a database that runs transactions in parallel; CI runs this on PostgreSQL.")
    event = make_event(space, capacity=1)
    start = threading.Barrier(2)
    results = []

    def attempt(phone):
        start.wait()
        try:
            results.append(register(Event.objects.get(pk=event.pk), name="Racer", phone=phone).created)
        finally:
            connection.close()

    threads = [threading.Thread(target=attempt, args=(p,)) for p in ("08010000001", "08010000002")]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert sorted(results) == [False, True]
    assert Registration.objects.filter(event=event).count() == 1


# Scenario 4
def test_same_phone_again_shows_existing_registration_without_duplicate(client, space):
    event = make_event(space, capacity=10)
    sign_up(client, event, name="Amaka Obi", phone="0803 123 4567")
    existing = Registration.objects.get()

    again = sign_up(client, event, name="Amaka O.", phone="+234 803 123 4567")

    assert Registration.objects.filter(event=event).count() == 1
    page = again.content.decode()
    assert existing.reference in page
    assert "already registered" in page


def test_database_refuses_two_registrations_for_one_phone(space):
    event = make_event(space)
    Registration.objects.create(event=event, name="A", phone="+2348031234567", reference="CLB-AAAAAA")
    with pytest.raises(IntegrityError), transaction.atomic():
        Registration.objects.create(event=event, name="B", phone="+2348031234567", reference="CLB-BBBBBB")


# Scenario 5
def test_open_attendance_event_shows_no_registration_form(client, space):
    event = make_event(space, mode=Event.RegistrationMode.OPEN)

    page = client.get(reverse("event_detail", args=[event.pk])).content.decode()
    assert 'name="phone"' not in page
    assert "Open to all" in page

    sign_up(client, event)
    assert not Registration.objects.exists()


# Supporting rules
@pytest.mark.parametrize(
    "raw",
    ["08031234567", "0803 123 4567", "+234 803 123 4567", "2348031234567", "+234-803-123-4567", "8031234567"],
)
def test_local_and_international_formats_are_the_same_number(raw):
    assert normalise_phone(raw) == "+2348031234567"


@pytest.mark.parametrize("raw", ["", "12345", "phone", "080312345678901234"])
def test_bad_phone_numbers_are_rejected(raw):
    assert normalise_phone(raw) is None


def test_bad_phone_shows_an_error_and_saves_nothing(client, space):
    event = make_event(space, capacity=10)
    response = sign_up(client, event, phone="12345")
    assert "phone number" in response.content.decode().lower()
    assert not Registration.objects.exists()


def test_no_capacity_means_no_limit(client, space):
    event = make_event(space, capacity=None)
    for n in range(5):
        sign_up(client, event, name=f"Person {n}", phone=f"0801000000{n}")
    assert Registration.objects.filter(event=event).count() == 5


def test_ended_or_unapproved_events_take_no_registrations(client, space):
    ended = make_event(space, start=at(-2, 10), end=at(-2, 12), title="Past")
    pending = make_event(
        space, status=Event.Status.SUBMITTED, title="Pending", start=at(5, 10), end=at(5, 12)
    )

    sign_up(client, ended)
    assert (
        client.post(reverse("register", args=[pending.pk]), {"name": "A", "phone": "08031234567"}).status_code
        == 404
    )
    assert not Registration.objects.exists()


def test_capacity_cannot_be_lowered_below_registrations(space):
    event = make_event(space, capacity=3)
    register(event, name="A", phone="08010000001")
    register(event, name="B", phone="08010000002")
    event.refresh_from_db()

    event.capacity = 1
    with pytest.raises(Exception, match="already registered"):
        event.full_clean()
