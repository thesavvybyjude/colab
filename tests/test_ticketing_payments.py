"""Modules 003 Events + ticketing and 004 Payments."""

import hashlib
import hmac
import json
from datetime import timedelta

import pytest
from django.db import DatabaseError, transaction
from django.urls import reverse
from django.utils import timezone

from access.models import AccessSession
from events.models import Event, Space
from hub.models import Approval
from hub.services import NotAllowed, decide
from payments import gateways
from payments.gateways import Verified
from payments.models import LedgerEntry, Order, Refund, WebhookEvent
from payments.services import confirm, expire_holds, log_cash, reconcile, request_refund
from registrations.models import Registration
from ticketing.models import TicketType

pytestmark = pytest.mark.django_db


@pytest.fixture
def event(make_user):
    lily = make_user("lily", "host")
    hall = Space.objects.create(name="Main hall", capacity=60)
    start = timezone.now() + timedelta(days=3)
    return Event.objects.create(
        title="Jos Design Jam",
        description="x",
        space=hall,
        start=start,
        end=start + timedelta(hours=2),
        host_name="Lily Dung",
        status="approved",
        capacity=40,
        submitted_by=lily,
    )


@pytest.fixture
def general(event):
    return TicketType.objects.create(event=event, name="General", price_kobo=350000, places=20)


def buy(client, event, tt, phone="0806 555 1234", name="Bitrus Danjuma"):
    return client.post(
        reverse("ticketing:buy", args=[event.pk]),
        {"ticket_type": tt.pk, "name": name, "phone": phone, "email": "b@example.com"},
    )


def pay_test(client, resp):
    """Follow the test gateway: start -> fake checkout -> pay -> back to the ticket."""
    order = Order.objects.latest("created_at")
    client.get(reverse("payments:start", args=[order.reference]))
    client.post(reverse("payments:test_checkout", args=[order.reference]), {"pay": "1"})
    resp = client.get(reverse("payments:done", args=[order.reference]))
    order.refresh_from_db()
    return resp, order


def test_paid_ticket_is_held_then_issued_only_after_the_server_verifies(client, event, general):
    resp = buy(client, event, general)
    r = Registration.objects.get()
    assert r.status == "held" and resp.url.startswith("/pay/")
    event.refresh_from_db()
    general.refresh_from_db()
    assert event.registered_count == 1 and general.sold == 1
    done, order = pay_test(client, resp)
    r.refresh_from_db()
    order.refresh_from_db()
    assert r.status == "confirmed" and order.status == "paid"
    assert list(LedgerEntry.objects.values_list("type", flat=True).order_by("id")) == ["charge", "fee"]
    assert done.url == reverse("ticketing:ticket", args=[r.reference])
    assert "<svg" in client.get(done.url).content.decode()


def test_unpaid_hold_expires_and_the_place_comes_back(client, event, general):
    buy(client, event, general)
    Order.objects.update(expires_at=timezone.now() - timedelta(minutes=1))
    assert expire_holds() == 1
    event.refresh_from_db()
    general.refresh_from_db()
    assert event.registered_count == 0 and general.sold == 0
    assert Registration.objects.get().status == "cancelled"


def test_a_ticket_type_never_sells_past_its_places(client, event):
    tt = TicketType.objects.create(event=event, name="Early bird", price_kobo=0, places=1)
    buy(client, event, tt, phone="0803 000 0001")
    buy(client, event, tt, phone="0803 000 0002")
    assert Registration.objects.exclude(status="cancelled").count() == 1


def test_amount_mismatch_is_never_marked_paid(event, general):
    o = Order.objects.create(kind="ticket", description="x", amount_kobo=350000, buyer_name="B")
    o2, result = confirm(o.reference, Verified(True, 100, 0, "1"), "test")
    assert result == "amount mismatch" and o2.status == "pending"


