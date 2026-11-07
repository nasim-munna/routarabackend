from rest_framework import serializers

from common.exceptions import ClientException
from common.roles import Role

from .models import Distributor, Outlet, OutletChannel


class DistributorSerializer(serializers.ModelSerializer):
    territory_names = serializers.SerializerMethodField()

    class Meta:
        model = Distributor
        fields = ("id", "code", "name", "owner_name", "phone", "address", "territories", "territory_names", "is_active")

    def get_territory_names(self, obj):
        return [territory.name for territory in obj.territories.all()]


class OutletChannelSerializer(serializers.ModelSerializer):
    class Meta:
        model = OutletChannel
        fields = ("id", "name", "is_active")


class OutletSerializer(serializers.ModelSerializer):
    channel_name = serializers.CharField(source="channel.name", read_only=True)
    territory_name = serializers.CharField(source="territory.name", read_only=True)
    distributor_name = serializers.CharField(source="distributor.name", read_only=True)

    class Meta:
        model = Outlet
        fields = (
            "id", "code", "name", "name_bn", "owner_name", "phone", "address", "address_bn",
            "channel", "channel_name", "territory", "territory_name", "distributor", "distributor_name",
            "latitude", "longitude", "status", "rejection_reason", "is_active",
        )
        read_only_fields = ("code", "status", "rejection_reason")

    def validate(self, attrs):
        def current(field):
            return attrs.get(field, getattr(self.instance, field, None))

        territory, distributor = current("territory"), current("distributor")
        user = self.context["request"].user

        if user.role == Role.MANAGER and territory.division_id != user.division_id:
            raise ClientException("You can only manage outlets in your division.")
        if not distributor.territories.filter(pk=territory.pk).exists():
            raise ClientException("This distributor doesn't serve that territory.")
        if (current("latitude") is None) != (current("longitude") is None):
            raise ClientException("Set both latitude and longitude, or neither.")
        return attrs
