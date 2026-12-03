from django.db import models

from events.models import Event


class TicketType(models.Model):
    """A priced kind of ticket for one event: early bird, general, member. Never sold past its places."""

    event = models.ForeignKey(Event, on_delete=models.CASCADE, related_name="ticket_types")
    name = models.CharField(max_length=60)
    price_kobo = models.PositiveBigIntegerField(default=0)
    places = models.PositiveIntegerField()
    sold = models.PositiveIntegerField(default=0, editable=False)
    sales_end = models.DateTimeField(null=True, blank=True)
    members_only = models.BooleanField(default=False)

    class Meta:
        ordering = ["price_kobo"]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(sold__lte=models.F("places")), name="ticket_type_not_oversold"
            )
        ]

    def __str__(self):
        return f"{self.name} · {self.event}"

    @property
    def price_naira(self):
        return self.price_kobo // 100

    @property
    def price_label(self):
        return f"₦{self.price_kobo // 100:,}" if self.price_kobo else "Free"

    @property
    def on_sale(self):
        from django.utils import timezone

        return self.sold < self.places and (self.sales_end is None or self.sales_end > timezone.now())
