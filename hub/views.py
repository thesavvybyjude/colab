from django.contrib import messages
from django.contrib.auth import get_user_model
from django.db import IntegrityError
from django.db.models import Q
from django.middleware.csrf import get_token
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html, format_html_join

from accounts.models import ROLE_LABELS

from . import ui
from .access import role_required
from .forms import InviteForm, RoleChangeForm, SettingsForm
from .models import Approval, AuditLog
from .services import SETTINGS, NotAllowed, audit, decide, request_approval, set_setting, setting

User = get_user_model()


# ---------- People ----------
@role_required("ops")
def people(request):
    which = request.GET.get("show", "everyone")
    q = request.GET.get("q", "").strip()
    users = User.objects.order_by("first_name", "username").prefetch_related("role_grants")
    if q:
        users = users.filter(
            Q(first_name__icontains=q)
            | Q(last_name__icontains=q)
            | Q(username__icontains=q)
            | Q(phone__icontains=q)
        )
    users = [
        u
        for u in users
        if which == "everyone"
        or (which == "staff" and u.is_hub_staff)
        or (which == "hosts" and "host" in u.roles)
        or (which == "members" and "member" in u.roles)
    ]
    base = reverse("hub:people")
    rows = [
        [
            ui.link(u.display_name, reverse("hub:person", args=[u.pk])),
            u.phone or "—",
            format_html_join(" ", '<span class="tag good">{}</span>', ((label,) for label in u.role_labels()))
            or "—",
            ui.when(u.date_joined, "%d %b %Y"),
        ]
        for u in users
    ]
    return ui.page(
        request,
        "People",
        lede="One record per person. Roles decide what they can open.",
        actions=[("Invite staff", reverse("hub:invite"))],
        filters=[
            (label, f"{base}?show={key}", which == key)
            for key, label in [
                ("everyone", "Everyone"),
                ("staff", "Staff"),
                ("hosts", "Hosts"),
                ("members", "Members"),
            ]
        ],
        cols=[("Name", ""), ("Phone", ""), ("Roles", ""), ("Since", "")],
        rows=rows,
        empty="Nobody matches.",
    )


@role_required("ops")
def person(request, pk):
    person = get_object_or_404(User, pk=pk)
    form = RoleChangeForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        role, action = form.cleaned_data["role"], form.cleaned_data["action"]
        verb = "Give" if action == "grant" else "Remove"
        request_approval(
            Approval.Kind.ROLE,
            request.user,
            f"{verb} {ROLE_LABELS[role]} role {'to' if action == 'grant' else 'from'} {person.display_name}",
            detail=form.cleaned_data["reason"],
            payload={"user_id": person.pk, "role": role, "action": action},
        )
        messages.success(request, "Sent for approval. Role changes need a second admin.")
        return redirect("hub:person", pk)
    pending = Approval.objects.filter(kind="role", status="pending", payload__user_id=person.pk)
    aside = format_html(
        "<h2>{}</h2><p class='meta'>{}</p><p>{}</p><p class='meta'>Phone {} · joined {}</p>{}",
        person.display_name,
        person.username,
        ", ".join(person.role_labels()) or "No roles",
        person.phone or "—",
        ui.when(person.date_joined, "%d %b %Y"),
        format_html(
            "<p class='notice warn'>{} change{} waiting for approval</p>",
            len(pending),
            "s" if len(pending) != 1 else "",
        )
        if pending
        else "",
    )
    return ui.form_page(
        request,
        f"Roles: {person.display_name}",
        form,
        back=(reverse("hub:people"), "People"),
        lede="Role changes need a second admin and are written to the audit log.",
        submit="Ask for approval",
        aside=aside,
    )


@role_required("ops")
def invite(request):
    form = InviteForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            user = User.objects.create_user(
                username=d["username"],
                first_name=d["first_name"],
                last_name=d["last_name"],
                email=d["email"],
                phone=d["phone"],
                role="member",
            )
        except IntegrityError:
            form.add_error("username", "Someone already signs in with that name.")
        else:
            user.set_unusable_password()
            user.save()
            audit(
                request.user,
                "person.invited",
                f"{request.user.display_name} invited {user.display_name}",
                target=("user", user.pk),
            )
            request_approval(
                Approval.Kind.ROLE,
                request.user,
                f"Give {ROLE_LABELS[d['role']]} role to {user.display_name}",
                payload={"user_id": user.pk, "role": d["role"], "action": "grant"},
            )
            messages.success(
                request,
                f"{user.display_name} added. Their role waits for a second admin, and they set a password with the reset link.",
            )
            return redirect("hub:person", user.pk)
    return ui.form_page(
        request, "Invite staff", form, back=(reverse("hub:people"), "People"), submit="Invite"
    )


# ---------- Approvals ----------
KIND_LINKS = {}  # kind -> function(approval) returning a URL with the full record, filled by modules


