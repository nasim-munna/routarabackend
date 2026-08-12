from django.shortcuts import get_object_or_404
from django.utils.dateparse import parse_date
from rest_framework import generics

from common.exceptions import ClientException
from common.permissions import authorize_can_view_user_data
from users.models import User

from .models import LocationSnapshot
from .serializers import LocationSnapshotSerializer
from .services import get_daily_distance_km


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
            queryset = queryset.filter(created_at__date=date)

        return queryset.order_by("created_at")

    def list(self, request, *args, **kwargs):
        response = super().list(request, *args, **kwargs)

        date_str = request.query_params.get("date")
        if date_str:
            response.data["data"]["distance_km"] = get_daily_distance_km(
                self.kwargs["user_id"], parse_date(date_str)
            )

        return response
