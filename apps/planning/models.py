from django.core.validators import MinValueValidator
from django.db import models

from common.models import TimeStampedModel


class Beat(TimeStampedModel):
    """A route of outlets visited in order on one working day."""

    territory = models.ForeignKey("territory.Territory", on_delete=models.PROTECT, related_name="beats")
    name = models.CharField(max_length=120)
    code = models.CharField(max_length=30, unique=True)
    outlets = models.ManyToManyField("trade.Outlet", through="BeatOutlet", related_name="beats")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name


class BeatOutlet(models.Model):
    beat = models.ForeignKey(Beat, on_delete=models.CASCADE, related_name="stops")
    outlet = models.ForeignKey("trade.Outlet", on_delete=models.PROTECT, related_name="beat_stops")
    sequence = models.PositiveIntegerField()

    class Meta:
        ordering = ["sequence"]
        constraints = [models.UniqueConstraint(fields=["beat", "outlet"], name="unique_outlet_per_beat")]


class ItineraryDay(TimeStampedModel):
    """Which beat a person works on one date."""

    employee = models.ForeignKey("users.User", on_delete=models.CASCADE, related_name="itinerary_days")
    date = models.DateField()
    beat = models.ForeignKey(Beat, on_delete=models.PROTECT, related_name="itinerary_days")

    class Meta:
        ordering = ["date"]
        constraints = [models.UniqueConstraint(fields=["employee", "date"], name="unique_itinerary_day")]


class MonthlyTarget(TimeStampedModel):
    employee = models.ForeignKey("users.User", on_delete=models.CASCADE, related_name="monthly_targets")
    month = models.DateField(help_text="First day of the month.")
    amount = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(0)])

    class Meta:
        constraints = [models.UniqueConstraint(fields=["employee", "month"], name="unique_target_per_month")]