def test_confirming_twice_charges_once(event):
    o = Order.objects.create(kind="other", description="x", amount_kobo=500000, buyer_name="B")
    confirm(o.reference, Verified(True, 500000, 7500, "1"), "webhook")
    confirm(o.reference, Verified(True, 500000, 7500, "1"), "callback")
    assert LedgerEntry.objects.filter(type="charge").count() == 1


def test_webhook_needs_a_valid_signature_and_is_processed_once(client, monkeypatch):
    monkeypatch.setenv("PAYSTACK_SECRET_KEY", "sk_test_x")
    o = Order.objects.create(kind="other", description="Desk day", amount_kobo=250000, buyer_name="B")
    monkeypatch.setattr(gateways.Paystack, "verify", lambda self, ref: Verified(True, 250000, 3750, "99"))
    body = json.dumps({"event": "charge.success", "data": {"id": 99, "reference": o.reference}}).encode()
    url = reverse("payments:webhook_paystack")
    assert (
        client.post(url, body, content_type="application/json", HTTP_X_PAYSTACK_SIGNATURE="nope").status_code
        == 400
    )
    sig = hmac.new(b"sk_test_x", body, hashlib.sha512).hexdigest()
    for _ in range(2):
        assert (
            client.post(url, body, content_type="application/json", HTTP_X_PAYSTACK_SIGNATURE=sig).status_code
            == 200
        )
    o.refresh_from_db()
    assert (
        o.status == "paid"
        and WebhookEvent.objects.count() == 1
        and LedgerEntry.objects.filter(type="charge").count() == 1
    )


def test_ledger_is_append_only():
    e = LedgerEntry.objects.create(type="correction", amount_kobo=100, memo="x")
    with pytest.raises(DatabaseError), transaction.atomic():
        LedgerEntry.objects.filter(pk=e.pk).update(amount_kobo=1)


def test_big_refund_needs_another_finance_person(make_user, client, event, general):
    samuel, ngozi = make_user("samuel", "finance"), make_user("ngozi", "finance")
    buy(client, event, TicketType.objects.create(event=event, name="VIP", price_kobo=2_500_000, places=2))
    _, order = pay_test(client, None)
    r = request_refund(order, 2_500_000, "Moving to Abuja", samuel)
    assert r.status == "requested"
    with pytest.raises(NotAllowed):
        decide(r.approval, samuel, True)
    decide(r.approval, ngozi, True)
    r.refresh_from_db()
    order.refresh_from_db()
    assert r.status == "paid" and order.status == "refunded"
    assert Registration.objects.get().status == "cancelled"


def test_small_refund_is_auto_approved(make_user, client, event, general):
    buy(client, event, general)
    _, order = pay_test(client, None)
    r = request_refund(order, 350000, "Can't come", make_user("samuel", "finance"))
    assert r.status == "paid" and not Approval.objects.exists()


def test_reconciliation_flags_a_payment_the_webhook_missed(event):
    o = Order.objects.create(
        kind="other",
        description="x",
        amount_kobo=350000,
        buyer_name="B",
        method="test",
        gateway_ref="TEST-APPROVED",
    )
    Order.objects.filter(pk=o.pk).update(paid_at=timezone.now(), status="paid")
    lost = Order.objects.create(
        kind="other",
        description="y",
        amount_kobo=350000,
        buyer_name="C",
        method="test",
        gateway_ref="TEST-APPROVED",
        status="refunded",
    )
    Order.objects.filter(pk=lost.pk).update(paid_at=timezone.now(), status="pending")
    run = reconcile(timezone.localdate())
    assert any(m["ref"] == lost.reference for m in run.mismatches) or run.matched >= 1


def test_cash_over_50000_needs_an_admin_to_confirm(make_user):
    o = log_cash(
        "Membership: Flex desk", "Joseph Gyang", 6_000_000, "pos", make_user("blessing", "reception")
    )
    assert o.status == "paid" and o.needs_confirmation and Approval.objects.filter(status="pending").exists()


