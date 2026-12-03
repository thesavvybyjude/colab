from django import forms
from django.contrib import messages
from django.http import HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html, format_html_join
from django.utils.safestring import mark_safe

from courses.models import Course
from events.models import Event
from hub import ui
from hub.access import role_required
from hub.models import Approval
from hub.services import NotAllowed, audit, decide, request_approval

from . import graphics
from .models import CHANNELS, STYLES, Publication


class PubForm(forms.ModelForm):
    channels = forms.MultipleChoiceField(
        choices=CHANNELS, widget=forms.CheckboxSelectMultiple, required=False
    )

    class Meta:
        model = Publication
        fields = ["style", "caption", "channels", "scheduled_for", "image"]
        widgets = {
            "caption": forms.Textarea(attrs={"rows": 7}),
            "scheduled_for": forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M"),
        }


@role_required("media", "events")
def home(request):
    covered = Publication.objects.values_list("event_id", flat=True)
    needs = Event.objects.filter(status="approved", start__gte=timezone.now()).exclude(pk__in=covered)[:20]
    rows = [
        [
            ui.link(p.subject_title, reverse("publishing:open", args=[p.pk])),
            ", ".join(p.channel_labels()) or "—",
            ui.when(p.scheduled_for) if p.scheduled_for else "Not scheduled",
            ui.tag(
                p.get_status_display(),
                {"approved": "good", "posted": "good", "pending": "warn", "declined": "done"}.get(
                    p.status, ""
                ),
            ),
        ]
        for p in Publication.objects.select_related("event", "course")[:100]
    ]
    items = format_html_join(
        "",
        "<li class='checkin-row'><span><strong>{}</strong><br><span class='meta'>{}</span></span><a class='button secondary' href='{}'>Make the graphic</a></li>",
        ((e.title, e.when, reverse("publishing:event", args=[e.pk])) for e in needs),
    ) or mark_safe("<li class='meta' style='padding:10px 0'>Every upcoming event has publicity.</li>")
    above = format_html(
        "<h2 class='section-title' style='margin-top:0'>Approved events without publicity</h2><ul class='event-list'>{}</ul>",
        items,
    )
    return ui.page(
        request,
        "Publicity",
        lede="Every approved event becomes a ready-to-post graphic and caption.",
        above=above,
        cols=[("For", ""), ("Channels", ""), ("When", ""), ("Status", "")],
        rows=rows,
        empty="Nothing made yet.",
    )


def _open_for(request, event=None, course=None):
    p = Publication.objects.filter(event=event, course=course).first()
    if p is None:
        p = Publication(
            event=event, course=course, created_by=request.user, channels=["ig_post", "ig_story", "whatsapp"]
        )
        p.caption = graphics.caption(p)
        p.save()
        audit(
            request.user,
            "publication.created",
            f"{request.user.display_name} started publicity for {p.subject_title}",
            target=("publication", p.pk),
        )
    return redirect("publishing:open", p.pk)


@role_required("media", "events")
def for_event(request, pk):
    return _open_for(request, event=get_object_or_404(Event, pk=pk, status="approved"))


@role_required("media", "courses")
def for_course(request, pk):
    return _open_for(request, course=get_object_or_404(Course, pk=pk))


