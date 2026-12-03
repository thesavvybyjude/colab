from django.conf import settings
from django.db import models
from django.utils import timezone


class Inquiry(models.Model):
    """A question from a walk-in, a call or the website. Each one gets an owner and a follow-up date."""

    class Channel(models.TextChoices):
        WEB = "web", "Web form"
        WALK_IN = "walk_in", "Walk-in"
        CALL = "call", "Phone call"
        WHATSAPP = "whatsapp", "WhatsApp"

    class Topic(models.TextChoices):
        MEMBERSHIP = "membership", "Membership"
        HOSTING = "hosting", "Hosting an event"
        PARTNERSHIP = "partnership", "Partnership"
        SPACE = "space", "Renting space or gear"
        OTHER = "other", "Something else"

    class Status(models.TextChoices):
        NEW = "new", "New"
        IN_PROGRESS = "in_progress", "In progress"
        WAITING = "waiting", "Waiting on them"
        DONE = "done", "Done"

    name = models.CharField(max_length=200)
    phone = models.CharField(max_length=20)
    email = models.EmailField(blank=True)
    channel = models.CharField(max_length=10, choices=Channel.choices, default=Channel.WEB)
    topic = models.CharField(max_length=12, choices=Topic.choices, default=Topic.OTHER)
    question = models.TextField()
    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="inquiries"
    )
    follow_up_on = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.NEW)
    converted_user = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="+"
    )
    created_at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["follow_up_on", "-created_at"]

    @property
    def overdue(self):
        return self.status != "done" and self.follow_up_on and self.follow_up_on < timezone.localdate()

    def __str__(self):
        return f"{self.name}: {self.get_topic_display()}"


class InquiryNote(models.Model):
    inquiry = models.ForeignKey(Inquiry, on_delete=models.CASCADE, related_name="notes")
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name="+"
    )
    text = models.TextField()
    at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["at"]

    def __str__(self):
        return self.text[:60]


class Answer(models.Model):
    """Ready answers reception can read out or paste."""

    question = models.CharField(max_length=200)
    answer = models.TextField()

    def __str__(self):
        return self.question
