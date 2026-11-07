from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import generics, permissions
from rest_framework.views import APIView
from rest_framework_simplejwt.views import TokenObtainPairView

from common.exceptions import ClientException
from common.permissions import authorize_can_view_user_data, role_required
from common.response import success_response
from common.roles import Role

from .models import User
from .permissions import validate_admin_can_edit_target
from .serializers import (
    CompleteAccountSerializer,
    CreateOperatorSerializer,
    CreateUserSerializer,
    PeopleTrackerTokenObtainPairSerializer,
    UpdatePasswordSerializer,
    UpdatePersonalInfoSerializer,
    UserSerializer,
)


class LoginView(TokenObtainPairView):
    permission_classes = [permissions.AllowAny]
    serializer_class = PeopleTrackerTokenObtainPairSerializer

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        return success_response(
            "Logged in successfully",
            {
                "access_token": data["access"],
                "refresh_token": data["refresh"],
                "is_account_completed": data["is_account_completed"],
                "role": data["role"],
            },
        )


class _CreateUserByRoleView(generics.CreateAPIView):
    """Shared implementation for create-admin/create-manager/create-employee -
    the target role is fixed per subclass, never taken from the request body
    (matches the legacy design: UserResource decides the role, not the client)."""

    serializer_class = CreateUserSerializer
    target_role = None

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data, context={"role": self.target_role})
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return success_response(f"{self.target_role.label} account created successfully")


class CreateAdminView(_CreateUserByRoleView):
    permission_classes = [role_required(Role.SUPER_ADMIN)]
    target_role = Role.ADMIN


class CreateManagerView(_CreateUserByRoleView):
    permission_classes = [role_required(Role.SUPER_ADMIN, Role.ADMIN)]
    target_role = Role.MANAGER


class CreateEmployeeView(_CreateUserByRoleView):
    permission_classes = [role_required(Role.SUPER_ADMIN, Role.ADMIN, Role.MANAGER)]
    target_role = Role.EMPLOYEE


class CreateOperatorView(_CreateUserByRoleView):
    permission_classes = [role_required(Role.SUPER_ADMIN, Role.ADMIN)]
    serializer_class = CreateOperatorSerializer
    target_role = Role.DISTRIBUTOR


class CompleteAccountView(APIView):
    """Operates on the caller's own account - matches the legacy
    account/complete flow (never an arbitrary userId)."""

    def post(self, request):
        serializer = CompleteAccountSerializer(data=request.data, context={"request": request})
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return success_response("User account completed successfully")


class MeView(APIView):
    def get(self, request):
        return success_response("User profile retrieved successfully", UserSerializer(request.user).data)


class OthersListView(generics.ListAPIView):
    """Visibility matrix: Super Admin/Admin see everyone (company-wide),
    Manager sees Employees in their own division only, Employee sees the
    Manager(s) of their own division plus every Admin/Super Admin
    (company-wide) - but no other Employees."""

    serializer_class = UserSerializer

    def get_queryset(self):
        user = self.request.user
        base = User.objects.filter(is_deleted=False).exclude(id=user.id)

        if user.role in (Role.SUPER_ADMIN, Role.ADMIN):
            queryset = base
        elif user.role == Role.MANAGER:
            queryset = base.filter(division_id=user.division_id, role=Role.EMPLOYEE)
        elif user.role == Role.EMPLOYEE:
            queryset = base.filter(
                Q(division_id=user.division_id, role=Role.MANAGER)
                | Q(role__in=(Role.ADMIN, Role.SUPER_ADMIN))
            )
        else:
            queryset = base.none()

        role = self.request.query_params.get("role")
        if role:
            queryset = queryset.filter(role=role)

        division = self.request.query_params.get("division")
        if division:
            if not division.isdigit():
                raise ClientException("`division` must be a division id.")
            queryset = queryset.filter(division_id=division)

        search = self.request.query_params.get("search")
        if search:
            queryset = queryset.filter(
                Q(first_name__icontains=search) | Q(last_name__icontains=search) | Q(email__icontains=search)
            )
        return queryset.select_related("division", "district", "territory")


class PersonDetailView(APIView):
    def get(self, request, user_id):
        target_user = get_object_or_404(User, pk=user_id, is_deleted=False)
        authorize_can_view_user_data(request.user, target_user, action="view profiles")
        return success_response("User profile retrieved successfully", UserSerializer(target_user).data)


class UpdatePersonalInfoView(generics.UpdateAPIView):
    permission_classes = [role_required(Role.SUPER_ADMIN, Role.ADMIN)]
    serializer_class = UpdatePersonalInfoSerializer
    queryset = User.objects.filter(is_deleted=False)
    lookup_url_kwarg = "user_id"

    def get_object(self):
        obj = super().get_object()
        validate_admin_can_edit_target(self.request.user, obj)
        return obj


class UpdatePasswordView(APIView):
    permission_classes = [role_required(Role.SUPER_ADMIN, Role.ADMIN)]

    def post(self, request, user_id):
        target_user = get_object_or_404(User, pk=user_id, is_deleted=False)
        validate_admin_can_edit_target(request.user, target_user)
        serializer = UpdatePasswordSerializer(data=request.data, context={"target_user": target_user})
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return success_response("Password updated successfully")


class DeleteUserView(APIView):
    """Soft delete. Admin may delete Manager/Employee accounts (same reach
    as their edit/reset-password rights); only Super Admin can delete an
    Admin account - validate_admin_can_edit_target enforces that split."""

    permission_classes = [role_required(Role.SUPER_ADMIN, Role.ADMIN)]

    def post(self, request, user_id):
        target_user = get_object_or_404(User, pk=user_id, is_deleted=False)
        validate_admin_can_edit_target(request.user, target_user)
        target_user.soft_delete()
        return success_response("User account deleted successfully")
