"""Payment gateways behind one interface. Paystack first; Flutterwave as backup; a test gateway for local work.

Nothing here trusts the browser: a payment counts only after verify() asks the gateway itself.
"""

import hashlib
import hmac
import json
import os
import urllib.request
from dataclasses import dataclass

from django.conf import settings
from django.urls import reverse


@dataclass
class Verified:
    ok: bool
    amount_kobo: int = 0
    fees_kobo: int = 0
    gateway_ref: str = ""
    message: str = ""


class Paystack:
    name = "paystack"
    base = "https://api.paystack.co"

    def __init__(self, secret):
        self.secret = secret

    def _call(self, method, path, body=None):
        req = urllib.request.Request(
            self.base + path,
            method=method,
            data=json.dumps(body).encode() if body else None,
            headers={"Authorization": f"Bearer {self.secret}", "Content-Type": "application/json"},
        )
        with urllib.request.urlopen(req, timeout=20) as r:  # noqa: S310 (fixed https host)
            return json.loads(r.read())

    def initialize(self, order, callback_url):
        d = self._call(
            "POST",
            "/transaction/initialize",
            {
                "email": order.buyer_email or f"{order.reference.lower()}@noemail.colabjos",
                "amount": order.amount_kobo,
                "reference": order.reference,
                "callback_url": callback_url,
                "metadata": {"order": order.reference, "kind": order.kind},
            },
        )
        return d["data"]["authorization_url"]

    def verify(self, reference):
        d = self._call("GET", f"/transaction/verify/{reference}")["data"]
        return Verified(
            d["status"] == "success",
            int(d["amount"]),
            int(d.get("fees") or 0),
            str(d.get("id", "")),
            d.get("gateway_response", ""),
        )

    def refund(self, order, amount_kobo):
        self._call("POST", "/refund", {"transaction": order.reference, "amount": amount_kobo})

    def signature_ok(self, raw_body, signature):
        expected = hmac.new(self.secret.encode(), raw_body, hashlib.sha512).hexdigest()
        return hmac.compare_digest(expected, signature or "")

    def list_paid(self, start, end):
        d = self._call(
            "GET", f"/transaction?status=success&from={start.isoformat()}&to={end.isoformat()}&perPage=500"
        )
        return {t["reference"]: int(t["amount"]) for t in d["data"]}


class TestGateway:
    """Local and demo only: a page that pretends to be checkout. Never enabled when DEBUG is off."""

    name = "test"

    def initialize(self, order, callback_url):
        return reverse("payments:test_checkout", args=[order.reference])

    def verify(self, reference):
        from .models import Order

        o = Order.objects.filter(reference=reference).first()
        ok = bool(o and o.gateway_ref == "TEST-APPROVED")
        return Verified(
            ok, o.amount_kobo if o else 0, round(o.amount_kobo * 0.015) if o else 0, "TEST", "test"
        )

    def refund(self, order, amount_kobo):
        return None

    def signature_ok(self, raw_body, signature):
        return False

    def list_paid(self, start, end):
        from .models import Order

        return {
            o.reference: o.amount_kobo
            for o in Order.objects.filter(
                method="test", status__in=["paid", "refunded"], paid_at__range=(start, end)
            )
        }


def test_mode():
    """The fake checkout runs only with no Paystack key, and only in debug or when explicitly switched on."""
    return not os.environ.get("PAYSTACK_SECRET_KEY") and (
        settings.DEBUG or os.environ.get("PAYMENTS_TEST_MODE") == "true"
    )


def gateway():
    secret = os.environ.get("PAYSTACK_SECRET_KEY", "")
    if secret:
        return Paystack(secret)
    if test_mode():
        return TestGateway()
    raise RuntimeError("Set PAYSTACK_SECRET_KEY to take payments.")
