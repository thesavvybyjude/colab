from django.conf import settings
from django.db import models
from django.utils import timezone

CHANNELS = [
    ("ig_post", "Instagram post"),
    ("ig_story", "Instagram story"),
    ("linkedin", "LinkedIn"),
    ("whatsapp", "WhatsApp status"),
    ("x", "X"),
    ("site", "Website card"),
]
STYLES = [("bold", "Bold green"), ("clean", "Clean light"), ("night", "Night")]


class Publication(models.Model):
    """One approved event or course turned into posts. Posting itself is done by a person; Hub OS records it."""

    class Status(models.TextChoices):
        DRAFT = "draft", "Draft"
        PENDING = "pending", "Waiting for approval"
        APPROVED = "approved", "Approved"
        DECLINED = "declined", "Changes asked"
        POSTED = "posted", "Posted"

    event = models.ForeignKey(
        "events.Event", null=True, blank=True, on_delete=models.CASCADE, related_name="publications"
    )
    course = models.ForeignKey(
        "courses.Course", null=True, blank=True, on_delete=models.CASCADE, related_name="publications"
    )
    style = models.CharField(max_length=10, choices=STYLES, default="bold")
    caption = models.TextField()
    image = models.FileField(
        upload_to="publicity/",
        blank=True,
        help_text="Your own image (PNG or JPG) instead of the generated one",
    )
    channels = models.JSONField(default=list)
    scheduled_for = models.DateTimeField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.DRAFT)
    posted = models.JSONField(default=dict, blank=True, help_text="channel -> {url, at, by}")
    approval = models.ForeignKey(
        "hub.Approval", null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["scheduled_for", "-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(event__isnull=False) | models.Q(course__isnull=False),
                name="publication_about_something",
            )
        ]

    def __str__(self):
        return f"Publicity: {self.subject_title}"

    @property
    def subject_title(self):
        return self.event.title if self.event_id else self.course.title

    def channel_labels(self):
        d = dict(CHANNELS)
        return [d.get(c, c) for c in self.channels]
