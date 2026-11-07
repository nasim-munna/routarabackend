from rest_framework import serializers

from .models import Beat


class BeatSerializer(serializers.ModelSerializer):
    territory_name = serializers.CharField(source="territory.name", read_only=True)
    outlet_count = serializers.IntegerField(read_only=True)

    class Meta:
        model = Beat
        fields = ("id", "territory", "territory_name", "name", "code", "outlet_count", "is_active")


class BeatOutletsSerializer(serializers.Serializer):
    outlet_ids = serializers.ListField(child=serializers.IntegerField(), allow_empty=True)


class ItineraryDayInput(serializers.Serializer):
    date = serializers.DateField()
    beat = serializers.IntegerField()


class ItinerarySerializer(serializers.Serializer):
    employee = serializers.IntegerField()
    month = serializers.CharField()
    days = ItineraryDayInput(many=True)


class TargetRowInput(serializers.Serializer):
    employee = serializers.IntegerField()
    amount = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=0)


class TargetsSerializer(serializers.Serializer):
    month = serializers.CharField()
    rows = TargetRowInput(many=True)
