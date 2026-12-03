from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from hub import ui
from hub.access import role_required
from hub.views import TODAY_CARDS

from .models import AccessSession, VisitorPass
from .services import close_missed_checkouts, enter, headcount, inside_now, leave, sign_in_visitor


class VisitorForm(forms.Form):
    name = forms.CharField(max_length=200)
    phone = forms.CharField(max_length=20, required=False)
    purpose = forms.ChoiceField(choices=VisitorPass.Purpose.choices, label="Visiting for")
    visiting = forms.CharField(max_length=200, required=False, label="Host or person visiting")


class CheckInForm(forms.Form):
    person = forms.ModelChoiceField(
        get_user_model().objects.filter(is_active=True).order_by("first_name"), label="Member or staff"
    )


@role_required("reception")
def visitors(request):
    form = VisitorForm(request.POST or None)
    if request.method == "POST" and "session" in request.POST:
        leave(get_object_or_404(AccessSession, pk=request.POST["session"]), request.user)
        messages.success(request, "Signed out.")
        return redirect("access:visitors")
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        vp = sign_in_visitor(d["name"], d["phone"], d["purpose"], d["visiting"], request.user)
        return redirect("access:pass", vp.pk)
    today = timezone.localtime().replace(hour=0, minute=0, second=0)
    sessions = AccessSession.objects.filter(kind="visitor", entered_at__gte=today).select_related(
        "visitor_pass"
    )
    return render(
        request,
        "access/visitors.html",
        {
            "form": form,
            "sessions": sessions,
            "inside": sum(1 for s in sessions if s.inside),
            "out": sum(1 for s in sessions if not s.inside),
        },
    )


@role_required("reception")
def visitor_pass(request, pk):
    vp = get_object_or_404(VisitorPass, pk=pk)
    wifi = None
    try:
        from network.models import WifiGrant

        wifi = WifiGrant.objects.filter(visitor_pass=vp).first()
    except ImportError:
        pass
    return render(request, "access/pass.html", {"vp": vp, "wifi": wifi})


@role_required("reception")
def inside(request):
    if request.method == "POST":
        if "fix" in request.POST:
            n = close_missed_checkouts(request.user)
            messages.success(
                request,
                f"Closed {n} missed check-out{'s' if n != 1 else ''}." if n else "No missed check-outs.",
            )
        elif "session" in request.POST:
            leave(get_object_or_404(AccessSession, pk=request.POST["session"]), request.user)
        else:
            f = CheckInForm(request.POST)
            if f.is_valid():
                u = f.cleaned_data["person"]
                enter(u.display_name, "staff" if u.is_hub_staff else "member", by=request.user, user=u)
                messages.success(request, f"{u.display_name} is in.")
        return redirect("access:inside")
    h = headcount()
    recent = AccessSession.objects.select_related("visitor_pass")[:12]
    movement = []
    for s in recent:
        if s.exited_at:
            movement.append((s.exited_at, f"{s.name} left · {s.get_kind_display().lower()}"))
        movement.append((s.entered_at, f"{s.name} entered · {s.get_kind_display().lower()}"))
    movement.sort(key=lambda x: x[0], reverse=True)
    rows = [
        [
            s.name,
            s.get_kind_display(),
            ui.when(s.entered_at, "%H:%M"),
            ui.post_button(request, reverse("access:inside"), "Sign out", name="session", value=s.pk),
        ]
        for s in inside_now()[:100]
    ]
    pct = round(100 * h["total"] / h["limit"]) if h["limit"] else 0
    notices = (
        [(f"Over the safe limit of {h['limit']}. Stop admitting walk-ins.", "warn")]
        if h["total"] > h["limit"]
        else []
    )
    return render(
        request,
        "access/inside.html",
        {
            "h": h,
            "pct": min(pct, 100),
            "rows": rows,
            "notices": notices,
            "movement": movement[:10],
            "form": CheckInForm(),
            "kinds": AccessSession.Kind.choices,
        },
    )


def today_cards(request):
    h = headcount()
    return [("Inside now", h["total"], f"of {h['limit']}")]


TODAY_CARDS.append(today_cards)
