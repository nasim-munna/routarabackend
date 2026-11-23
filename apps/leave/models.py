from django.db import models

from common.models import TimeStampedModel
from tenancy.models import CompanyOwned


class Decision(models.TextChoices):
    PENDING = "PENDING", "Pending"
    APPROVED = "APPROVED", "Approved"
    REJECTED = "REJECTED", "Rejected"
    CANCELLED = "CANCELLED", "Cancelled"


class StaffRequest(CompanyOwned, TimeStampedModel):
    """Something field staff ask for and a supervisor decides."""

    employee = models.ForeignKey("users.User", on_delete=models.PROTECT, related_name="%(class)ss")
    status = models.CharField(max_length=20, choices=Decision.choices, default=Decision.PENDING)
    decided_by = models.ForeignKey("users.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    rejection_reason = models.CharField(max_length=300, blank=True)

    class Meta:
        abstract = True


class LeaveRequest(StaffRequest):
    class Kind(models.TextChoices):
        CASUAL = "CASUAL", "Casual"
        SICK = "SICK", "Sick"
        ANNUAL = "ANNUAL", "Annual"
        OTHER = "OTHER", "Other"

    kind = models.CharField(max_length=20, choices=Kind.choices)
    start_date = models.DateField()
    end_date = models.DateField()
    reason = models.CharField(max_length=300, blank=True)

    class Meta:
        ordering = ["-start_date", "-id"]
        indexes = [models.Index(fields=["employee", "start_date", "end_date"])]

    @property
    def days(self):
        return (self.end_date - self.start_date).days + 1
