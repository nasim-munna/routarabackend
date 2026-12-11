from django.shortcuts import get_object_or_404
from django.utils.dateparse import parse_date
from rest_framework import generics
from rest_framework.views import APIView

from common.dates import business_day_bounds
from common.exceptions import ClientException
from common.permissions import authorize_can_view_user_data, role_required
from users.selectors import visible_field_staff
from common.response import success_response
from common.roles import Role
from users.models import User

from .models import GpsAlert, LocationSnapshot
from .serializers import GpsAlertSerializer, LocationSnapshotSerializer
from .services import get_daily_distance_km, get_live_positions


class LocationSnapshotListView(generics.ListAPIView):
    """Historical location trail for a single user on a given date. Scoped
    by the same visibility matrix as everywhere else - fixes the legacy bug
    where any Admin could query any user's history regardless of division
    (Manager is now division-scoped here too, unlike the old Location
    endpoint which only checked SUPER_ADMIN/ADMIN with no division check
    at all)."""

    serializer_class = LocationSnapshotSerializer

    def get_queryset(self):
        target_user = get_object_or_404(User, pk=self.kwargs["user_id"], is_deleted=False)
        authorize_can_view_user_data(self.request.user, target_user, action="view location history")

        queryset = LocationSnapshot.objects.filter(user_id=target_user.id)

        date_str = self.request.query_params.get("date")
        if date_str:
            date = parse_date(date_str)
            if date is None:
                raise ClientException("`date` must be in YYYY-MM-DD format.")
            start, end = business_day_bounds(date)
            queryset = queryset.filter(created_at__gte=start, created_at__lt=end)

        return queryset.order_by("created_at")

    def list(self, request, *args, **kwargs):
        response = super().list(request, *args, **kwargs)

        date_str = request.query_params.get("date")
        if date_str:
            response.data["data"]["distance_km"] = get_daily_distance_km(
                self.kwargs["user_id"], parse_date(date_str)
            )

        return response


class LivePositionsView(APIView):
    """Current position of everyone the caller supervises."""

    permission_classes = [role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.MANAGER)]

    def get(self, request):
        return success_response("Live positions retrieved successfully.", get_live_positions(request.user))


class GpsAlertListView(generics.ListAPIView):
    """Fake GPS and impossible-jump alerts for the people the caller
    supervises, newest first. Filter by `date` (one day) or `from` and `to`
    (a range of days), and by `user`."""

    serializer_class = GpsAlertSerializer
    permission_classes = [role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.MANAGER)]

    def _day(self, name):
        value = self.request.query_params.get(name)
        if not value:
            return None
        day = parse_date(value)
        if day is None:
            raise ClientException(f"`{name}` must be in YYYY-MM-DD format.")
        return day

    def get_queryset(self):
        queryset = GpsAlert.objects.filter(user__in=visible_field_staff(self.request.user)).select_related(
            "user", "user__division", "user__territory"
        )

        first = self._day("date") or self._day("from")
        last = self._day("date") or self._day("to")
        if first:
            queryset = queryset.filter(created_at__gte=business_day_bounds(first)[0])
        if last:
            queryset = queryset.filter(created_at__lt=business_day_bounds(last)[1])

        user_id = self.request.query_params.get("user")
        if user_id:
            if not user_id.isdigit():
                raise ClientException("`user` must be a number.")
            queryset = queryset.filter(user_id=int(user_id))

        kind = self.request.query_params.get("kind")
        if kind:
            if kind not in GpsAlert.Kind.values:
                raise ClientException("Unknown alert kind.")
            queryset = queryset.filter(kind=kind)

        return queryset.order_by("-created_at", "-id")
