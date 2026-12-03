"""Module 002 Membership."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from access.services import enter
from events.models import Event, Space
from membership.models import Membership, MembershipPlan, active_membership
from membership.services import expire_and_remind, join, pause, resume
from payments.models import Order
from registrations.models import Registration
from ticketing.models import TicketType

pytestmark = pytest.mark.django_db


@pytest.fixture
def flex():
    return MembershipPlan.objects.create(
        name="Flex desk",
        kind="desk",
        price_kobo=2_500_000,
        period_days=30,
        desk_days=12,
        description="12 days a month",
    )


def pay(client, order):
    client.post(reverse("payments:test_checkout", args=[order.reference]), {"pay": "1"})
    return client.get(reverse("payments:done", args=[order.reference]))


def test_a_visitor_picks_a_plan_and_becomes_a_member_after_paying(client, flex):
    resp = client.post(
        reverse("membership:plans"),
        {"plan": flex.pk, "name": "Amaka Obi", "phone": "0803 123 4567", "email": ""},
    )
    order = Order.objects.get()
    assert resp.url == reverse("payments:start", args=[order.reference])
    m = Membership.objects.get()
    assert m.status == "pending"
    done = pay(client, order)
    m.refresh_from_db()
    assert m.status == "active" and m.days_left == 29 and done.url.startswith("/membership/welcome/")
    assert m.user.has_role("member")


def test_renewing_extends_the_end_date(client, flex, make_user):
    amaka = make_user("amaka", "member", phone="+2348031234567")
    _, o = join(flex, amaka)
    pay(client, o)
    m = Membership.objects.get()
    first_end = m.ends
    _, o2 = join(flex, amaka)
    pay(client, o2)
    m.refresh_from_db()
    assert m.ends == first_end + timedelta(days=30) and Membership.objects.count() == 1


def test_desk_days_count_once_per_day(client, flex, make_user):
    amaka = make_user("amaka", "member")
    _, o = join(flex, amaka)
    pay(client, o)
    enter("Amaka", "member", user=amaka)
    from access.models import AccessSession

    AccessSession.objects.update(exited_at=timezone.now())
    enter("Amaka", "member", user=amaka)
    assert Membership.objects.get().desk_days_left == 11


def test_pause_moves_the_end_date(client, flex, make_user):
    amaka = make_user("amaka", "member")
    _, o = join(flex, amaka)
    pay(client, o)
    m = Membership.objects.get()
    end = m.ends
    pause(m, amaka)
    Membership.objects.filter(pk=m.pk).update(paused_on=timezone.localdate() - timedelta(days=5))
    m.refresh_from_db()
    resume(m, amaka)
    assert m.ends == end + timedelta(days=5)


def test_expiry_and_reminders(flex, make_user):
    u1, u2 = make_user("a"), make_user("b")
    today = timezone.localdate()
    Membership.objects.create(
        user=u1, plan=flex, status="active", starts=today - timedelta(days=40), ends=today - timedelta(days=1)
    )
    Membership.objects.create(
        user=u2, plan=flex, status="active", starts=today - timedelta(days=25), ends=today + timedelta(days=3)
    )
    seen = []
    assert expire_and_remind(seen.append) == (1, 1)
    assert expire_and_remind(seen.append) == (0, 0)


def test_member_tickets_need_an_active_membership(client, flex, make_user, login):
    hall = Space.objects.create(name="Hall")
    start = timezone.now() + timedelta(days=2)
    e = Event.objects.create(
        title="Members' breakfast",
        description="x",
        space=hall,
        start=start,
        end=start + timedelta(hours=1),
        host_name="CoLab",
        status="approved",
        capacity=20,
    )
    tt = TicketType.objects.create(event=e, name="Member", price_kobo=0, places=10, members_only=True)
    amaka = make_user("amaka", "member")
    c = login(amaka)
    c.post(
        reverse("ticketing:buy", args=[e.pk]),
        {"ticket_type": tt.pk, "name": "Amaka", "phone": "0803 123 4567"},
    )
    assert not Registration.objects.exists()
    _, o = join(flex, amaka)
    pay(c, o)
    assert active_membership(amaka)
    c.post(
        reverse("ticketing:buy", args=[e.pk]),
        {"ticket_type": tt.pk, "name": "Amaka", "phone": "0803 123 4567"},
    )
    assert Registration.objects.count() == 1


def test_members_list_is_for_finance_and_reception_only(make_user, login):
    assert login(make_user("samuel", "finance")).get(reverse("membership:members")).status_code == 200
    assert login(make_user("lily", "host")).get(reverse("membership:members")).status_code == 403
