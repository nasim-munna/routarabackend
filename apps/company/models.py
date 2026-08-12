from django.contrib.gis.db import models as gis_models
from django.contrib.gis.geos import Point
from django.db import models


class Division(models.Model):
    """Matches the legacy table_division reference data (8 divisions of
    Bangladesh) - seeded via a data migration in Phase 2/9."""

    name = models.CharField(max_length=255, null=True, blank=True)
    bn_name = models.CharField(max_length=255, null=True, blank=True)
    url = models.CharField(max_length=500, null=True, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name or f"Division #{self.pk}"


class District(models.Model):
    """Matches the legacy table_district reference data. `location` is the
    PostGIS geography point derived from latitude/longitude - it's the
    geofence center used by the attendance app's check-in/check-out
    validation (ST_DWithin against ATTENDANCE_GEOFENCE_RADIUS_M)."""

    division = models.ForeignKey(Division, on_delete=models.CASCADE, related_name="districts")
    name = models.CharField(max_length=255, null=True, blank=True)
    bn_name = models.CharField(max_length=255, null=True, blank=True)
    url = models.CharField(max_length=500, null=True, blank=True)
    latitude = models.FloatField(null=True, blank=True)
    longitude = models.FloatField(null=True, blank=True)
    location = gis_models.PointField(geography=True, null=True, blank=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name or f"District #{self.pk}"

    def save(self, *args, **kwargs):
        if self.latitude is not None and self.longitude is not None:
            self.location = Point(self.longitude, self.latitude)
        super().save(*args, **kwargs)
