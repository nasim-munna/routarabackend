"""Shared base for the sales-setup resources."""

from django.db import transaction
from rest_framework import viewsets
from rest_framework.filters import SearchFilter
from rest_framework.permissions import SAFE_METHODS
from rest_framework.response import Response

from django_filters.rest_framework import DjangoFilterBackend

from common.permissions import role_required
from common.response import success_response
from common.roles import Role

STAFF_ROLES = (Role.SUPER_ADMIN, Role.ADMIN, Role.MANAGER)
ADMIN_ROLES = (Role.SUPER_ADMIN, Role.ADMIN)


class SetupViewSet(viewsets.ModelViewSet):
    """CRUD in the API's {success, message, data} envelope. Staff can read;
    `write_roles` can change. Delete only deactivates, because orders and
    plans keep pointing at these rows. For Managers, `division_lookup`
    narrows everything to their own division."""

    read_roles = STAFF_ROLES
    write_roles = ADMIN_ROLES
    division_lookup = None
    filter_backends = [DjangoFilterBackend, SearchFilter]

    def get_permissions(self):
        roles = self.read_roles if self.request.method in SAFE_METHODS else self.write_roles
        return [role_required(*roles)()]

    def get_queryset(self):
        queryset = super().get_queryset()
        user = self.request.user
        if self.division_lookup and getattr(user, "role", None) == Role.MANAGER:
            return queryset.filter(**{self.division_lookup: user.division_id}).distinct()
        return queryset

    # A name or code already used in the company fails in the database. Its
    # own savepoint keeps the rest of the request's transaction usable, and
    # common.exceptions turns the failure into a normal "already used" error.
    def create(self, request, *args, **kwargs):
        with transaction.atomic():
            return super().create(request, *args, **kwargs)

    def update(self, request, *args, **kwargs):
        with transaction.atomic():
            return super().update(request, *args, **kwargs)

    def perform_destroy(self, instance):
        instance.is_active = False
        instance.save(update_fields=["is_active", "updated_at"])

    def finalize_response(self, request, response, *args, **kwargs):
        already_wrapped = isinstance(response.data, dict) and "success" in response.data
        if isinstance(response, Response) and response.status_code < 400 and not already_wrapped:
            status = 200 if response.status_code == 204 else response.status_code
            response = success_response(data=response.data, status=status)
        return super().finalize_response(request, response, *args, **kwargs)
