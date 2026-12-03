from django import forms
from django.contrib import messages
from django.core import signing
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils.html import format_html

from hub import ui
from hub.access import role_required
from hub.models import Approval

from .models import Campaign, Notification, Preference, Suppression
from .services import AUDIENCES, audience, pref, submit


class CampaignForm(forms.ModelForm):
    audience = forms.ChoiceField(choices=[(k, v[0]) for k, v in AUDIENCES.items()])

    class Meta:
        model = Campaign
        fields = ["name", "subject", "audience", "body"]
        widgets = {"body": forms.Textarea(attrs={"rows": 8})}


@role_required("media")
def campaigns(request):
    for c in Campaign.objects.filter(status="pending").select_related("approval"):
        if c.approval and c.approval.status == "declined":
            Campaign.objects.filter(pk=c.pk).update(status="declined")
    rows = [
        [
            c.name,
            c.subject,
            AUDIENCES.get(c.audience, ("?",))[0],
            ui.tag(
                c.get_status_display(),
                {"sent": "good", "pending": "warn", "declined": "done"}.get(c.status, ""),
            ),
            c.sent_count if c.status == "sent" else "—",
            ui.link("Open", reverse("comms:campaign", args=[c.pk])) if c.status == "draft" else "",
        ]
        for c in Campaign.objects.all()[:100]
    ]
    sent = Notification.objects.count()
    return ui.page(
        request,
        "Email",
        lede="Confirmations go at once. Bulk mail needs a second person to approve it, and only reaches people who opted in.",
        actions=[("New campaign", reverse("comms:new"))],
        stats=[
            ("Messages sent", sent, "all time"),
            ("Unsubscribed or bounced", Suppression.objects.count(), "never mailed again"),
        ],
        cols=[("Campaign", ""), ("Subject", ""), ("Audience", ""), ("Status", ""), ("Sent", "num"), ("", "")],
        rows=rows,
        empty="No campaigns yet.",
    )


@role_required("media")
def campaign(request, pk=None):
    c = get_object_or_404(Campaign, pk=pk, status="draft") if pk else None
    form = CampaignForm(request.POST or None, instance=c)
    if request.method == "POST" and form.is_valid():
        c = form.save(commit=False)
        if not c.pk:
            c.created_by = request.user
        c.save()
        if request.POST.get("action") == "submit":
            submit(c, request.user)
            messages.success(request, "Sent for approval. Someone other than you approves it.")
            return redirect("comms:campaigns")
        return redirect("comms:campaign", c.pk)
    n = len(audience(c.audience)) if c else None
    aside = format_html(
        "<h2>Before it goes</h2><p class='meta'>{}</p><p class='meta'>Each email ends with an unsubscribe link. Suppressed addresses are skipped.</p>",
        f"{n} people will get this."
        if n is not None
        else "Save the draft to see how many people it reaches.",
    )
    resp = ui.form_page(
        request,
        c.name if c else "New campaign",
        form,
        back=(reverse("comms:campaigns"), "Email"),
        submit="Save draft",
        aside=aside,
    )
    if c:
        resp.content = resp.content.replace(
            b">Save draft</button>",
            b'>Save draft</button> <button type="submit" class="secondary" name="action" value="submit">Send for approval</button>',
        )
    return resp


@role_required("media")
def audiences(request):
    rows = [[label, len(audience(key))] for key, (label, _) in AUDIENCES.items()]
    return ui.page(
        request,
        "Audiences",
        lede="Who each list reaches today, after unsubscribes and bounces.",
        cols=[("Audience", ""), ("People", "num")],
        rows=rows,
    )


def unsubscribe(request, token):
    try:
        email = signing.loads(token, salt="unsub")
    except signing.BadSignature:
        return render(request, "comms/unsubscribed.html", {"bad": True}, status=400)
    if request.method == "POST":
        Suppression.objects.get_or_create(email=email, defaults={"reason": "unsubscribe"})
        return render(request, "comms/unsubscribed.html", {"email": email, "done": True})
    return render(request, "comms/unsubscribed.html", {"email": email})


class PrefForm(forms.ModelForm):
    class Meta:
        model = Preference
        fields = ["event_news", "course_news", "newsletter", "reminders"]


def preferences(request):
    if not request.user.is_authenticated:
        return redirect(f"{reverse('login')}?next={request.path}")
    form = PrefForm(request.POST or None, instance=pref(request.user))
    if request.method == "POST" and form.is_valid():
        form.save()
        messages.success(request, "Saved.")
        return redirect("comms:preferences")
    return ui.form_page(
        request,
        "Notification settings",
        form,
        submit="Save",
        lede="Ticket confirmations and receipts always arrive. Everything else is up to you.",
    )


__all__ = ["Approval"]
