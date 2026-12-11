from rest_framework import serializers
from rest_framework.views import APIView

from common.exceptions import ClientException
from common.response import success_response

from .models import DeviceToken


class DeviceSerializer(serializers.Serializer):
    token = serializers.CharField(max_length=255)
    platform = serializers.ChoiceField(choices=["android", "ios", "web"], default="android")


class DeviceView(APIView):
    """The signed-in person's phone, for push notifications. POST adds it (or
    moves it from whoever used the phone before); DELETE removes it on sign-out."""

    def post(self, request):
        serializer = DeviceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        DeviceToken.objects.update_or_create(
            token=serializer.validated_data["token"],
            defaults={"user": request.user, "platform": serializer.validated_data["platform"]},
        )
        return success_response("Notifications are on for this device.", status=201)

    def delete(self, request):
        token = str(request.data.get("token") or request.query_params.get("token") or "").strip()
        if not token:
            raise ClientException("Say which device to remove.")
        DeviceToken.objects.filter(user=request.user, token=token).delete()
        return success_response("Notifications are off for this device.")
