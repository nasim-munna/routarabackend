from django.db import models
from tenancy.models import CompanyOwned


class Attendance(CompanyOwned):
    """Matches the legacy table_attendance shape: a flat, append-only
    CHECK_IN/CHECK_OUT event log reconstructed into in/out "blocks" at read
    time (see attendance/services.py) - not a row-per-day record."""

    class Type(models.TextChoices):
        CHECK_IN = "CHECK_IN", "Check In"
        CHECK_OUT = "CHECK_OUT", "Check Out"

    user = models.ForeignKey("users.User", on_delete=models.CASCADE, related_name="attendance_records")
    date = models.DateField()
    timestamp = models.DateTimeField()
    type = models.CharField(max_length=20, choices=Type.choices)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    mock = models.BooleanField(null=True, help_text="True when the phone said the location came from a fake GPS app. Empty from app versions before 1.3.0.")
    accuracy_m = models.FloatField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["timestamp"]
        indexes = [
            models.Index(fields=["user", "date"]),
            models.Index(fields=["date"]),
        ]

    def __str__(self):
        return f"{self.user_id} {self.type} @ {self.timestamp.isoformat()}"
