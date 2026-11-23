from django.contrib.gis.db import models as gis_models
from django.contrib.gis.geos import Point
from django.db import models

from common.models import TimeStampedModel
from tenancy.models import CompanyOwned


class Distributor(CompanyOwned, TimeStampedModel):
    code = models.CharField(max_length=30)
    name = models.CharField(max_length=200)
    owner_name = models.CharField(max_length=200, blank=True)
    phone = models.CharField(max_length=50, blank=True)
    address = models.TextField(blank=True)
    territories = models.ManyToManyField("territory.Territory", related_name="distributors")
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["company", "code"], name="unique_distributor_code_per_company"),
        ]
        ordering = ["name"]

    def __str__(self):
        return self.name


class OutletChannel(CompanyOwned, TimeStampedModel):
    """The kind of shop, such as grocery or pharmacy."""

    name = models.CharField(max_length=120)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["company", "name"], name="unique_outletchannel_name_per_company"),
        ]
        ordering = ["name"]

    def __str__(self):
        return self.name


class Outlet(CompanyOwned, TimeStampedModel):
    """A shop. New ones pass two checks before they can be planned: a Manager
    verifies it's real, then an Admin approves it."""

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        VERIFIED = "VERIFIED", "Verified"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    client_id = models.UUIDField(unique=True, null=True, blank=True, help_text="Made on the phone for outlets tagged in the field.")
    code = models.CharField(max_length=30, blank=True, null=True)
    name = models.CharField(max_length=200)
    name_bn = models.CharField(max_length=200, blank=True)
    owner_name = models.CharField(max_length=200, blank=True)
    phone = models.CharField(max_length=50, blank=True)
    address = models.TextField(blank=True)
    address_bn = models.TextField(blank=True)
    channel = models.ForeignKey(OutletChannel, on_delete=models.PROTECT, related_name="outlets")
    territory = models.ForeignKey("territory.Territory", on_delete=models.PROTECT, related_name="outlets")
    distributor = models.ForeignKey(Distributor, on_delete=models.PROTECT, related_name="outlets")
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    location = gis_models.PointField(geography=True, null=True, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    rejection_reason = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey("users.User", on_delete=models.SET_NULL, null=True, related_name="outlets_created")
    verified_by = models.ForeignKey("users.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="outlets_verified")
    approved_by = models.ForeignKey("users.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="outlets_approved")
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["company", "code"], name="unique_outlet_code_per_company"),
        ]
        ordering = ["name"]
        indexes = [models.Index(fields=["territory", "status"])]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        has_point = self.latitude is not None and self.longitude is not None
        self.location = Point(self.longitude, self.latitude) if has_point else None
        super().save(*args, **kwargs)
