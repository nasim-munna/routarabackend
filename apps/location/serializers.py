from rest_framework import serializers

from .models import LocationSnapshot


class LocationSnapshotSerializer(serializers.ModelSerializer):
    class Meta:
        model = LocationSnapshot
        fields = ("id", "user", "latitude", "longitude", "created_at")
        read_only_fields = fields