@role_required("media", "events")
def open_pub(request, pk):
    p = get_object_or_404(Publication.objects.select_related("event__space", "course"), pk=pk)
    form = PubForm(request.POST or None, request.FILES or None, instance=p)
    if request.method == "POST":
        action = request.POST.get("action", "save")
        if action == "posted":
            ch = request.POST.get("channel")
            p.posted[ch] = {
                "url": request.POST.get("url", ""),
                "at": timezone.now().isoformat(),
                "by": request.user.display_name,
            }
            if set(p.channels) <= set(p.posted):
                p.status = "posted"
            p.save(update_fields=["posted", "status"])
            audit(
                request.user,
                "publication.posted",
                f"{request.user.display_name} recorded {p.subject_title} as posted on {dict(CHANNELS).get(ch, ch)}",
                target=("publication", p.pk),
            )
            return redirect("publishing:open", pk)
        if action in ("approve", "decline") and p.approval:
            try:
                decide(p.approval, request.user, action == "approve", request.POST.get("note", ""))
                if action == "decline":
                    Publication.objects.filter(pk=p.pk).update(status="declined")
            except NotAllowed as e:
                messages.error(request, str(e))
            return redirect("publishing:open", pk)
        if form.is_valid():
            p = form.save()
            if action == "regenerate":
                p.caption = graphics.caption(p)
                p.save(update_fields=["caption"])
            if action == "submit" and p.status in ("draft", "declined"):
                p.status = "pending"
                p.approval = request_approval(
                    Approval.Kind.POST,
                    request.user,
                    f"Publicity for {p.subject_title}",
                    detail=", ".join(p.channel_labels()),
                    payload={"publication": p.pk},
                )
                p.save(update_fields=["status", "approval"])
                messages.success(request, "Sent for approval. An event manager other than you signs it off.")
            return redirect("publishing:open", pk)
    can_decide = (
        p.status == "pending"
        and p.approval
        and request.user.has_role("events")
        and p.approval.requested_by_id != request.user.pk
    )
    return render(
        request,
        "publishing/open.html",
        {
            "p": p,
            "form": form,
            "post": graphics.svg(p, "post"),
            "story": graphics.svg(p, "story"),
            "can_decide": can_decide,
            "channels": [(c, label, p.posted.get(c)) for c, label in CHANNELS if c in p.channels],
        },
    )


def svg_file(request, pk, size):
    if not request.user.is_authenticated or not request.user.has_role("media", "events"):
        return HttpResponse(status=403)
    p = get_object_or_404(Publication, pk=pk)
    resp = HttpResponse(graphics.svg(p, size), content_type="image/svg+xml")
    resp["Content-Disposition"] = f'attachment; filename="colab-{p.pk}-{size}.svg"'
    return resp


@role_required("media", "events")
def templates(request):
    sample = Publication.objects.select_related("event", "course").first()
    previews = []
    if sample:
        for key, label in STYLES:
            sample.style = key
            previews.append((label, graphics.svg(sample, "post")))
    return render(request, "publishing/templates.html", {"previews": previews})


@role_required("media", "events")
def approvals(request):
    rows = [
        [
            ui.link(p.subject_title, reverse("publishing:open", args=[p.pk])),
            p.created_by.display_name,
            ", ".join(p.channel_labels()),
        ]
        for p in Publication.objects.filter(status="pending").select_related("created_by", "event", "course")
    ]
    return ui.page(
        request,
        "Waiting for approval",
        lede="Posts need an event manager other than the person who made them.",
        cols=[("For", ""), ("Made by", ""), ("Channels", "")],
        rows=rows,
        empty="Nothing waiting.",
    )


@role_required("media", "events")
def schedule(request):
    rows = []
    for p in Publication.objects.exclude(status="draft").select_related("event", "course"):
        for c in p.channels:
            done = p.posted.get(c)
            rows.append(
                [
                    ui.when(p.scheduled_for) if p.scheduled_for else "—",
                    dict(CHANNELS).get(c, c),
                    ui.link(p.subject_title, reverse("publishing:open", args=[p.pk])),
                    ui.tag("Posted", "good")
                    if done
                    else ui.tag(p.get_status_display(), "warn" if p.status == "pending" else ""),
                ]
            )
    rows.sort(key=lambda r: str(r[0]))
    return ui.page(
        request,
        "Post schedule",
        lede="Every post, on every channel, in one list. Posting is done by hand and recorded here.",
        cols=[("When", ""), ("Channel", ""), ("Post", ""), ("Status", "")],
        rows=rows,
        empty="Nothing scheduled.",
    )
