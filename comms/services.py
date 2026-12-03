from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core import signing
from django.core.mail import send_mail
from django.urls import reverse
from django.utils import timezone

from hub.models import Approval
from hub.services import audit, request_approval

from .models import Campaign, Notification, Preference, Suppression

SITE = getattr(settings, "SITE_URL", "") or "https://colabjos.example"


def unsubscribe_url(email):
    return SITE + reverse("comms:unsubscribe", args=[signing.dumps(email.lower(), salt="unsub")])


def send(kind, to_email, subject, body, to_phone="", campaign=None, bulk=False):
    """Send one email and record it. Bulk mail never reaches a suppressed address."""
    to_email = (to_email or "").strip().lower()
    if bulk and (not to_email or Suppression.objects.filter(email=to_email).exists()):
        return None
    status = "logged"
    if to_email:
        text = body + (f"\n\n—\nStop these emails: {unsubscribe_url(to_email)}" if bulk else "")
        send_mail(subject, text, settings.DEFAULT_FROM_EMAIL, [to_email], fail_silently=True)
        status = "sent"
    return Notification.objects.create(
        kind=kind,
        to_email=to_email,
        to_phone=to_phone,
        subject=subject,
        body=body,
        campaign=campaign,
        status=status,
    )


def pref(user):
    return Preference.objects.get_or_create(user=user)[0]


# Audiences: key -> (label, function returning a set of emails)
def _members():
    from membership.models import Membership

    return {
        m.user.email
        for m in Membership.objects.filter(status="active").select_related("user")
        if m.user.email and pref(m.user).event_news
    }


def _past_attendees():
    from registrations.models import Registration

    since = timezone.now() - timedelta(days=90)
    return {r.email.lower() for r in Registration.objects.filter(checked_in_at__gte=since).exclude(email="")}


def _newsletter():
    return {
        p.user.email
        for p in Preference.objects.filter(newsletter=True).select_related("user")
        if p.user.email
    }


def _hosts():
    return {u.email for u in get_user_model().objects.filter(role_grants__role="host").exclude(email="")}


def _course_students():
    from courses.models import Enrolment

    return {
        e.email.lower()
        for e in Enrolment.objects.filter(status__in=["active", "completed"]).exclude(email="")
    }


AUDIENCES = {
    "members": ("Active members", _members),
    "past_attendees": ("Came to an event in the last 90 days", _past_attendees),
    "newsletter": ("Newsletter subscribers", _newsletter),
    "students": ("Current and past students", _course_students),
    "hosts": ("Event hosts", _hosts),
}


def audience(key):
    emails = AUDIENCES[key][1]()
    blocked = set(Suppression.objects.values_list("email", flat=True))
    return sorted(e for e in emails if e and e not in blocked)


def submit(campaign, by):
    campaign.status = Campaign.Status.PENDING
    campaign.approval = request_approval(
        Approval.Kind.CAMPAIGN,
        by,
        f"Send “{campaign.subject}” to {AUDIENCES[campaign.audience][0].lower()}",
        detail=f"{len(audience(campaign.audience))} recipients",
        payload={"campaign": campaign.pk},
    )
    campaign.save(update_fields=["status", "approval"])


def send_campaign(campaign, by):
    if campaign.status == Campaign.Status.SENT:
        return 0
    n = sum(
        1
        for email in audience(campaign.audience)
        if send("campaign", email, campaign.subject, campaign.body, campaign=campaign, bulk=True)
    )
    campaign.status, campaign.sent_at, campaign.sent_count = Campaign.Status.SENT, timezone.now(), n
    campaign.save(update_fields=["status", "sent_at", "sent_count"])
    audit(by, "campaign.sent", f"“{campaign.subject}” sent to {n} people", target=("campaign", campaign.pk))
    return n


def notify_membership_expiring(m):
    send(
        "membership.expiring",
        m.user.email,
        "Your CoLab membership ends soon",
        f"Hi {m.user.first_name},\n\nYour {m.plan.name} plan ends on {m.ends:%A %d %B}. Renew to keep your desk: {SITE}{reverse('membership:mine')}",
        to_phone=m.user.phone,
    )
