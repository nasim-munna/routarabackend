from django.db.models import Q
from django.core.exceptions import PermissionDenied
from django_filters.rest_framework import DjangoFilterBackend
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.filters import SearchFilter
from rest_framework.response import Response

from common.exceptions import ClientException
from common.permissions import role_required
from common.response import success_response
from common.roles import Role
from common.viewsets import STAFF_ROLES
from notification.services import notify_decision
from users.selectors import visible_field_staff

from .models import Decision, LeaveRequest
from .serializers import LeaveRequestSerializer

FIELD_ROLES = (Role.EMPLOYEE, Role.MANAGER)
EVERYONE = (*STAFF_ROLES, Role.EMPLOYEE)


class StaffRequestViewSet(mixins.CreateModelMixin, mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Staff see and cancel their own requests. Supervisors see, and decide,
    those of the people they supervise, but never their own."""

    filter_backends = [DjangoFilterBackend, SearchFilter]
    search_fields = ["employee__first_name", "employee__last_name", "employee__email"]

    def get_permissions(self):
        roles = FIELD_ROLES if self.action in ("create", "cancel") else STAFF_ROLES if self.action in ("approve", "reject") else EVERYONE
        return [role_required(*roles)()]

    def get_queryset(self):
        user = self.request.user
        return super().get_queryset().filter(Q(employee=user) | Q(employee__in=visible_field_staff(user)))

    def perform_create(self, serializer):
        serializer.save(employee=self.request.user)

    def _open(self):
        record = self.get_object()
        if record.status != Decision.PENDING:
            raise ClientException("This has already been decided.")
        return record

    def _decidable(self):
        record = self._open()
        if not visible_field_staff(self.request.user).filter(pk=record.employee_id).exists():
            raise PermissionDenied("You can't decide this request.")
        return record

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        record = self._decidable()
        record.status = Decision.APPROVED
        record.decided_by = request.user
        record.save(update_fields=["status", "decided_by", "updated_at"])
        notify_decision(record)
        return Response(self.get_serializer(record).data)

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        reason = str(request.data.get("reason", "")).strip()
        if not reason:
            raise ClientException("Give a reason for rejecting this.")
        record = self._decidable()
        record.status = Decision.REJECTED
        record.decided_by = request.user
        record.rejection_reason = reason[:300]
        record.save(update_fields=["status", "decided_by", "rejection_reason", "updated_at"])
        notify_decision(record)
        return Response(self.get_serializer(record).data)

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        record = self._open()
        if record.employee_id != request.user.id:
            raise PermissionDenied("You can only cancel your own request.")
        record.status = Decision.CANCELLED
        record.save(update_fields=["status", "updated_at"])
        return Response(self.get_serializer(record).data)

    def finalize_response(self, request, response, *args, **kwargs):
        wrapped = isinstance(response.data, dict) and "success" in response.data
        if isinstance(response, Response) and response.status_code < 400 and not wrapped:
            response = success_response(data=response.data, status=response.status_code)
        return super().finalize_response(request, response, *args, **kwargs)


class LeaveRequestViewSet(StaffRequestViewSet):
    queryset = LeaveRequest.objects.select_related("employee")
    serializer_class = LeaveRequestSerializer
    filterset_fields = ["status", "employee", "kind"]
