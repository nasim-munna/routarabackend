from rest_framework import serializers


class CheckInOutSerializer(serializers.Serializer):
    lat = serializers.FloatField(min_value=-90, max_value=90)
    lng = serializers.FloatField(min_value=-180, max_value=180)
    # Sent by app 1.3.0 and later; missing from older apps.
    mock = serializers.BooleanField(required=False, allow_null=True, default=None)
    accuracy = serializers.FloatField(required=False, allow_null=True, default=None, min_value=0, max_value=100_000)
