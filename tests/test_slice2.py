"""User Story 2: a host pitches an event and an admin decides."""

from datetime import timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from events.models import Event, Space

pytestmark = pytest.mark.django_db


@pytest.fixture
def space():
    return Space.objects.create(name="Main hall")


@pytest.fixture
def host(django_user_model):
    return django_user_model.objects.create_user(
        username="lily", password="a-long-test-password", role="host", first_name="Lily"
    )


@pytest.fixture
def other_host(django_user_model):
    return django_user_model.objects.create_user(
        username="tunde", password="a-long-test-password", role="host"
    )


@pytest.fixture
def admin_user(django_user_model):
    return django_user_model.objects.create_user(
        username="ada", password="a-long-test-password", role="admin"
    )


@pytest.fixture
def host_client(client, host):
    client.force_login(host)
    return client


@pytest.fixture
def admin_client(client, admin_user):
    client.force_login(admin_user)
    return client


def at(days, hour, minute=0):
    """A Lagos-time datetime `days` from today at hour:minute."""
    day = timezone.localtime() + timedelta(days=days)
    return day.replace(hour=hour, minute=minute, second=0, microsecond=0)


def proposal_form(space, start, end, title="Design Jam"):
    return {
        "title": title,
        "description": "Bring a laptop.",
        "space": space.pk,
        "start": start.strftime("%Y-%m-%dT%H:%M"),
        "end": end.strftime("%Y-%m-%dT%H:%M"),
        "host_name": "Lily",
        "registration_mode": "registration",
    }


def make_event(space, start, end, status=Event.Status.APPROVED, title="Robotics Meetup", submitted_by=None):
    return Event.objects.create(
        title=title,
        description="Bring a laptop.",
        space=space,
        start=start,
        end=end,
        host_name="Lily",
        status=status,
        submitted_by=submitted_by,
    )


# Scenario 1
def test_host_submits_proposal_for_free_slot_and_it_is_not_public(host_client, client, space, host):
    response = host_client.post(reverse("propose"), proposal_form(space, at(3, 10), at(3, 12)))
    assert response.status_code == 302, response.content.decode()[:2000]

    event = Event.objects.get(title="Design Jam")
    assert event.status == Event.Status.SUBMITTED
    assert event.submitted_by == host

    host_client.logout()
    assert "Design Jam" not in client.get(reverse("home")).content.decode()
    assert client.get(reverse("event_detail", args=[event.pk])).status_code == 404


# Scenario 2
def test_host_submitting_a_clashing_slot_is_told_about_the_clash(host_client, space):
    make_event(space, at(3, 9), at(3, 11), title="Robotics Meetup")

    response = host_client.post(reverse("propose"), proposal_form(space, at(3, 10), at(3, 12)))

    assert response.status_code == 200
    page = response.content.decode()
    assert "Robotics Meetup" in page
    assert "another time" in page
    assert not Event.objects.filter(title="Design Jam").exists()


# Scenario 3
def test_admin_approves_proposal_and_it_becomes_public(admin_client, client, space, host, admin_user):
    event = make_event(space, at(3, 10), at(3, 12), status=Event.Status.SUBMITTED, submitted_by=host)

    response = admin_client.post(reverse("review_detail", args=[event.pk]), {"action": "approve"})
    assert response.status_code == 302

    event.refresh_from_db()
    assert event.status == Event.Status.APPROVED
    assert event.decided_by == admin_user
    assert event.decided_at is not None

    admin_client.logout()
    assert "Robotics Meetup" in client.get(reverse("home")).content.decode()


# Scenario 4
@pytest.mark.parametrize(
    ("action", "status"),
    [("reject", Event.Status.REJECTED), ("request_changes", Event.Status.CHANGES_REQUESTED)],
)
def test_reject_or_request_changes_needs_a_reason_the_host_can_see(
    client, space, host, admin_user, action, status
):
    event = make_event(space, at(3, 10), at(3, 12), status=Event.Status.SUBMITTED, submitted_by=host)
    client.force_login(admin_user)

    no_reason = client.post(reverse("review_detail", args=[event.pk]), {"action": action, "reason": " "})
    assert no_reason.status_code == 200
    assert "reason" in no_reason.content.decode().lower()
    event.refresh_from_db()
    assert event.status == Event.Status.SUBMITTED

    with_reason = client.post(
        reverse("review_detail", args=[event.pk]), {"action": action, "reason": "Please move it to Saturday."}
    )
    assert with_reason.status_code == 302
    event.refresh_from_db()
    assert event.status == status
    assert event.decision_reason == "Please move it to Saturday."

    client.force_login(host)
    page = client.get(reverse("proposal_detail", args=[event.pk])).content.decode()
    assert "Please move it to Saturday." in page


