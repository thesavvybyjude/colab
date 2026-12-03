from django.conf import settings
from django.core.exceptions import ValidationError
from django.db import models
from django.utils import timezone


class Space(models.Model):
    """A bookable room or area at the hub."""

    name = models.CharField(max_length=100, unique=True)
    capacity = models.PositiveIntegerField(null=True, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class Event(models.Model):
    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        SUBMITTED = "submitted", "Submitted"
        CHANGES_REQUESTED = "changes_requested", "Changes requested"
        APPROVED = "approved", "Approved"
        REJECTED = "rejected", "Rejected"
        CANCELLED = "cancelled", "Cancelled"

    class RegistrationMode(models.TextChoices):
        REGISTRATION = "registration", "Registration"
        OPEN = "open", "Open to all, no registration"

    title = models.CharField(max_length=200)
    description = models.TextField()
    space = models.ForeignKey(Space, on_delete=models.PROTECT, related_name="events")
    start = models.DateTimeField()
    end = models.DateTimeField()
    host_name = models.CharField(max_length=200)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.DRAFT)
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="proposals"
    )
    decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    decided_at = models.DateTimeField(null=True, blank=True)
    decision_reason = models.TextField(blank=True)
    registration_mode = models.CharField(
        max_length=20, choices=RegistrationMode.choices, default=RegistrationMode.REGISTRATION
    )
    capacity = models.PositiveIntegerField(
        null=True, blank=True, help_text="Most people who can register. Leave empty for no limit."
    )
    # Places taken by registrations (walk-ins excluded). The database refuses any value over capacity,
    # and places are claimed with one conditional UPDATE, so simultaneous sign-ups can never overbook.
    registered_count = models.PositiveIntegerField(default=0, editable=False)

    class Meta:
        ordering = ["start"]
        # The no-overlap rule for approved events lives in migration 0002 (database-specific SQL).
        constraints = [
            models.CheckConstraint(
                condition=models.Q(end__gt=models.F("start")),
                name="event_end_after_start",
                violation_error_message="End must be after start.",
            ),
            models.CheckConstraint(
                condition=models.Q(capacity__isnull=True)
                | models.Q(registered_count__lte=models.F("capacity")),
                name="event_registrations_within_capacity",
                violation_error_message="Capacity can't be below the number already registered.",
            ),
        ]

    def __str__(self):
        return self.title

    @property
    def when(self):
        start, end = timezone.localtime(self.start), timezone.localtime(self.end)
        if start.date() == end.date():
            return f"{start:%a %d %b %Y, %H:%M}–{end:%H:%M}"
        return f"{start:%a %d %b %Y, %H:%M} – {end:%a %d %b %Y, %H:%M}"

    @property
    def time_range(self):
        start, end = timezone.localtime(self.start), timezone.localtime(self.end)
        if start.date() == end.date():
            return f"{start:%a} {start:%H:%M}–{end:%H:%M}"
        return f"{start:%a %H:%M} – {end:%a %d %b %H:%M}"

    @property
    def availability(self):
        """A short label for lists: (text, kind) or None when there's nothing worth saying."""
        if not self.takes_registrations:
            return ("Open to all", "plain")
        if self.is_full:
            return ("Full", "done")
        if self.places_left is not None and self.places_left <= 10:
            return (f"{self.places_left} place{'s' if self.places_left != 1 else ''} left", "good")
        return None

    @property
    def has_ended(self):
        return self.end <= timezone.now()

    def find_clash(self):
        """The first approved event in the same space whose time overlaps this one, if any."""
        return (
            Event.objects.filter(
                space_id=self.space_id, status=self.Status.APPROVED, start__lt=self.end, end__gt=self.start
            )
            .exclude(pk=self.pk)
            .first()
        )

    @property
    def takes_registrations(self):
        return self.registration_mode == self.RegistrationMode.REGISTRATION

    @property
    def is_full(self):
        return self.capacity is not None and self.registered_count >= self.capacity

    @property
    def places_left(self):
        return None if self.capacity is None else max(self.capacity - self.registered_count, 0)

    @property
    def host_can_edit(self):
        return self.status in (self.Status.DRAFT, self.Status.CHANGES_REQUESTED)

    def clash_message(self, clash):
        return f"Clashes with “{clash.title}” in {clash.space} ({clash.when})."

    def clean(self):
        if self.capacity is not None and self.capacity < self.registered_count:
            taken = self.registered_count
            raise ValidationError(
                {"capacity": f"{taken} people are already registered, so capacity can't go lower."}
            )
        if self.status != self.Status.APPROVED or not (self.space_id and self.start and self.end):
            return
        if self.end > self.start and (clash := self.find_clash()):
            raise ValidationError(self.clash_message(clash))
