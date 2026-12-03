import json

from django import forms
from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse
from django.shortcuts import redirect, render
from django.utils import timezone

from hub.services import audit

# Each module adds a function(user) -> (name, list of dicts) so "download my data" covers everything.
EXPORTERS = []


class ProfileForm(forms.Form):
    first_name = forms.CharField(max_length=150, label="First name")
    last_name = forms.CharField(max_length=150, required=False, label="Last name")
    phone = forms.CharField(max_length=20, required=False)
    email = forms.EmailField(required=False)


@login_required
def profile(request):
    u = request.user
    form = ProfileForm(
        request.POST or None,
        initial={"first_name": u.first_name, "last_name": u.last_name, "phone": u.phone, "email": u.email},
    )
    if request.method == "POST" and form.is_valid():
        for k, v in form.cleaned_data.items():
            setattr(u, k, v)
        u.save()
        messages.success(request, "Profile saved.")
        return redirect("me:profile")
    return render(request, "accounts/profile.html", {"form": form})


@login_required
def export(request):
    u = request.user
    data = {
        "exported_at": timezone.now().isoformat(),
        "account": {
            "username": u.username,
            "name": u.get_full_name(),
            "phone": u.phone,
            "email": u.email,
            "roles": sorted(u.roles),
            "joined": u.date_joined.isoformat(),
        },
    }
    for fn in EXPORTERS:
        name, rows = fn(u)
        data[name] = rows
    audit(u, "person.exported", f"{u.display_name} downloaded their data", target=("user", u.pk))
    resp = HttpResponse(json.dumps(data, indent=2, default=str), content_type="application/json")
    resp["Content-Disposition"] = 'attachment; filename="my-colab-data.json"'
    return resp


@login_required
def delete_account(request):
    if request.method != "POST":
        return render(request, "accounts/delete.html")
    u = request.user
    if request.POST.get("confirm") != "DELETE":
        messages.error(request, "Type DELETE to confirm.")
        return render(request, "accounts/delete.html", status=400)
    audit(u, "person.deleted", f"{u.display_name} deleted their account", target=("user", u.pk))
    # Payment records stay (the law requires them); everything that identifies the person goes.
    u.first_name, u.last_name, u.email, u.phone = "Deleted", "person", "", ""
    u.username = f"deleted-{u.pk}"
    u.is_active = False
    u.set_unusable_password()
    u.save()
    u.role_grants.all().delete()
    logout(request)
    return redirect("home")
