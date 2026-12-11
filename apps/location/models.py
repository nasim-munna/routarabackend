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
    mock = models.BooleanField(null=True, help_text="True when the phone said the location came from a fake GPS app. Empty from app versions before 1.3.0.")
    accuracy_m = models.FloatField(null=True, blank=True)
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


class GpsAlert(CompanyOwned):
    """A sign that a rep's location was faked: the phone reported a fake GPS
    app, or the rep moved faster than anyone can travel. Managers review these."""

    class Kind(models.TextChoices):
        FAKE_GPS = "FAKE_GPS", "Fake GPS app"
        IMPOSSIBLE_JUMP = "IMPOSSIBLE_JUMP", "Impossible jump"

    class Source(models.TextChoices):
        LIVE = "LIVE", "Live tracking"
        CHECK_IN = "CHECK_IN", "Check-in"
        CHECK_OUT = "CHECK_OUT", "Check-out"
        VISIT = "VISIT", "Visit"
        OUTLET = "OUTLET", "Outlet location"

    user = models.ForeignKey("users.User", on_delete=models.CASCADE, related_name="gps_alerts")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    source = models.CharField(max_length=20, choices=Source.choices)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    detail = models.CharField(max_length=200, blank=True)
    blocked = models.BooleanField(default=False, help_text="The action was refused.")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["user", "created_at"]), models.Index(fields=["created_at"])]

    def __str__(self):
        return f"{self.user_id} {self.kind} @ {self.created_at.isoformat()}"
