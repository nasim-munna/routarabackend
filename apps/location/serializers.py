from rest_framework import serializers

from .models import GpsAlert, LocationSnapshot


class LocationSnapshotSerializer(serializers.ModelSerializer):
    class Meta:
        model = LocationSnapshot
        fields = ("id", "user", "latitude", "longitude", "mock", "accuracy_m", "created_at")
        read_only_fields = fields


class GpsAlertSerializer(serializers.ModelSerializer):
    user_name = serializers.CharField(source="user.get_full_name", read_only=True)
    division_name = serializers.CharField(source="user.division.name", read_only=True, default=None)
    territory_name = serializers.CharField(source="user.territory.name", read_only=True, default=None)
    kind_label = serializers.CharField(source="get_kind_display", read_only=True)
    source_label = serializers.CharField(source="get_source_display", read_only=True)

    class Meta:
        model = GpsAlert
        fields = (
            "id", "user", "user_name", "division_name", "territory_name", "kind", "kind_label",
            "source", "source_label", "latitude", "longitude", "detail", "blocked", "created_at",
        )
        read_only_fields = fields
