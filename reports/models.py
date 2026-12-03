from django.conf import settings
from django.db import models
from django.utils import timezone


class Question(models.Model):
    """Every question asked of the assistant, with the answer and which data areas it was allowed to read."""

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="+")
    text = models.CharField(max_length=500)
    answer = models.TextField()
    areas = models.JSONField(default=list)
    by_model = models.BooleanField(default=False)
    at = models.DateTimeField(default=timezone.now)

    class Meta:
        ordering = ["-at"]

    def __str__(self):
        return self.text
