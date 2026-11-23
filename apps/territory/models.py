from django.db import models

from common.models import TimeStampedModel
from tenancy.models import CompanyOwned


class Region(CompanyOwned, TimeStampedModel):
    """Top of the sales organisation. Separate from company.Division, which
    is the country's administrative map: sales regions are drawn by the
    business and change with it."""

    name = models.CharField(max_length=120)
    code = models.CharField(max_length=30)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["company", "name"], name="unique_region_name_per_company"),
            models.UniqueConstraint(fields=["company", "code"], name="unique_region_code_per_company"),
        ]
        ordering = ["name"]

    def __str__(self):
        return self.name


class Area(CompanyOwned, TimeStampedModel):
    region = models.ForeignKey(Region, on_delete=models.PROTECT, related_name="areas")
    name = models.CharField(max_length=120)
    code = models.CharField(max_length=30)
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["company", "code"], name="unique_area_code_per_company"),
            models.UniqueConstraint(fields=["region", "name"], name="unique_area_name_per_region")]

    def __str__(self):
        return self.name


class Territory(CompanyOwned, TimeStampedModel):
    """The smallest sales unit, where a rep works. `division` ties it to the
    Manager visibility rule used everywhere else."""

    area = models.ForeignKey(Area, on_delete=models.PROTECT, related_name="territories")
    division = models.ForeignKey("company.Division", on_delete=models.PROTECT, related_name="territories")
    name = models.CharField(max_length=120)
    code = models.CharField(max_length=30)
    zone_latitude = models.FloatField(null=True, blank=True)
    zone_longitude = models.FloatField(null=True, blank=True)
    zone_radius_m = models.PositiveIntegerField(null=True, blank=True, help_text="Reps check in inside this circle.")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "territories"
        constraints = [
            models.UniqueConstraint(fields=["company", "code"], name="unique_territory_code_per_company"),
            models.UniqueConstraint(fields=["area", "name"], name="unique_territory_name_per_area")]

    def __str__(self):
        return self.name

    @property
    def has_zone(self):
        return None not in (self.zone_latitude, self.zone_longitude, self.zone_radius_m)
