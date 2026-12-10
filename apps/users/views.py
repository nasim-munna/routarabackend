from django.contrib.auth.models import update_last_login
from django.db.models import Q
from django.shortcuts import get_object_or_404
from rest_framework import generics, permissions
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView
from rest_framework_simplejwt.exceptions import TokenError
from rest_framework_simplejwt.tokens import RefreshToken
from rest_framework_simplejwt.views import TokenObtainPairView

from common.exceptions import ClientException
from common.permissions import authorize_can_view_user_data, role_required
from common.response import success_response
from common.roles import Role

from common.throttles import LoginPerEmailThrottle, PerEmailThrottle
from tenancy.models import Company

from .accounts import companies_of, record_in, records_of, set_password_everywhere, works_elsewhere
from .passwords import send_invitation, send_reset_link, user_from_link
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
    ContactSerializer,
)


def signed_in(message, user, access, refresh, status=200):
    """What signing in, signing up and switching company all answer with."""
    return success_response(
        message,
        {
            "access_token": access,
            "refresh_token": refresh,
            "is_account_completed": user.is_account_completed,
            "role": user.role,
            "company": {"id": user.company_id, "name": user.company.name if user.company_id else None},
            "companies": companies_of(user),
        },
        status=status,
    )


class LoginView(TokenObtainPairView):
    permission_classes = [permissions.AllowAny]
    serializer_class = PeopleTrackerTokenObtainPairSerializer
    # Guessing passwords is slowed down per email address, and overall.
    throttle_classes = [ScopedRateThrottle, LoginPerEmailThrottle]
    throttle_scope = "login"

    def post(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data
        return signed_in("Logged in successfully", serializer.user, data["access"], data["refresh"])


class ForgotPasswordView(APIView):
    """Emails a reset link. Always answers the same, so it can't be used to
    find out which emails have an account."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle, PerEmailThrottle]
    throttle_scope = "password_email"

    def post(self, request):
        email = str(request.data.get("email") or "").strip()
        if email:
            send_reset_link(User.objects.normalize_email(email))
        return success_response("If that email has a Metaboxsoft SalesTracker login, a link to reset the password is on its way.")


class ResetPasswordView(APIView):
    """Sets a new password from an emailed link, in every company the person
    works for. The link stops working once used."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []

    def post(self, request):
        user = user_from_link(str(request.data.get("uid") or ""), str(request.data.get("token") or ""))
        if user is None:
            raise ClientException("This link has expired or was already used. Ask for a new one.")
        serializer = UpdatePasswordSerializer(data=request.data, context={"target_user": user})
        serializer.is_valid(raise_exception=True)
        set_password_everywhere(user, serializer.validated_data["password"])
        return success_response("Your password is set. You can sign in now.")


class CompaniesView(APIView):
    """The companies the signed-in person works for, to switch between."""

    allowed_when_paused = True

    def get(self, request):
        return success_response("Companies retrieved successfully", companies_of(request.user))


class SwitchCompanyView(APIView):
    """New sign-in tokens for the same person in another of their companies.
    The old refresh token is retired so the previous session can't linger."""

    allowed_when_paused = True

    def post(self, request):
        try:
            company_id = int(request.data.get("company"))
        except (TypeError, ValueError):
            raise ClientException("Choose a company.")
        target = record_in(request.user, company_id)
        if target is None:
            raise ClientException("You don't work for that company.")

        old_refresh = request.data.get("refresh")
        if old_refresh:
            own_ids = {str(record.pk) for record in records_of(request.user.email)}
            try:
                old = RefreshToken(old_refresh)
                if str(old.get("user_id")) in own_ids:
                    old.blacklist()
            except TokenError:
                pass

        refresh = PeopleTrackerTokenObtainPairSerializer.get_token(target)
        update_last_login(None, target)
        return signed_in("Switched company", target, str(refresh.access_token), str(refresh))


class _CreateUserByRoleView(generics.CreateAPIView):
    """Shared implementation for create-admin/create-manager/create-employee -
    the target role is fixed per subclass, never taken from the request body
    (matches the legacy design: UserResource decides the role, not the client)."""

    serializer_class = CreateUserSerializer
    target_role = None

    def create(self, request, *args, **kwargs):
        serializer = self.get_serializer(data=request.data, context={"role": self.target_role})
        serializer.is_valid(raise_exception=True)
        user = serializer.save()
        joins = getattr(serializer, "joins_existing_login", False)
        send_invitation(user, Company.objects.get(pk=user.company_id).name, joins)
        if joins:
            return success_response(
                f"{self.target_role.label} added. They already have a Metaboxsoft SalesTracker login, so they sign in with their own "
                "password and can switch to this company."
            )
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
    allowed_when_paused = True

    def get(self, request):
        return success_response("User profile retrieved successfully", UserSerializer(request.user).data)


class OthersListView(generics.ListAPIView):
    """Visibility matrix: Super Admin/Admin see everyone (company-wide),
    Manager sees Employees in their own division only, Employee sees the
    Manager(s) of their own division plus every Admin/Super Admin
    (company-wide) - but no other Employees."""

    serializer_class = UserSerializer

    def get_serializer_class(self):
        # Reps only need to know who to message, not colleagues' NID numbers,
        # dates of birth or home addresses.
        if getattr(self.request.user, "role", None) in (Role.SUPER_ADMIN, Role.ADMIN, Role.MANAGER):
            return UserSerializer
        return ContactSerializer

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
        if target_user.pk != request.user.pk and works_elsewhere(target_user):
            raise ClientException("This person also works for another company, so only they can change their password.")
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
