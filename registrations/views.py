from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.views.decorators.http import require_POST

from events.models import Event

from .forms import RegistrationForm
from .models import Registration
from .services import register


def public_event(pk):
    return get_object_or_404(Event.objects.select_related("space"), pk=pk, status=Event.Status.APPROVED)


@require_POST
def register_view(request, pk):
    event = public_event(pk)
    if not event.takes_registrations or event.has_ended:
        return redirect("event_detail", pk=pk)
    form = RegistrationForm(request.POST)
    if form.is_valid():
        outcome = register(event, **form.cleaned_data)
        if not outcome.full:
            url = reverse("registered", args=[pk, outcome.registration.reference])
            return redirect(f"{url}?existing=1" if outcome.already_registered else url)
        event.refresh_from_db()
    return render(request, "events/detail.html", {"event": event, "form": form})


def registered(request, pk, reference):
    registration = get_object_or_404(
        Registration.objects.select_related("event__space"), event_id=pk, reference=reference
    )
    return render(
        request,
        "registrations/confirmation.html",
        {"registration": registration, "event": registration.event, "existing": "existing" in request.GET},
    )
