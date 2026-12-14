from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers
from rest_framework_simplejwt.serializers import TokenObtainPairSerializer

from common.exceptions import AuthException, ClientException
from common.roles import Role
from company.models import District, Division

from .accounts import MULTI_COMPANY_ROLES, records_of, set_password_everywhere, works_elsewhere
from .models import User


def _validate_password_window(password):
    if not (settings.PASSWORD_LENGTH_MINIMUM <= len(password) <= settings.PASSWORD_LENGTH_MAXIMUM):
        raise ClientException(
            f"Password length must be {settings.PASSWORD_LENGTH_MINIMUM} to "
            f"{settings.PASSWORD_LENGTH_MAXIMUM} characters long."
        )


class UserSerializer(serializers.ModelSerializer):
    division_name = serializers.CharField(source="division.name", read_only=True, default=None)
    district_name = serializers.CharField(source="district.name", read_only=True, default=None)
    territory_name = serializers.CharField(source="territory.name", read_only=True, default=None)
    distributor_name = serializers.CharField(source="distributor.name", read_only=True, default=None)
    active = serializers.SerializerMethodField()
    last_active_at = serializers.SerializerMethodField()

    class Meta:
        model = User
        fields = (
            "id", "first_name", "last_name", "email", "phone", "date_of_birth", "nid",
            "address_line", "division", "division_name", "district", "district_name",
            "territory", "territory_name", "distributor", "distributor_name",
            "role", "is_account_completed", "active", "last_active_at",
            "created_at", "updated_at",
        )
        read_only_fields = fields

    def get_active(self, obj):
        from presence.utils import is_user_active

        return is_user_active(obj.id)

    def get_last_active_at(self, obj):
        from presence.utils import get_last_active_at

        return get_last_active_at(obj.id)


class ContactSerializer(serializers.ModelSerializer):
    """What anyone in the company may see about a colleague: enough to find
    and message them, without private details such as NID or address."""

    division_name = serializers.CharField(source="division.name", read_only=True, default=None)
    territory_name = serializers.CharField(source="territory.name", read_only=True, default=None)

    class Meta:
        model = User
        fields = ("id", "first_name", "last_name", "email", "phone", "role", "division", "division_name", "territory_name")
        read_only_fields = fields


class PeopleTrackerTokenObtainPairSerializer(TokenObtainPairSerializer):
    """Adds role/division_id claims to the JWT and returns
    is_account_completed alongside the tokens (parity with the legacy
    LoginResponse{accessToken, isAccountCompleted}), plus rejects
    soft-deleted accounts the same way the old AuthenticationServiceImpl did."""

    @classmethod
    def get_token(cls, user):
        token = super().get_token(user)
        token["role"] = user.role
        token["division_id"] = user.division_id
        token["company_id"] = user.company_id
        return token

    def validate(self, attrs):
        data = super().validate(attrs)
        if self.user.is_deleted:
            raise AuthException("User not found in the system, or might be deleted.")
        data["is_account_completed"] = self.user.is_account_completed
        data["role"] = self.user.role
        return data


def _check_field_user_limit(role):
    """Reps and managers use the mobile app, and each plan allows so many."""
    from tenancy.context import require_company_id
    from tenancy.models import Company

    if role not in (Role.EMPLOYEE, Role.MANAGER):
        return
    company = Company.objects.get(pk=require_company_id())
    limit = company.user_limit()
    if limit is not None and company.field_user_count() >= limit:
        raise ClientException(
            f"Your plan allows {limit} field users (reps and managers), and all are in use. "
            "An admin can move to a bigger plan under Billing."
        )