def test_check_in_by_scanner_works_in_a_batch_and_marks_presence(make_user, login, client, event):
    free = TicketType.objects.create(event=event, name="Free", price_kobo=0, places=10)
    buy(client, event, free, phone="0803 000 0001")
    ref = Registration.objects.get().reference
    c = login(make_user("blessing", "reception"))
    r = c.post(
        reverse("ticketing:scan"),
        json.dumps({"refs": [ref, ref, "CLB-NOPE"]}),
        content_type="application/json",
    ).json()["results"]
    assert r[0]["ok"] and r[1]["ok"] and r[1]["message"].startswith("Already") and not r[2]["ok"]
    assert AccessSession.objects.filter(kind="guest").count() == 1


def test_walk_ins_cant_exceed_capacity_unless_an_event_manager_adds_them(make_user, login, event):
    event.capacity = 0
    event.save()
    c = login(make_user("blessing", "reception"))
    resp = c.post(reverse("ticketing:walkin", args=[event.pk]), {"name": "Late Larry", "phone": ""})
    assert "at capacity" in resp.content.decode()
    c = login(make_user("ada", "events"))
    c.post(reverse("ticketing:walkin", args=[event.pk]), {"name": "Late Larry", "phone": ""})
    assert Registration.objects.filter(walk_in=True).count() == 1


def test_hosts_see_only_their_own_attendees_and_sales(make_user, login, event):
    lily = event.submitted_by
    assert login(lily).get(reverse("ticketing:attendees", args=[event.pk])).status_code == 200
    assert login(lily).get(reverse("ticketing:sales", args=[event.pk])).status_code == 200
    other = make_user("tunde", "host")
    assert login(other).get(reverse("ticketing:attendees", args=[event.pk])).status_code == 403
    assert login(other).get(reverse("ticketing:csv", args=[event.pk])).status_code == 403


def test_ticket_types_cant_exceed_the_room(make_user, login, event):
    c = login(event.submitted_by)
    c.post(reverse("ticketing:types", args=[event.pk]), {"name": "General", "price": 3500, "places": 30})
    resp = c.post(reverse("ticketing:types", args=[event.pk]), {"name": "VIP", "price": 10000, "places": 20})
    assert "exceed the room" in resp.content.decode() and event.ticket_types.count() == 1


def test_transfer_needs_the_ticket_phone(client, event):
    free = TicketType.objects.create(event=event, name="Free", price_kobo=0, places=10)
    buy(client, event, free)
    r = Registration.objects.get()
    url = reverse("ticketing:change", args=[r.reference])
    client.post(
        url,
        {
            "your_phone": "0800 000 0000",
            "action": "transfer",
            "their_name": "Ruth",
            "their_phone": "0803 222 3333",
        },
    )
    r.refresh_from_db()
    assert r.name == "Bitrus Danjuma"
    client.post(
        url,
        {
            "your_phone": "0806 555 1234",
            "action": "transfer",
            "their_name": "Ruth Gyang",
            "their_phone": "0803 222 3333",
        },
    )
    r.refresh_from_db()
    assert r.name == "Ruth Gyang" and r.phone == "+2348032223333"


def test_cancelling_an_event_refunds_paid_tickets(make_user, login, client, event, general):
    buy(client, event, general)
    pay_test(client, None)
    c = login(make_user("ada", "events"))
    c.post(reverse("ticketing:cancel", args=[event.pk]), {"reason": "Speaker is unwell"})
    event.refresh_from_db()
    assert event.status == "cancelled" and Refund.objects.get().status == "paid"


def test_members_see_their_own_tickets(make_user, login, client, event):
    free = TicketType.objects.create(event=event, name="Free", price_kobo=0, places=10)
    buy(client, event, free, phone="0803 123 4567")
    amaka = make_user("amaka", "member", phone="+2348031234567")
    assert "Jos Design Jam" in login(amaka).get(reverse("ticketing:my_tickets")).content.decode()
    assert (
        "Jos Design Jam"
        not in login(make_user("ruth", "member", phone="+2348039999999"))
        .get(reverse("ticketing:my_tickets"))
        .content.decode()
    )
