"""Module 008 Courses."""

from datetime import datetime, time, timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from courses.models import Attendance, Cohort, Course, Enrolment
from courses.services import Clash, Full, add_session, enrol, finish_cohort
from events.models import Event, Space
from facilities.models import Booking
from payments.models import Order

pytestmark = pytest.mark.django_db


@pytest.fixture
def cohort():
    lab = Space.objects.create(name="Build lab")
    c = Course.objects.create(
        title="AI Engineering",
        summary="Build with LLMs",
        description="x",
        price_kobo=12_000_000,
        instalments=True,
        published=True,
    )
    today = timezone.localdate()
    return Cohort.objects.create(
        course=c,
        name="Cohort 3",
        starts=today + timedelta(days=7),
        ends=today + timedelta(days=60),
        capacity=2,
        space=lab,
    )


def at(days, hour):
    return datetime.combine(
        timezone.localdate() + timedelta(days=days), time(hour), timezone.get_current_timezone()
    )


def test_a_session_books_the_room_and_a_clash_stops_it(cohort):
    s = add_session(cohort, 1, "Tools and function calling", at(8, 18), at(8, 20))
    assert s.booking.source == "course" and Booking.objects.count() == 1
    Event.objects.create(
        title="Robotics",
        description="x",
        space=cohort.space,
        start=at(9, 18),
        end=at(9, 20),
        host_name="X",
        status="approved",
    )
    with pytest.raises(Clash):
        add_session(cohort, 2, "Agents", at(9, 19), at(9, 21))


def test_enrolment_never_overfills_a_cohort(cohort):
    enrol(cohort, "A", "0803 000 0001")
    enrol(cohort, "B", "0803 000 0002")
    with pytest.raises(Full):
        enrol(cohort, "C", "0803 000 0003")


def test_instalments_pay_half_then_the_balance(client, cohort):
    client.post(
        reverse("courses:course", args=[cohort.course.pk]),
        {"cohort": cohort.pk, "name": "Kemi Ade", "phone": "0803 111 0000", "instalment": "on"},
    )
    o = Order.objects.get()
    assert o.amount_kobo == 6_000_000
    client.post(reverse("payments:test_checkout", args=[o.reference]), {"pay": "1"})
    client.get(reverse("payments:done", args=[o.reference]))
    e = Enrolment.objects.get()
    assert e.status == "active" and e.owes_kobo == 6_000_000


def test_completion_rule_issues_certificates_only_to_those_who_qualify(make_user, cohort):
    cohort.course.price_kobo = 0
    cohort.course.save()
    sessions = [add_session(cohort, i, f"S{i}", at(-10 + i, 18), at(-10 + i, 20)) for i in range(1, 5)]
    good, _ = enrol(cohort, "Good", "0803 000 0001")
    poor, _ = enrol(cohort, "Poor", "0803 000 0002")
    for i, s in enumerate(sessions):
        Attendance.objects.create(session=s, enrolment=good, present=True)
        Attendance.objects.create(session=s, enrolment=poor, present=i == 0)
    done = finish_cohort(cohort, make_user("jude", "courses"))
    assert [e.name for e in done] == ["Good"]
    good.refresh_from_db()
    assert good.certificate_code and good.status == "completed"
    assert (
        "Good"
        in __import__("django.test", fromlist=["Client"])
        .Client()
        .get(reverse("courses:certificate", args=[good.certificate_code]))
        .content.decode()
    )


def test_coordinator_screens_are_for_the_courses_role(make_user, login, cohort):
    assert (
        login(make_user("jude", "courses")).get(reverse("courses:cohort", args=[cohort.pk])).status_code
        == 200
    )
    assert (
        login(make_user("kemi", "media")).get(reverse("courses:cohort", args=[cohort.pk])).status_code == 403
    )


def test_students_see_their_own_progress(make_user, login, cohort):
    enrol(cohort, "Amaka", "0803 123 4567")
    amaka = make_user("amaka", "member", phone="+2348031234567")
    assert "AI Engineering" in login(amaka).get(reverse("courses:mine")).content.decode()
