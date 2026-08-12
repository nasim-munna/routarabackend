from rest_framework import serializers

from .models import District, Division


class DivisionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Division
        fields = ("id", "name", "bn_name", "url")
        read_only_fields = fields


class DistrictSerializer(serializers.ModelSerializer):
    class Meta:
        model = District
        fields = ("id", "division", "name", "bn_name", "url", "latitude", "longitude")
        read_only_fields = fields