class CreateUserSerializer(serializers.ModelSerializer):
    """Used for create-admin/create-manager/create-employee. The role isn't
    a client-supplied field - the view sets it based on which endpoint was
    called (matching the legacy design where role comes from the resource
    layer, not the request body)."""

    confirm_password = serializers.CharField(write_only=True)
    password = serializers.CharField(write_only=True)

    class Meta:
        model = User
        fields = ("id", "first_name", "last_name", "email", "password", "confirm_password")

    def validate_email(self, value):
        value = User.objects.normalize_email(value)
        if User.objects.filter(email=value).exists():
            raise ClientException("Email address belongs to another user.")
        return value

    def validate(self, attrs):
        if attrs["password"] != attrs.pop("confirm_password"):
            raise ClientException("Password does not match.")
        _validate_password_window(attrs["password"])
        validate_password(attrs["password"])

        _check_field_user_limit(self.context["role"])

        # Someone who already works for another company keeps their own
        # password. Only admins and managers can be in several companies.
        elsewhere = records_of(attrs["email"])
        if elsewhere:
            role = self.context["role"]
            if role not in MULTI_COMPANY_ROLES or any(record.role not in MULTI_COMPANY_ROLES for record in elsewhere):
                raise ClientException(
                    "This email is already used in another company. Only admins and managers can work for more than one company."
                )
            self.joins_existing_login = True
            attrs["password"] = None
            attrs["_password_hash"] = elsewhere[0].password
        return attrs

    def create(self, validated_data):
        role = self.context["role"]
        password = validated_data.pop("password")
        password_hash = validated_data.pop("_password_hash", None)
        user = User.objects.create_user(role=role, password=password, **validated_data)
        if password_hash:
            user.password = password_hash
            user.save(update_fields=["password", "updated_at"])
        return user


class CreateOperatorSerializer(CreateUserSerializer):
    """Operators work in the web panel, so they have no mobile setup step."""

    class Meta(CreateUserSerializer.Meta):
        fields = (*CreateUserSerializer.Meta.fields, "distributor")
        extra_kwargs = {"distributor": {"required": True, "allow_null": False}}

    def create(self, validated_data):
        validated_data["is_account_completed"] = True
        return super().create(validated_data)


class CompleteAccountSerializer(serializers.Serializer):
    phone = serializers.CharField()
    date_of_birth = serializers.CharField()
    nid = serializers.CharField()
    address_line = serializers.CharField(required=False, allow_blank=True)
    division = serializers.PrimaryKeyRelatedField(queryset=Division.objects.all())
    district = serializers.PrimaryKeyRelatedField(queryset=District.objects.all())
    password = serializers.CharField(write_only=True)
    confirm_password = serializers.CharField(write_only=True)

    def validate(self, attrs):
        if attrs["password"] != attrs["confirm_password"]:
            raise ClientException("Password does not match.")
        _validate_password_window(attrs["password"])
        user = self.context["request"].user
        validate_password(attrs["password"], user=user)

        if User.objects.exclude(pk=user.pk).filter(phone=attrs["phone"]).exists():
            raise ClientException("Phone number belongs to another user.")
        if User.objects.exclude(pk=user.pk).filter(nid=attrs["nid"]).exists():
            raise ClientException("NID number belongs to another user.")
        return attrs

    def save(self, **kwargs):
        user = self.context["request"].user
        data = self.validated_data
        user.phone = data["phone"]
        user.date_of_birth = data["date_of_birth"]
        user.nid = data["nid"]
        user.address_line = data.get("address_line", "")
        user.division = data["division"]
        user.district = data["district"]
        user.is_account_completed = True
        user.save()
        set_password_everywhere(user, data["password"])
        return user


class UpdatePersonalInfoSerializer(serializers.ModelSerializer):
    class Meta:
        model = User
        fields = (
            "first_name", "last_name", "email", "phone", "date_of_birth",
            "nid", "address_line", "division", "district", "territory",
        )

    def validate_email(self, value):
        value = User.objects.normalize_email(value)
        if value == self.instance.email:
            return value
        if User.objects.exclude(pk=self.instance.pk).filter(email=value).exists() or records_of(value):
            raise ClientException("Email address belongs to another user.")
        if works_elsewhere(self.instance):
            raise ClientException("This person also works for another company, so only they can change their email.")
        return value

    def validate_phone(self, value):
        if value and User.objects.exclude(pk=self.instance.pk).filter(phone=value).exists():
            raise ClientException("Phone number belongs to another user.")
        return value

    def validate_nid(self, value):
        if value and User.objects.exclude(pk=self.instance.pk).filter(nid=value).exists():
            raise ClientException("NID number belongs to another user.")
        return value


class UpdatePasswordSerializer(serializers.Serializer):
    password = serializers.CharField(write_only=True)
    confirm_password = serializers.CharField(write_only=True)

    def validate(self, attrs):
        if attrs["password"] != attrs["confirm_password"]:
            raise ClientException("Password does not match.")
        _validate_password_window(attrs["password"])
        validate_password(attrs["password"], user=self.context["target_user"])
        return attrs

    def save(self, **kwargs):
        user = self.context["target_user"]
        set_password_everywhere(user, self.validated_data["password"])
        return user