@role_required("ops", "events", "finance", "media")
def approvals(request):
    kind = request.GET.get("kind", "")
    if request.method == "POST":
        a = get_object_or_404(Approval, pk=request.POST["approval"])
        if not can_decide(request.user, a):
            return render(request, "403.html", status=403)
        try:
            decide(a, request.user, request.POST.get("action") == "approve", request.POST.get("note", ""))
            messages.success(
                request, f"{'Approved' if request.POST.get('action') == 'approve' else 'Declined'}: {a.title}"
            )
        except (NotAllowed, IntegrityError) as e:
            messages.error(
                request, str(e) if isinstance(e, NotAllowed) else "The person who asked can't decide."
            )
        return redirect(request.get_full_path())
    waiting = Approval.objects.filter(status="pending").select_related("requested_by")
    waiting = [a for a in waiting if can_decide(request.user, a, ignore_self=True)]
    shown = [a for a in waiting if not kind or a.kind == kind]
    base = reverse("hub:approvals")
    rows = []
    for a in shown:
        mine = a.requested_by_id == request.user.pk
        title = ui.link(a.title, KIND_LINKS[a.kind](a)) if a.kind in KIND_LINKS else a.title
        act = (
            ui.tag("You asked: someone else decides", "warn")
            if mine
            else format_html(
                '<form method="post" class="inline-form"><input type="hidden" name="csrfmiddlewaretoken" value="{}">'
                '<input type="hidden" name="approval" value="{}"><button type="submit" name="action" value="approve">Approve</button> '
                '<button type="submit" class="secondary" name="action" value="decline">Decline</button></form>',
                get_token(request),
                a.pk,
            )
        )
        rows.append(
            [
                title,
                a.get_kind_display(),
                format_html(
                    "{}<br><span class='meta'>{}</span>", a.requested_by.display_name, ui.when(a.requested_at)
                ),
                a.detail or "—",
                act,
            ]
        )
    counts = {k: sum(1 for a in waiting if a.kind == k) for k, _ in Approval.Kind.choices}
    return ui.page(
        request,
        "Approvals",
        lede="Everything waiting on someone, across the hub. Nobody approves their own request.",
        filters=[(f"All ({len(waiting)})", base, not kind)]
        + [
            (f"{label} ({counts[k]})", f"{base}?kind={k}", kind == k)
            for k, label in Approval.Kind.choices
            if counts[k]
        ],
        cols=[("What", ""), ("Kind", ""), ("Asked by", ""), ("Details", ""), ("", "")],
        rows=rows,
        empty="Nothing waiting.",
    )


DECIDERS = {
    "role": ("ops",),
    "refund": ("finance",),
    "post": ("events",),
    "campaign": ("events", "media"),
    "event": ("events",),
}


def can_decide(user, approval, ignore_self=False):
    if not user.has_role(*DECIDERS.get(approval.kind, ("ops",))):
        return False
    return ignore_self or approval.requested_by_id != user.pk


# ---------- Audit ----------
@role_required("ops")
def audit_log(request):
    q = request.GET.get("q", "").strip()
    entries = AuditLog.objects.all()
    if q:
        entries = entries.filter(
            Q(summary__icontains=q) | Q(actor_name__icontains=q) | Q(action__icontains=q)
        )
    entries = entries[:200]
    rows = [
        [
            format_html("<span class='mono'>{}</span>", ui.when(e.at)),
            e.actor_name or "System",
            e.summary,
            format_html("<span class='meta mono'>{}</span>", e.action),
        ]
        for e in entries
    ]
    return ui.page(
        request,
        "Audit log",
        lede=f"Who did what, when. Kept for {setting('audit_retention_months')} months and can't be edited, even by admins.",
        above=format_html(
            '<form method="get" class="filters"><input name="q" value="{}" placeholder="Filter by person, action or record" aria-label="Filter"></form>',
            q,
        ),
        cols=[("When", ""), ("Who", ""), ("What", ""), ("Action", "")],
        rows=rows,
        empty="No entries match.",
    )


# ---------- Settings ----------
@role_required("ops")
def hub_settings(request):
    current = {k: setting(k) for k in SETTINGS}
    form = SettingsForm(request.POST or None, initial_values=current)
    if request.method == "POST" and form.is_valid():
        for k in SETTINGS:
            set_setting(k, form.cleaned_data[k], request.user)
        messages.success(request, "Settings saved.")
        return redirect("hub:settings")
    return ui.form_page(
        request,
        "Hub settings",
        form,
        submit="Save settings",
        lede="Limits every module follows. Each change is written to the audit log.",
    )


# ---------- Today ----------
TODAY_CARDS = []  # functions(request) -> list of (label, value, note); modules append
TODAY_SECTIONS = []  # functions(request) -> (title, html) or None


@role_required("ops")
def today(request):
    stats = [s for fn in TODAY_CARDS for s in fn(request)]
    stats.append(("Approvals", Approval.objects.filter(status="pending").count(), "waiting"))
    sections = [s for fn in TODAY_SECTIONS if (s := fn(request))]
    below = format_html_join("", "<h2 class='section-title'>{}</h2>{}", sections)
    return ui.page(
        request, "Today at the hub", lede=timezone.localdate().strftime("%A %-d %B"), stats=stats, below=below
    )
