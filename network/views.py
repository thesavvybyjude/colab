import hmac
import json
import os
from datetime import timedelta

from django import forms
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.db.models import Max
from django.http import HttpResponseForbidden, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST

from hub import ui
from hub.access import role_required
from hub.services import audit
from hub.views import TODAY_CARDS

from .models import NETWORKS, Device, HealthSample, NetworkPolicy, WifiGrant
from .services import expire_grants


def latest_by_ap():
    since = timezone.now() - timedelta(minutes=30)
    out = {}
    for s in HealthSample.objects.filter(at__gte=since):
        out.setdefault(s.access_point, s)
    return out


def status():
    aps = latest_by_ap()
    if not aps:
        return "No data", aps
    return (
        "Healthy"
        if all(s.up for s in aps.values()) and max(s.bandwidth_pct for s in aps.values()) < 90
        else "Degraded"
    ), aps


@role_required("network")
def health(request):
    st, aps = status()
    month = HealthSample.objects.filter(at__gte=timezone.now() - timedelta(days=30))
    total = month.count()
    uptime = f"{100 * month.filter(up=True).count() / total:.1f}%" if total else "—"
    devices = sum(s.devices for s in aps.values())
    bw = round(sum(s.bandwidth_pct for s in aps.values()) / len(aps)) if aps else 0
    start = timezone.localtime().replace(hour=8, minute=0, second=0, microsecond=0)
    hours = []
    for h in range(9):
        a = start + timedelta(hours=h)
        per = (
            HealthSample.objects.filter(at__gte=a, at__lt=a + timedelta(hours=1))
            .values("access_point")
            .annotate(m=Max("devices"))
        )
        hours.append({"label": f"{a:%H}", "value": sum(p["m"] for p in per)})
    peak = max([x["value"] for x in hours] + [1])
    for x in hours:
        x["pct"] = round(100 * x["value"] / peak)
    return render(
        request,
        "network/health.html",
        {
            "st": st,
            "devices": devices,
            "bw": bw,
            "uptime": uptime,
            "aps": sorted(aps.values(), key=lambda s: -s.devices),
            "hours": hours,
            "ap_total": max([s.devices for s in aps.values()] + [1]),
            "unknown": Device.objects.filter(network="staff", known=False, blocked=False).count(),
        },
    )


class AssignForm(forms.Form):
    name = forms.CharField(max_length=100)
    owner = forms.ModelChoiceField(get_user_model().objects.filter(is_active=True), required=False)


@role_required("network")
def devices(request):
    if request.method == "POST":
        d = get_object_or_404(Device, pk=request.POST["device"])
        if request.POST.get("action") == "block":
            d.blocked = True
            d.save(update_fields=["blocked"])
            audit(
                request.user,
                "device.blocked",
                f"{request.user.display_name} blocked device {d.mac_tail} on {d.get_network_display()}",
                target=("device", d.pk),
            )
            messages.success(request, f"Device {d.mac_tail} blocked.")
        elif request.POST.get("action") == "unblock":
            d.blocked = False
            d.save(update_fields=["blocked"])
        else:
            f = AssignForm(request.POST)
            if f.is_valid():
                d.name, d.owner, d.known = f.cleaned_data["name"], f.cleaned_data["owner"], True
                d.save()
                audit(
                    request.user,
                    "device.assigned",
                    f"{request.user.display_name} assigned device {d.mac_tail} to {d.owner or d.name}",
                    target=("device", d.pk),
                )
        return redirect("network:devices")
    alerts = Device.objects.filter(network="staff", known=False, blocked=False)
    rows = []
    for d in Device.objects.select_related("owner")[:200]:
        state = (
            ui.tag("Blocked", "done")
            if d.blocked
            else (ui.tag("Unknown", "warn") if not d.known else ui.tag("Known", "good"))
        )
        rows.append(
            [
                d.name or f"Device …{d.mac_tail}",
                d.owner.display_name if d.owner else "—",
                d.get_network_display(),
                state,
                ui.when(d.last_seen),
                _device_button(request, d),
            ]
        )
    return render(request, "network/devices.html", {"rows": rows, "alerts": alerts, "form": AssignForm()})


def _device_button(request, d):
    from django.middleware.csrf import get_token
    from django.utils.html import format_html

    action, label = ("unblock", "Unblock") if d.blocked else ("block", "Block")
    return format_html(
        '<form method="post" class="inline-form"><input type="hidden" name="csrfmiddlewaretoken" value="{}">'
        '<input type="hidden" name="device" value="{}"><button class="secondary" name="action" value="{}">{}</button></form>',
        get_token(request),
        d.pk,
        action,
        label,
    )


@role_required("network")
def wifi(request):
    if request.method == "POST":
        p = get_object_or_404(NetworkPolicy, pk=request.POST["policy"])
        field = request.POST["field"]
        if field in ("on_checkin", "remove_on_expiry"):
            setattr(p, field, not getattr(p, field))
            p.save()
            audit(
                request.user,
                "wifi.policy",
                f"{request.user.display_name} changed {field.replace('_', ' ')} on {p.get_network_display()}",
                target=("policy", p.pk),
            )
        if field == "expire":
            n = expire_grants()
            messages.success(request, f"{n} expired code{'s' if n != 1 else ''} removed.")
        return redirect("network:wifi")
    for net, _ in NETWORKS:
        NetworkPolicy.objects.get_or_create(network=net, defaults=DEFAULT_POLICIES[net])
    grants = WifiGrant.objects.filter(revoked_at__isnull=True, valid_until__gt=timezone.now())[:50]
    return render(
        request, "network/wifi.html", {"policies": NetworkPolicy.objects.order_by("id"), "grants": grants}
    )


DEFAULT_POLICIES = {
    "staff": {"who": "Staff role", "access_ends": "When the role is removed", "on_checkin": False},
    "member": {"who": "Active members", "access_ends": "When the membership lapses", "on_checkin": False},
    "guest": {"who": "Visitors and walk-ins", "access_ends": "When the pass ends", "on_checkin": True},
    "event": {"who": "Event ticket holders", "access_ends": "30 minutes after the event", "on_checkin": True},
}


@csrf_exempt
@require_POST
def ingest(request):
    """The router agent pushes totals here (device MACs and counts only, never browsing)."""
    token = os.environ.get("NETWORK_INGEST_TOKEN", "")
    sent = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
    if not token or not hmac.compare_digest(token, sent):
        return HttpResponseForbidden("bad token")
    data = json.loads(request.body or b"{}")
    for s in data.get("samples", []):
        HealthSample.objects.create(
            access_point=s["ap"],
            devices=int(s["devices"]),
            bandwidth_pct=int(s["bandwidth_pct"]),
            up=bool(s.get("up", True)),
        )
    for d in data.get("devices", []):
        obj, created = Device.objects.get_or_create(
            mac=d["mac"].lower(), defaults={"network": d.get("network", "guest"), "name": d.get("name", "")}
        )
        if not created:
            Device.objects.filter(pk=obj.pk).update(last_seen=timezone.now())
    blocked = list(Device.objects.filter(blocked=True).values_list("mac", flat=True))
    return JsonResponse({"ok": True, "blocked": blocked})


def today_cards(request):
    st, aps = status()
    return [("Network", st, f"{sum(s.devices for s in aps.values())} devices")]


TODAY_CARDS.append(today_cards)
