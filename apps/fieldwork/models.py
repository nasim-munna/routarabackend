from datetime import time

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.utils import timezone

from common.models import TimeStampedModel
from tenancy.models import CompanyOwned


def visit_photo_path(visit, filename):
    """Each company's photos in their own folder. The file name is random
    (see VisitPhotoView), so a photo's address can't be guessed."""
    return f"visits/{visit.company_id}/{timezone.now():%Y/%m}/{filename}"


class FieldSettings(CompanyOwned, TimeStampedModel):
    """A company's field rules, set by its admin. Each company has one row."""

    snapshot_minutes = models.PositiveIntegerField(default=15, validators=[MinValueValidator(1), MaxValueValidator(240)])
    order_radius_m = models.PositiveIntegerField(default=100, validators=[MinValueValidator(20), MaxValueValidator(2000)])
    photo_required = models.BooleanField(default=False)
    max_discount_percent = models.DecimalField(
        max_digits=5, decimal_places=2, default=0, validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text="Zero means reps can't give a discount.",
    )
    require_gps_check = models.BooleanField(
        default=False,
        help_text="Reps must use app 1.3.0 or later, which checks for fake GPS, to check in.",
    )
    checkin_reminder_at = models.TimeField(
        null=True, blank=True, default=time(10, 0),
        help_text="Reps who haven't checked in by this time get a reminder on their phone. Empty turns it off.",
    )
    off_days = models.CharField(
        max_length=20, blank=True, default="5",
        help_text="Weekly days off, as ISO weekday numbers (1 Monday … 7 Sunday), comma separated. No reminders on these days.",
    )

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["company"], name="one_field_settings_per_company"),
        ]

    @classmethod
    def load(cls):
        """The current company's rules, made with the defaults the first time."""
        return cls.objects.get_or_create()[0]

    def off_day_numbers(self):
        return {int(part) for part in self.off_days.split(",") if part.strip().isdigit()}


class NonProductiveReason(CompanyOwned, TimeStampedModel):
    """Why a visit ended without an order."""

    name = models.CharField(max_length=120)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["company", "name"], name="unique_nonproductivereason_name_per_company"),
        ]
        ordering = ["name"]

    def __str__(self):
        return self.name


class Visit(CompanyOwned, TimeStampedModel):
    """One call on an outlet. `client_id` is made on the phone, so a retry
    after a dropped connection can never record the same visit twice."""

    class Outcome(models.TextChoices):
        PRODUCTIVE = "PRODUCTIVE", "Productive"
        NON_PRODUCTIVE = "NON_PRODUCTIVE", "Non-productive"

    client_id = models.UUIDField(unique=True)
    employee = models.ForeignKey("users.User", on_delete=models.PROTECT, related_name="visits")
    outlet = models.ForeignKey("trade.Outlet", on_delete=models.PROTECT, related_name="visits")
    beat = models.ForeignKey("planning.Beat", on_delete=models.SET_NULL, null=True, blank=True, related_name="visits")
    date = models.DateField()
    captured_at = models.DateTimeField()
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    distance_m = models.FloatField(null=True, blank=True)
    within_range = models.BooleanField(null=True)
    mock = models.BooleanField(null=True, help_text="True when the phone said the location came from a fake GPS app. Empty from app versions before 1.3.0.")
    accuracy_m = models.FloatField(null=True, blank=True)
    outcome = models.CharField(max_length=20, choices=Outcome.choices)
    reason = models.ForeignKey(NonProductiveReason, on_delete=models.PROTECT, null=True, blank=True, related_name="visits")
    note = models.CharField(max_length=300, blank=True)
    photo = models.ImageField(upload_to=visit_photo_path, null=True, blank=True)

    class Meta:
        ordering = ["-captured_at"]
        indexes = [models.Index(fields=["employee", "date"]), models.Index(fields=["date"])]


class Order(CompanyOwned, TimeStampedModel):
    class Kind(models.TextChoices):
        REGULAR = "REGULAR", "Regular"
        READY_SALE = "READY_SALE", "Ready sale"

    class Status(models.TextChoices):
        SUBMITTED = "SUBMITTED", "Submitted"
        CANCELLED = "CANCELLED", "Cancelled"

    client_id = models.UUIDField(unique=True)
    visit = models.ForeignKey(Visit, on_delete=models.SET_NULL, null=True, blank=True, related_name="orders")
    employee = models.ForeignKey("users.User", on_delete=models.PROTECT, related_name="orders")
    outlet = models.ForeignKey("trade.Outlet", on_delete=models.PROTECT, related_name="orders")
    distributor = models.ForeignKey("trade.Distributor", on_delete=models.PROTECT, related_name="orders")
    date = models.DateField()
    captured_at = models.DateTimeField()
    kind = models.CharField(max_length=20, choices=Kind.choices, default=Kind.REGULAR)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.SUBMITTED)
    gross_total = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    discount_percent = models.DecimalField(max_digits=5, decimal_places=2, default=0)
    discount_amount = models.DecimalField(max_digits=14, decimal_places=2, default=0)
    total = models.DecimalField(max_digits=14, decimal_places=2, help_text="What the outlet pays, after discount.")
    note = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-captured_at"]
        indexes = [models.Index(fields=["employee", "date"]), models.Index(fields=["date", "status"])]


class OrderLine(CompanyOwned):
    """Prices are copied in, so later price changes never rewrite an order."""

    order = models.ForeignKey(Order, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="order_lines")
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    trade_price = models.DecimalField(max_digits=12, decimal_places=2)
    mrp = models.DecimalField(max_digits=12, decimal_places=2)
    amount = models.DecimalField(max_digits=14, decimal_places=2)


class DayEnd(CompanyOwned, TimeStampedModel):
    employee = models.ForeignKey("users.User", on_delete=models.CASCADE, related_name="day_ends")
    date = models.DateField()
    closed_at = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=["employee", "date"], name="unique_day_end")]
