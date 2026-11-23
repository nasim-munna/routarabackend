from django.contrib.gis.db import models as gis_models
from django.contrib.gis.geos import Point
from django.db import models
from tenancy.models import CompanyOwned


class LocationSnapshot(CompanyOwned):
    """Matches the legacy table_location_snapshot shape (plain lat/lng kept
    for compatibility/display), plus a PostGIS `location` point used for
    Phase 4's daily-distance-traveled calculation (ST_Length over an
    ordered line of a day's points)."""

    user = models.ForeignKey("users.User", on_delete=models.CASCADE, related_name="location_snapshots")
    latitude = models.FloatField()
    longitude = models.FloatField()
    location = gis_models.PointField(geography=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "created_at"])]

    def __str__(self):
        return f"{self.user_id} @ {self.created_at.isoformat()}"

    def save(self, *args, **kwargs):
        if self.location is None:
            self.location = Point(self.longitude, self.latitude)
        super().save(*args, **kwargs)
