from django import forms
from django.contrib import messages
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from hub import ui
from hub.access import role_required
from payments.views import FULFILMENT_URLS
from registrations.forms import RegistrationForm

from .models import Membership, MembershipPlan, active_membership
from .services import join, pause, person_for, resume

FULFILMENT_URLS["membership"] = lambda o: reverse("membership:welcome", args=[o.reference])


def plans(request):
    form = RegistrationForm(request.POST or None)
    plan_list = MembershipPlan.objects.filter(active=True)
    if request.method == "POST":
        plan = get_object_or_404(MembershipPlan, pk=request.POST.get("plan"), active=True)
        if request.user.is_authenticated or form.is_valid():
            user = (
                person_for(
                    form.cleaned_data.get("name", ""),
                    form.cleaned_data.get("phone", ""),
                    form.cleaned_data.get("email", ""),
                    request.user,
                )
                if not request.user.is_authenticated
                else request.user
            )
            _, order = join(plan, user)
            return redirect("payments:start", order.reference)
    return render(
        request,
        "membership/plans.html",
        {"plans": plan_list, "form": form, "current": active_membership(request.user)},
    )


def welcome(request, ref):
    from payments.models import Order

    o = get_object_or_404(Order, reference=ref, item_type="membership", status="paid")
    m = Membership.objects.select_related("plan", "user").get(pk=o.item_id)
    return render(request, "membership/welcome.html", {"m": m, "order": o})


def mine(request):
    if not request.user.is_authenticated:
        return redirect(f"{reverse('login')}?next={request.path}")
    m = Membership.objects.filter(user=request.user).exclude(status="pending").select_related("plan").first()
    if request.method == "POST" and m:
        action = request.POST.get("action")
        if action == "renew":
            _, order = join(m.plan, request.user)
            return redirect("payments:start", order.reference)
        if action == "pause":
            pause(m, request.user)
            messages.success(request, "Paused. Your end date moves when you come back.")
        if action == "resume":
            resume(m, request.user)
            messages.success(request, "Welcome back.")
        return redirect("membership:mine")
    return render(
        request,
        "membership/mine.html",
        {"m": m, "renew_soon": m and m.status == "active" and m.days_left <= 7},
    )


@role_required("finance", "reception")
def members(request):
    show = request.GET.get("show", "active")
    qs = Membership.objects.select_related("user", "plan").exclude(status="pending")
    today = timezone.localdate()
    if show == "expiring":
        qs = qs.filter(status="active", ends__lte=today + timezone.timedelta(days=7))
    elif show != "all":
        qs = qs.filter(status=show)
    base = reverse("membership:members")
    rows = [
        [
            m.user.display_name,
            m.user.phone or "—",
            m.plan.name,
            ui.tag(m.get_status_display(), "good" if m.status == "active" else ""),
            m.ends.strftime("%d %b %Y") if m.ends else "—",
            m.desk_days_left if m.desk_days_left is not None else "Every day",
        ]
        for m in qs[:300]
    ]
    live = Membership.objects.filter(status="active")
    mrr = sum(m.plan.price_kobo * 30 // m.plan.period_days for m in live.select_related("plan"))
    return ui.page(
        request,
        "Members",
        lede="Who belongs to the hub, on what plan.",
        stats=[
            ("Active", live.count(), ""),
            ("Expiring in 7 days", live.filter(ends__lte=today + timezone.timedelta(days=7)).count(), ""),
            ("Monthly value", ui.naira(mrr), "active plans"),
        ],
        filters=[
            (label, f"{base}?show={k}", show == k)
            for k, label in [
                ("active", "Active"),
                ("expiring", "Expiring soon"),
                ("paused", "Paused"),
                ("expired", "Expired"),
                ("all", "All"),
            ]
        ],
        cols=[
            ("Member", ""),
            ("Phone", ""),
            ("Plan", ""),
            ("Status", ""),
            ("Ends", ""),
            ("Desk days left", "num"),
        ],
        rows=rows,
        empty="No members here.",
    )


class PlanForm(forms.ModelForm):
    price = forms.IntegerField(min_value=1, label="Price (₦)")

    class Meta:
        model = MembershipPlan
        fields = ["name", "kind", "period_days", "desk_days", "description", "active"]


@role_required("finance")
def new_plan(request):
    form = PlanForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        p = form.save(commit=False)
        p.price_kobo = form.cleaned_data["price"] * 100
        p.save()
        return redirect("membership:members")
    return ui.form_page(
        request, "Add a plan", form, back=(reverse("membership:members"), "Members"), submit="Add plan"
    )