# Scenario 5
def test_once_one_proposal_is_approved_the_other_for_the_same_slot_cannot_be(admin_client, space, host):
    first = make_event(space, at(3, 10), at(3, 12), status="submitted", title="Design Jam", submitted_by=host)
    second = make_event(space, at(3, 11), at(3, 13), status="submitted", title="Code Club", submitted_by=host)

    assert (
        admin_client.post(reverse("review_detail", args=[first.pk]), {"action": "approve"}).status_code == 302
    )
    response = admin_client.post(reverse("review_detail", args=[second.pk]), {"action": "approve"})

    assert response.status_code == 200
    assert "Design Jam" in response.content.decode()
    second.refresh_from_db()
    assert second.status == Event.Status.SUBMITTED


# Scenario 6
def test_host_sees_only_their_own_proposals(client, space, host, other_host):
    make_event(space, at(3, 10), at(3, 12), status="submitted", title="Lily Jam", submitted_by=host)
    theirs = make_event(
        space, at(4, 10), at(4, 12), status="submitted", title="Tunde Talk", submitted_by=other_host
    )
    client.force_login(host)

    page = client.get(reverse("my_proposals")).content.decode()
    assert "Lily Jam" in page
    assert "Tunde Talk" not in page
    assert client.get(reverse("proposal_detail", args=[theirs.pk])).status_code == 404


# Supporting rules
def test_host_can_edit_and_resubmit_after_changes_are_requested(host_client, space, host):
    event = make_event(space, at(3, 10), at(3, 12), status=Event.Status.CHANGES_REQUESTED, submitted_by=host)

    response = host_client.post(
        reverse("proposal_edit", args=[event.pk]),
        proposal_form(space, at(5, 10), at(5, 12), title="Moved Jam"),
    )

    assert response.status_code == 302
    event.refresh_from_db()
    assert event.title == "Moved Jam"
    assert event.status == Event.Status.SUBMITTED


def test_host_cannot_edit_a_proposal_waiting_for_review(host_client, space, host):
    event = make_event(space, at(3, 10), at(3, 12), status=Event.Status.SUBMITTED, submitted_by=host)
    assert host_client.get(reverse("proposal_edit", args=[event.pk])).status_code == 404


def test_proposal_in_the_past_or_ending_before_it_starts_is_rejected(host_client, space):
    past = host_client.post(reverse("propose"), proposal_form(space, at(-2, 10), at(-2, 12)))
    backwards = host_client.post(reverse("propose"), proposal_form(space, at(3, 12), at(3, 10)))

    assert past.status_code == 200 and backwards.status_code == 200
    assert not Event.objects.exists()


def test_hosts_cannot_open_the_review_screens(host_client, space, host):
    event = make_event(space, at(3, 10), at(3, 12), status=Event.Status.SUBMITTED, submitted_by=host)

    assert host_client.get(reverse("review_list")).status_code == 403
    assert (
        host_client.post(reverse("review_detail", args=[event.pk]), {"action": "approve"}).status_code == 403
    )
    event.refresh_from_db()
    assert event.status == Event.Status.SUBMITTED


def test_signed_out_visitor_is_sent_to_sign_in_for_proposal_screens(client):
    response = client.get(reverse("my_proposals"))
    assert response.status_code == 302
    assert reverse("login") in response["Location"]


def test_review_list_shows_submitted_proposals_to_admins(admin_client, space, host):
    make_event(space, at(3, 10), at(3, 12), status="submitted", title="Design Jam", submitted_by=host)
    page = admin_client.get(reverse("review_list")).content.decode()
    assert "Design Jam" in page
