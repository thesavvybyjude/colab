"""Module 009 Communications."""

import pytest
from django.core import mail
from django.urls import reverse

from comms.models import Campaign, Notification, Suppression
from comms.services import audience, send, unsubscribe_url
from hub.models import Approval
from hub.services import NotAllowed, decide
from payments.gateways import Verified
from payments.models import Order
from payments.services import confirm

pytestmark = pytest.mark.django_db


@pytest.fixture
def subscribers(make_user):
    from comms.models import Preference

    for name in ["ruth", "musa"]:
        u = make_user(name, email=f"{name}@example.com")
        Preference.objects.create(user=u, newsletter=True)


def test_receipts_go_out_at_once():
    o = Order.objects.create(
        kind="other",
        description="Desk day",
        amount_kobo=250000,
        buyer_name="Ruth",
        buyer_email="ruth@example.com",
    )
    confirm(o.reference, Verified(True, 250000, 0, "1"), "test")
    assert Notification.objects.filter(kind="receipt").count() == 1 and len(mail.outbox) == 1


def test_bulk_mail_waits_for_someone_else_then_skips_the_unsubscribed(make_user, login, subscribers):
    kemi, ada = make_user("kemi", "media"), make_user("ada", "events")
    Suppression.objects.create(email="musa@example.com", reason="unsubscribe")
    c = login(kemi)
    c.post(
        reverse("comms:new"),
        {"name": "December", "subject": "What's on in December", "audience": "newsletter", "body": "Hello"},
    )
    camp = Campaign.objects.get()
    c.post(
        reverse("comms:campaign", args=[camp.pk]),
        {
            "name": "December",
            "subject": "What's on in December",
            "audience": "newsletter",
            "body": "Hello",
            "action": "submit",
        },
    )
    camp.refresh_from_db()
    assert camp.status == "pending" and not mail.outbox
    with pytest.raises(NotAllowed):
        decide(camp.approval, kemi, True)
    decide(camp.approval, ada, True)
    camp.refresh_from_db()
    assert camp.status == "sent" and camp.sent_count == 1 and mail.outbox[0].to == ["ruth@example.com"]
    assert "Stop these emails" in mail.outbox[0].body


def test_unsubscribe_link_works_and_is_tamper_proof(client, subscribers):
    url = unsubscribe_url("ruth@example.com").split("example", 1)[-1]
    path = url[url.index("/unsubscribe/") :]
    client.post(path)
    assert "ruth@example.com" not in audience("newsletter")
    assert client.get("/unsubscribe/not-a-real-token/").status_code == 400


def test_transactional_mail_still_reaches_unsubscribed_people():
    Suppression.objects.create(email="ruth@example.com", reason="unsubscribe")
    assert send("receipt", "ruth@example.com", "Receipt", "x") is not None
    assert send("campaign", "ruth@example.com", "News", "x", bulk=True) is None


def test_email_screens_are_for_media(make_user, login):
    assert login(make_user("kemi", "media")).get(reverse("comms:campaigns")).status_code == 200
    assert login(make_user("samuel", "finance")).get(reverse("comms:campaigns")).status_code == 403
    assert Approval.objects.count() == 0
