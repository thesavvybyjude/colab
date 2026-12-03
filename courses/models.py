import secrets

from django.conf import settings
from django.db import models
from django.utils import timezone

from events.models import Space


class Course(models.Model):
    title = models.CharField(max_length=200)
    summary = models.CharField(max_length=300)
    description = models.TextField()
    level = models.CharField(max_length=40, default="Beginner")
    price_kobo = models.PositiveBigIntegerField(default=0)
    instalments = models.BooleanField(default=False, help_text="Allow paying in two parts")
    min_attendance_pct = models.PositiveSmallIntegerField(
        default=75, help_text="Attendance needed to complete"
    )
    certificates = models.BooleanField(default=True)
    published = models.BooleanField(default=False)

    class Meta:
        ordering = ["title"]

    def __str__(self):
        return self.title

    @property
    def price_naira(self):
        return self.price_kobo // 100

    @property
    def price_label(self):
        return f"₦{self.price_kobo // 100:,}" if self.price_kobo else "Free"


class Cohort(models.Model):
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name="cohorts")
    name = models.CharField(max_length=80, help_text="e.g. Cohort 3")
    starts = models.DateField()
    ends = models.DateField()
    capacity = models.PositiveIntegerField()
    enrolled_count = models.PositiveIntegerField(default=0, editable=False)
    space = models.ForeignKey(Space, on_delete=models.PROTECT)
    coordinator = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )

    class Meta:
        ordering = ["starts"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(enrolled_count__lte=models.F("capacity")), name="cohort_not_overfilled"
            )
        ]

    def __str__(self):
        return f"{self.course} · {self.name}"

    @property
    def places_left(self):
        return max(self.capacity - self.enrolled_count, 0)


class Session(models.Model):
    """One class. Creating it books the cohort's room in the hub calendar."""

    cohort = models.ForeignKey(Cohort, on_delete=models.CASCADE, related_name="sessions")
    number = models.PositiveSmallIntegerField()
    title = models.CharField(max_length=200)
    start = models.DateTimeField()
    end = models.DateTimeField()
    booking = models.OneToOneField(
        "facilities.Booking", null=True, blank=True, on_delete=models.SET_NULL, related_name="session"
    )

    class Meta:
        ordering = ["start"]
        constraints = [
            models.UniqueConstraint(fields=["cohort", "number"], name="one_session_number_per_cohort")
        ]

    def __str__(self):
        return f"Session {self.number}: {self.title}"


class Enrolment(models.Model):
    class Status(models.TextChoices):
        HELD = "held", "Waiting for payment"
        ACTIVE = "active", "Enrolled"
        COMPLETED = "completed", "Completed"
        CANCELLED = "cancelled", "Cancelled"

    cohort = models.ForeignKey(Cohort, on_delete=models.PROTECT, related_name="enrolments")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="enrolments"
    )
    name = models.CharField(max_length=200)
    phone = models.CharField(max_length=20)
    email = models.EmailField(blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.HELD)
    paid_kobo = models.PositiveBigIntegerField(default=0)
    certificate_code = models.CharField(max_length=12, blank=True)
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["cohort", "phone"],
                condition=~models.Q(status="cancelled"),
                name="one_enrolment_per_phone_per_cohort",
            ),
        ]

    def __str__(self):
        return f"{self.name} · {self.cohort}"

    @property
    def owes_kobo(self):
        return max(self.cohort.course.price_kobo - self.paid_kobo, 0)

    def issue_certificate(self):
        if not self.certificate_code:
            self.certificate_code = "CERT-" + "".join(
                secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(6)
            )


class Attendance(models.Model):
    session = models.ForeignKey(Session, on_delete=models.CASCADE, related_name="attendance")
    enrolment = models.ForeignKey(Enrolment, on_delete=models.CASCADE, related_name="attendance")
    present = models.BooleanField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["session", "enrolment"], name="one_mark_per_session")]

    def __str__(self):
        return f"{self.enrolment.name} @ {self.session}: {'present' if self.present else 'absent'}"


class Material(models.Model):
    cohort = models.ForeignKey(Cohort, on_delete=models.CASCADE, related_name="materials")
    session = models.ForeignKey(
        Session, null=True, blank=True, on_delete=models.SET_NULL, related_name="materials"
    )
    title = models.CharField(max_length=200)
    kind = models.CharField(
        max_length=10, choices=[("material", "Material"), ("exercise", "Exercise")], default="material"
    )
    link = models.URLField(blank=True)
    file = models.FileField(upload_to="materials/", blank=True)
    due = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ["due", "id"]

    def __str__(self):
        return self.title
