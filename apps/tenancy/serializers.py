import re

from django.conf import settings
from django.contrib.auth.password_validation import validate_password
from rest_framework import serializers

from common.exceptions import ClientException

from .models import Company


class SignupSerializer(serializers.Serializer):
    company_name = serializers.CharField(max_length=200)
    first_name = serializers.CharField(max_length=255)
    last_name = serializers.CharField(max_length=255, required=False, allow_blank=True)
    email = serializers.EmailField()
    phone = serializers.CharField(max_length=50)
    password = serializers.CharField(write_only=True)
    confirm_password = serializers.CharField(write_only=True)

    def validate_phone(self, value):
        value = value.strip()
        digits = re.sub(r"\D", "", value)
        if not 10 <= len(digits) <= 15:
            raise ClientException("Enter a phone number we can call, such as 01712345678.")
        return value

    def validate(self, attrs):
        from users.accounts import records_of
        from users.models import User

        attrs["company_name"] = attrs["company_name"].strip()
        if not attrs["company_name"]:
            raise ClientException("Enter your company's name.")
        attrs["email"] = User.objects.normalize_email(attrs["email"])
        if attrs["password"] != attrs.pop("confirm_password"):
            raise ClientException("Password does not match.")

        # Someone who already has a Metaboxsoft SalesTracker login starts the new company with
        # that same login, so they must prove it's theirs.
        existing = records_of(attrs["email"])
        if existing:
            if not existing[0].check_password(attrs["password"]):
                raise ClientException("This email already has a Metaboxsoft SalesTracker login. Use that password to add a new company.")
            attrs["password_hash"] = existing[0].password
            attrs.pop("password")
            return attrs

        low, high = settings.PASSWORD_LENGTH_MINIMUM, settings.PASSWORD_LENGTH_MAXIMUM
        if not low <= len(attrs["password"]) <= high:
            raise ClientException(f"Password length must be {low} to {high} characters long.")
        validate_password(attrs["password"])
        return attrs


class SignupWithCodeSerializer(SignupSerializer):
    """The same form plus the code emailed to prove the address is theirs."""

    code = serializers.CharField(max_length=10)

    def validate(self, attrs):
        from .verification import check_code

        code = attrs.pop("code")
        attrs = super().validate(attrs)
        check_code(attrs["email"], code)
        return attrs


class CompanySerializer(serializers.ModelSerializer):
    trial_days_left = serializers.SerializerMethodField()
    paused_message = serializers.SerializerMethodField()
    plan = serializers.SerializerMethodField()
    modules = serializers.SerializerMethodField()
    paid_until = serializers.DateField(read_only=True)
    delete_data_on = serializers.DateField(read_only=True)

    class Meta:
        model = Company
        fields = ("id", "name", "phone", "status", "plan", "modules", "trial_ends_at", "trial_days_left", "paid_until",
                  "delete_data_on", "paused_message")
        read_only_fields = ("id", "status", "trial_ends_at")

    def get_plan(self, obj):
        return obj.plan.name if obj.plan_id else None

    def get_modules(self, obj):
        return obj.modules()

    def get_trial_days_left(self, obj):
        return obj.trial_days_left()

    def get_paused_message(self, obj):
        from common.authentication import PAUSED_MESSAGES

        reason = obj.blocked_reason()
        return PAUSED_MESSAGES.get(reason) if reason else None

    def validate_name(self, value):
        value = value.strip()
        if not value:
            raise ClientException("Enter your company's name.")
        return value
