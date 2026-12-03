from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import IntegrityError, connection, transaction
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from .forms import DecisionForm, ProposalForm
from .models import Event


def home(request):
    """Public page: approved events that haven't ended yet, soonest first."""
    events = Event.objects.filter(status=Event.Status.APPROVED, end__gt=timezone.now()).select_related(
        "space"
    )
    return render(request, "events/home.html", {"events": events})


def event_detail(request, pk):
    """Shareable public page for one approved event."""
    from registrations.forms import RegistrationForm

    event = get_object_or_404(Event.objects.select_related("space"), pk=pk, status=Event.Status.APPROVED)
    return render(
        request,
        "events/detail.html",
        {"event": event, "form": RegistrationForm(), "ticket_types": list(event.ticket_types.all())},
    )


def healthz(request):
    """For the host's health check: is the app up and can it reach the database?"""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Exception:
        return JsonResponse({"status": "error", "database": "unreachable"}, status=503)
    return JsonResponse({"status": "ok"})


@login_required
def after_login(request):
    """Send each role to its own starting screen."""
    from hub.nav import nav_for

    nav = nav_for(request.user, "")
    return redirect(nav[0]["links"][0]["url"] if nav else "home")


# Host screens: a host only ever sees proposals they submitted.


def own_proposal(request, pk):
    return get_object_or_404(Event.objects.select_related("space"), pk=pk, submitted_by=request.user)


@login_required
def my_proposals(request):
    proposals = Event.objects.filter(submitted_by=request.user).select_related("space").order_by("-start")
    return render(request, "events/my_proposals.html", {"proposals": proposals})


@login_required
def propose(request):
    form = ProposalForm(request.POST or None, initial={"host_name": request.user.get_full_name()})
    if request.method == "POST" and form.is_valid():
        event = form.save(commit=False)
        event.submitted_by = request.user
        event.status = Event.Status.SUBMITTED
        event.save()
        return redirect("proposal_detail", pk=event.pk)
    return render(request, "events/proposal_form.html", {"form": form, "editing": False})


@login_required
def proposal_detail(request, pk):
    return render(request, "events/proposal_detail.html", {"event": own_proposal(request, pk)})


@login_required
def proposal_edit(request, pk):
    event = own_proposal(request, pk)
    if not event.host_can_edit:
        raise Http404("This proposal can't be edited right now.")
    form = ProposalForm(request.POST or None, instance=event)
    if request.method == "POST" and form.is_valid():
        event = form.save(commit=False)
        event.status = Event.Status.SUBMITTED
        event.save()
        return redirect("proposal_detail", pk=event.pk)
    return render(request, "events/proposal_form.html", {"form": form, "editing": True, "event": event})


# Admin review screens.


def colab_admin_required(view):
    @wraps(view)
    @login_required
    def wrapper(request, *args, **kwargs):
        if not request.user.is_colab_admin:
            raise PermissionDenied
        return view(request, *args, **kwargs)

    return wrapper


@colab_admin_required
def review_list(request):
    waiting = Event.objects.filter(status=Event.Status.SUBMITTED).select_related("space", "submitted_by")
    return render(request, "events/review_list.html", {"waiting": waiting})


DECISIONS = {
    "approve": Event.Status.APPROVED,
    "reject": Event.Status.REJECTED,
    "request_changes": Event.Status.CHANGES_REQUESTED,
}


def decide(pk, action, reason, user):
    """Apply an admin's decision. Returns an error message, or None if it was applied."""
    with transaction.atomic():
        event = Event.objects.select_for_update().select_related("space").get(pk=pk)
        if event.status != Event.Status.SUBMITTED:
            return "This proposal is no longer waiting for a decision."
        if action == "approve" and (clash := event.find_clash()):
            return f"{event.clash_message(clash)} Ask the host for another time."
        if action == "approve":
            from facilities.services import find_clash

            if msg := find_clash(event.space, event.start, event.end, exclude_event=event):
                return f"{msg} Ask the host for another time."
        event.status = DECISIONS[action]
        event.decided_by = user
        event.decided_at = timezone.now()
        event.decision_reason = reason.strip()
        try:
            with transaction.atomic():
                event.save()
        except IntegrityError:
            # Another admin approved a clashing event between our check and our save.
            clash = Event(pk=event.pk, space=event.space, start=event.start, end=event.end).find_clash()
            name = f"“{clash.title}”" if clash else "another event"
            return f"Clashes with {name} that was just approved. Ask the host for another time."
    if event.status == Event.Status.APPROVED:
        from hub import bus
        from hub.services import audit

        audit(
            user, "event.approved", f"{user.display_name} approved {event.title}", target=("event", event.pk)
        )
        bus.event_approved.send(Event, event=event)
    return None


@colab_admin_required
def review_detail(request, pk):
    event = get_object_or_404(Event.objects.select_related("space", "submitted_by"), pk=pk)
    form = DecisionForm(request.POST or None)
    error = None
    if request.method == "POST" and form.is_valid():
        error = decide(pk, form.cleaned_data["action"], form.cleaned_data["reason"], request.user)
        if error is None:
            return redirect("review_list")
    clash = event.find_clash() if event.status == Event.Status.SUBMITTED else None
    return render(
        request, "events/review_detail.html", {"event": event, "form": form, "error": error, "clash": clash}
    )
