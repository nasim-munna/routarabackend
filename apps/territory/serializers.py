from rest_framework import serializers

from common.exceptions import ClientException

from .models import Area, Region, Territory

MIN_ZONE_RADIUS_M = 50
MAX_ZONE_RADIUS_M = 100_000


class RegionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Region
        fields = ("id", "name", "code", "is_active")


class AreaSerializer(serializers.ModelSerializer):
    region_name = serializers.CharField(source="region.name", read_only=True)

    class Meta:
        model = Area
        fields = ("id", "region", "region_name", "name", "code", "is_active")


class TerritorySerializer(serializers.ModelSerializer):
    area_name = serializers.CharField(source="area.name", read_only=True)
    region = serializers.IntegerField(source="area.region_id", read_only=True)
    region_name = serializers.CharField(source="area.region.name", read_only=True)
    division_name = serializers.CharField(source="division.name", read_only=True)

    class Meta:
        model = Territory
        fields = (
            "id", "area", "area_name", "region", "region_name", "division", "division_name", "name", "code",
            "zone_latitude", "zone_longitude", "zone_radius_m", "is_active",
        )

    def validate(self, attrs):
        def current(field):
            return attrs.get(field, getattr(self.instance, field, None))

        zone = [current("zone_latitude"), current("zone_longitude"), current("zone_radius_m")]
        if any(value is not None for value in zone) and None in zone:
            raise ClientException("A zone needs a centre point and a radius.")
        if zone[2] is not None and not MIN_ZONE_RADIUS_M <= zone[2] <= MAX_ZONE_RADIUS_M:
            raise ClientException(f"Zone radius must be {MIN_ZONE_RADIUS_M} m to {MAX_ZONE_RADIUS_M} m.")
        return attrs
