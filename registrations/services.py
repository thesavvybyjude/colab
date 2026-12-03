import secrets
from dataclasses import dataclass

from django.db import IntegrityError, transaction
from django.db.models import F, Q

from events.models import Event

from .models import Registration
from .phone import normalise_phone

# No 0/O or 1/I, so a reference read out over the phone can't be misheard.
ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def new_reference():
    return "CLB-" + "".join(secrets.choice(ALPHABET) for _ in range(6))


@dataclass
class Outcome:
    registration: Registration | None = None
    created: bool = False
    already_registered: bool = False
    full: bool = False


def register(event, name, phone, email=""):
    """Register one person for an event, never past capacity and never twice for one phone."""
    number = normalise_phone(phone)
    if number is None:
        raise ValueError("Enter a valid phone number.")

    for _attempt in range(5):
        if existing := Registration.objects.filter(event_id=event.pk, phone=number).first():
            return Outcome(registration=existing, already_registered=True)
        try:
            with transaction.atomic():
                # Claim a place in one statement. The database re-checks the condition under its row
                # lock, so of two simultaneous claims for the last place exactly one updates a row.
                claimed = (
                    Event.objects.filter(pk=event.pk)
                    .filter(Q(capacity__isnull=True) | Q(registered_count__lt=F("capacity")))
                    .update(registered_count=F("registered_count") + 1)
                )
                if not claimed:
                    return Outcome(full=True)
                registration = Registration.objects.create(
                    event_id=event.pk,
                    name=name.strip(),
                    phone=number,
                    email=email.strip(),
                    reference=new_reference(),
                )
            return Outcome(registration=registration, created=True)
        except IntegrityError:
            # Same phone registered a moment ago, or (very rarely) a reference collision: the place
            # claim was rolled back with it, so look again.
            continue
    raise RuntimeError("Could not create a registration reference.")
