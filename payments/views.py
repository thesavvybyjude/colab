import json
from datetime import timedelta

from django import forms
from django.contrib import messages
from django.db.models import Sum
from django.http import Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from hub import ui
from hub.access import role_required
from hub.services import audit

from .gateways import Paystack, gateway, test_mode
from .models import LedgerEntry, Order, ReconciliationRun, Refund
from .services import log_cash, reconcile, record_webhook, request_refund, verify_and_confirm

# item_type -> function(order) -> URL of what was bought (a ticket, an enrolment, a membership)
FULFILMENT_URLS = {}


def start(request, ref):
    o = get_object_or_404(Order, reference=ref)
    if o.status == "paid":
        return redirect("payments:done", ref)
    if o.status != "pending" or (o.expires_at and o.expires_at < timezone.now()):
        return render(request, "payments/expired.html", {"order": o}, status=410)
    return redirect(gateway().initialize(o, request.build_absolute_uri(reverse("payments:done", args=[ref]))))


def done(request, ref):
    o = get_object_or_404(Order, reference=ref)
    if o.status == "pending":
        o, _ = verify_and_confirm(ref, "return from checkout")
    if o.status == "paid" and o.item_type in FULFILMENT_URLS:
        return redirect(FULFILMENT_URLS[o.item_type](o))
    return render(request, "payments/done.html", {"order": o})


def test_checkout(request, ref):
    if not test_mode():
        raise Http404
    o = get_object_or_404(Order, reference=ref)
    if request.method == "POST":
        if request.POST.get("pay"):
            Order.objects.filter(pk=o.pk).update(gateway_ref="TEST-APPROVED")
        return redirect("payments:done", ref)
    return render(request, "payments/test_checkout.html", {"order": o})


@csrf_exempt
@require_POST
def paystack_webhook(request):
    """Store the signed event, answer 200, then verify with Paystack before anything counts."""
    g = gateway()
    if not isinstance(g, Paystack) or not g.signature_ok(
        request.body, request.headers.get("x-paystack-signature")
    ):
        return HttpResponseBadRequest("bad signature")
    payload = json.loads(request.body)
    data = payload.get("data", {})
    ref = data.get("reference", "")
    stored = record_webhook(
        "paystack", f"{payload.get('event')}:{data.get('id')}", payload.get("event", ""), ref, payload
    )
    if stored and payload.get("event") == "charge.success" and Order.objects.filter(reference=ref).exists():
        _, result = verify_and_confirm(ref, "webhook")
        stored.processed_at, stored.result = timezone.now(), result
        stored.save(update_fields=["processed_at", "result"])
    return HttpResponse("ok")


# ---------- Finance ----------
def month_start():
    return timezone.localtime().replace(day=1, hour=0, minute=0, second=0, microsecond=0)


@role_required("finance")
def orders(request):
    m = month_start()
    month = Order.objects.filter(paid_at__gte=m)
    collected = month.filter(status__in=["paid", "refunded"]).aggregate(s=Sum("amount_kobo"))["s"] or 0
    fees = month.aggregate(s=Sum("fees_kobo"))["s"] or 0
    refunds = Refund.objects.filter(status="paid", created_at__gte=m)
    manual = month.filter(method__in=["cash", "pos", "transfer"])
    rows = [
        [
            format_html("<span class='mono'>{}</span>", o.reference),
            o.description,
            o.buyer_name,
            ui.naira(o.amount_kobo),
            o.get_method_display(),
            ui.tag(
                o.get_status_display(),
                {"paid": "good", "refunded": "", "failed": "done", "expired": ""}.get(o.status, "warn"),
            ),
            ui.when(o.paid_at or o.created_at),
            ui.link("Refund", reverse("payments:refund_new", args=[o.reference]))
            if o.status == "paid"
            else "",
        ]
        for o in Order.objects.all()[:200]
    ]
    return ui.page(
        request,
        "Payments",
        lede=timezone.localtime().strftime("%B %Y"),
        stats=[
            ("Collected", ui.naira(collected), f"{month.count()} orders"),
            ("Fees", ui.naira(fees), "gateway"),
            ("Refunds", ui.naira(sum(r.amount_kobo for r in refunds)), f"{refunds.count()} orders"),
            ("Manual", ui.naira(sum(o.amount_kobo for o in manual)), "cash and POS"),
        ],
        cols=[
            ("Order", ""),
            ("For", ""),
            ("Payer", ""),
            ("Amount", "num"),
            ("Method", ""),
            ("Status", ""),
            ("When", ""),
            ("", ""),
        ],
        rows=rows,
    )


class RefundForm(forms.Form):
    amount = forms.DecimalField(min_value=1, decimal_places=2, label="Amount (₦)")
    reason = forms.CharField(
        max_length=300, widget=forms.Textarea(attrs={"rows": 2}), help_text="Shown in the ledger"
    )


