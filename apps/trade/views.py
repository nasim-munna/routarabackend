from rest_framework.decorators import action
from rest_framework.response import Response

from common.exceptions import ClientException
from common.permissions import role_required
from common.roles import Role
from common.viewsets import ADMIN_ROLES, STAFF_ROLES, SetupViewSet
from tenancy.services import next_number

from .models import Distributor, Outlet, OutletChannel
from .serializers import DistributorSerializer, OutletChannelSerializer, OutletSerializer

Status = Outlet.Status


class DistributorViewSet(SetupViewSet):
    queryset = Distributor.objects.prefetch_related("territories")
    serializer_class = DistributorSerializer
    filterset_fields = ["territories", "is_active"]
    search_fields = ["name", "code", "phone", "owner_name"]
    division_lookup = "territories__division_id"


class OutletChannelViewSet(SetupViewSet):
    queryset = OutletChannel.objects.all()
    serializer_class = OutletChannelSerializer
    pagination_class = None


class OutletViewSet(SetupViewSet):
    read_roles = (*STAFF_ROLES, Role.DISTRIBUTOR)
    queryset = Outlet.objects.select_related("channel", "territory", "distributor")
    serializer_class = OutletSerializer
    write_roles = STAFF_ROLES
    filterset_fields = ["status", "territory", "channel", "distributor", "is_active"]
    search_fields = ["name", "code", "phone", "owner_name"]
    division_lookup = "territory__division_id"

    def get_queryset(self):
        queryset = super().get_queryset()
        user = self.request.user
        if getattr(user, "role", None) == Role.DISTRIBUTOR:
            return queryset.filter(distributor_id=user.distributor_id)
        return queryset

    def perform_create(self, serializer):
        user = self.request.user
        approved = user.role in ADMIN_ROLES
        outlet = serializer.save(
            created_by=user,
            status=Status.APPROVED if approved else Status.PENDING,
            approved_by=user if approved else None,
        )
        outlet.code = f"OL{next_number('OL'):06d}"
        outlet.save(update_fields=["code", "updated_at"])

    def _move(self, allowed_from, **changes):
        outlet = self.get_object()
        if outlet.status not in allowed_from:
            raise ClientException(f"This outlet is {outlet.get_status_display().lower()}, so it can't do that.")
        for field, value in changes.items():
            setattr(outlet, field, value)
        outlet.save()
        return Response(self.get_serializer(outlet).data)

    @action(detail=True, methods=["post"])
    def verify(self, request, pk=None):
        return self._move([Status.PENDING], status=Status.VERIFIED, verified_by=request.user)

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        return self._move([Status.VERIFIED], status=Status.APPROVED, approved_by=request.user)

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        reason = str(request.data.get("reason", "")).strip()
        if not reason:
            raise ClientException("Give a reason for rejecting this outlet.")
        return self._move([Status.PENDING, Status.VERIFIED], status=Status.REJECTED, rejection_reason=reason[:300])

    def get_permissions(self):
        if self.action == "approve":
            return [role_required(*ADMIN_ROLES)()]
        return super().get_permissions()