@role_required("finance", "events")
def refund_new(request, ref):
    o = get_object_or_404(Order, reference=ref)
    form = RefundForm(request.POST or None, initial={"amount": (o.amount_kobo - o.refunded_kobo) / 100})
    if request.method == "POST" and form.is_valid():
        try:
            r = request_refund(
                o, int(form.cleaned_data["amount"] * 100), form.cleaned_data["reason"], request.user
            )
        except ValueError as e:
            form.add_error(None, str(e))
        else:
            messages.success(
                request,
                "Refunded."
                if r.status == "paid"
                else "Over the limit, so it waits for a second approval in Refunds.",
            )
            return redirect("payments:refunds")
    return ui.form_page(
        request,
        f"Refund {o.reference}",
        form,
        back=(reverse("payments:orders"), "Payments"),
        submit="Request refund",
        lede=f"{o.description} · {o.buyer_name} · paid {ui.naira(o.amount_kobo)}",
    )


@role_required("finance")
def refunds(request):
    from hub.services import NotAllowed, decide

    if request.method == "POST":
        r = get_object_or_404(Refund, pk=request.POST["refund"])
        try:
            decide(r.approval, request.user, request.POST["action"] == "approve")
        except NotAllowed as e:
            messages.error(request, str(e))
        return redirect("payments:refunds")
    limit = __import__("hub.services", fromlist=["setting"]).setting("refund_second_approval")
    cards = []
    for r in Refund.objects.select_related("order", "requested_by", "approval")[:60]:
        status = r.get_status_display()
        if r.status == "requested" and r.approval and r.approval.status == "declined":
            status = "Declined"
        cards.append(
            {
                "r": r,
                "status": status,
                "mine": r.requested_by_id == request.user.pk,
                "waiting": r.status == "requested" and r.approval and r.approval.status == "pending",
            }
        )
    return render(request, "payments/refunds.html", {"cards": cards, "limit_label": f"₦{limit:,}"})


@role_required("finance")
def reconcile_view(request):
    if request.method == "POST":
        if request.POST.get("action") == "run":
            run = reconcile(timezone.localdate() - timedelta(days=int(request.POST.get("days_ago", 1))))
            audit(
                request.user, "reconcile.run", f"{request.user.display_name} ran reconciliation for {run.day}"
            )
        elif request.POST.get("action") == "recheck":
            o, result = verify_and_confirm(request.POST["ref"], "manual re-check")
            messages.info(request, f"{o.reference}: {result}")
        elif request.POST.get("action") == "resolve":
            ReconciliationRun.objects.filter(pk=request.POST["run"]).update(resolved=True)
            audit(
                request.user,
                "reconcile.resolved",
                f"{request.user.display_name} marked reconciliation {request.POST['run']} resolved",
            )
        return redirect("payments:reconcile")
    return render(
        request,
        "payments/reconcile.html",
        {"run": ReconciliationRun.objects.first(), "runs": ReconciliationRun.objects.all()[:10]},
    )


@role_required("finance")
def ledger(request):
    rows = [
        [
            ui.when(e.at),
            e.get_type_display(),
            format_html("<span class='mono'>{}</span>", e.order.reference if e.order else "—"),
            e.memo,
            format_html(
                "<span style='color:{}'>{}</span>",
                "var(--error)" if e.amount_kobo < 0 else "inherit",
                ui.naira(e.amount_kobo),
            ),
        ]
        for e in LedgerEntry.objects.select_related("order")[:300]
    ]
    payouts = []
    try:
        from ticketing.services import upcoming_payouts

        payouts = upcoming_payouts()
    except ImportError:
        pass
    below = format_html_join_payouts(payouts)
    return ui.page(
        request,
        "Ledger",
        lede="Append-only. Corrections are new entries, never edits.",
        cols=[("When", ""), ("Entry", ""), ("Order", ""), ("Memo", ""), ("Amount", "num")],
        rows=rows,
        below=below,
    )


def format_html_join_payouts(payouts):
    from django.utils.html import format_html_join

    if not payouts:
        return ""
    items = format_html_join(
        "",
        "<li style='padding:12px 0'><strong>{}</strong>: {}<br><span class='meta'>After the event on {} · {}</span></li>",
        ((p["host"], p["event"], p["date"], ui.naira(p["payout"])) for p in payouts),
    )
    return format_html("<h2 class='section-title'>Upcoming payouts</h2><ul class='event-list'>{}</ul>", items)


class CashForm(forms.Form):
    description = forms.CharField(
        max_length=200, label="For", help_text="e.g. Event ticket: Intro to AI Engineering"
    )
    payer = forms.CharField(max_length=200, label="Payer name")
    amount = forms.DecimalField(min_value=1, decimal_places=2, label="Amount (₦)")
    method = forms.ChoiceField(
        choices=[("cash", "Cash"), ("pos", "POS terminal"), ("transfer", "Bank transfer")]
    )
    receipt = forms.FileField(required=False, label="Receipt photo")


@role_required("reception", "finance")
def cash(request):
    form = CashForm(request.POST or None, request.FILES or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        o = log_cash(
            d["description"],
            d["payer"],
            int(d["amount"] * 100),
            d["method"],
            request.user,
            receipt=d["receipt"],
        )
        messages.success(
            request,
            f"Logged {o.reference}."
            + (" Over ₦50,000, so an admin confirms it." if o.needs_confirmation else ""),
        )
        return redirect("payments:cash")
    return ui.form_page(
        request,
        "Log a payment at the desk",
        form,
        submit="Log payment",
        lede="For cash or the POS terminal. It shows up in finance's reconciliation as manual.",
        aside=format_html(
            "<p class='meta'>Logged by {}. Payments over ₦50,000 need an admin to confirm.</p>",
            request.user.display_name,
        ),
    )
