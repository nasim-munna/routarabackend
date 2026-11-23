"""The platform owner's console: every company, its plan and trial, and the
controls to extend, activate, suspend or support it. Everything here reads
across companies, and every change is written to OwnerAction."""

from datetime import timedelta
from decimal import Decimal

from django.db.models import Max
from django.shortcuts import get_object_or_404
from django.utils import timezone
from rest_framework import serializers
from rest_framework.permissions import BasePermission
from rest_framework.views import APIView

from common.dates import business_date
from common.exceptions import ClientException
from common.response import success_response
from common.roles import Role

from .context import all_companies
from .models import Company, OwnerAction

ADMIN_ROLES = (Role.SUPER_ADMIN, Role.ADMIN)


class IsPlatformOwner(BasePermission):
    message = "Only the platform owner can do this."

    def has_permission(self, request, view):
        user = request.user
        return bool(user and user.is_authenticated and user.role == Role.PLATFORM_OWNER and not user.is_deleted)


class OwnerView(APIView):
    permission_classes = [IsPlatformOwner]

    def dispatch(self, request, *args, **kwargs):
        with all_companies():
            return super().dispatch(request, *args, **kwargs)

    def company(self, company_id):
        return get_object_or_404(Company, pk=company_id)

    def record(self, company, action, detail=""):
        OwnerAction.objects.create(owner=self.request.user, company=company, action=action, detail=detail[:300])


def company_row(company):
    from fieldwork.models import Order
    from users.models import User

    people = User.objects.filter(company=company, is_deleted=False)
    month_start = business_date().replace(day=1)
    return {
        "id": company.id,
        "name": company.name,
        "slug": company.slug,
        "phone": company.phone,
        "status": company.status,
        "blocked_reason": company.blocked_reason(),
        "plan": company.plan,
        "price_per_field_user": str(company.monthly_price()),
        "own_price": company.price_per_field_user is not None,
        "field_user_limit": company.field_user_limit,
        "next_invoice_on": company.next_invoice_on,
        "field_users": company.field_user_count(),
        "people": people.count(),
        "trial_ends_at": company.trial_ends_at,
        "trial_days_left": company.trial_days_left(),
        "last_active_at": people.aggregate(last=Max("last_login"))["last"],
        "orders_this_month": Order.all_companies.filter(company=company, date__gte=month_start).count(),
        "created_at": company.created_at,
    }


class CompanyListView(OwnerView):
    def get(self, request):
        companies = Company.objects.all().order_by("-created_at")
        status = request.query_params.get("status")
        if status:
            companies = companies.filter(status=status)
        return success_response("Companies retrieved successfully", [company_row(company) for company in companies])


class PlanSerializer(serializers.Serializer):
    plan = serializers.ChoiceField(choices=Company.Plan.choices, required=False)
    field_user_limit = serializers.IntegerField(min_value=1, allow_null=True, required=False)
    price_per_field_user = serializers.DecimalField(
        max_digits=10, decimal_places=2, min_value=Decimal("0"), allow_null=True, required=False
    )


class CompanyDetailView(OwnerView):
    def get(self, request, company_id):
        from users.models import User

        company = self.company(company_id)
        admins = User.objects.filter(company=company, is_deleted=False, role__in=ADMIN_ROLES).order_by("id")
        actions = OwnerAction.objects.filter(company=company).select_related("owner")[:20]
        return success_response(
            "Company retrieved successfully",
            {
                **company_row(company),
                "admins": [{"id": admin.id, "name": admin.get_full_name(), "email": admin.email, "role": admin.role} for admin in admins],
                "actions": [
                    {"action": action.action, "detail": action.detail, "by": action.owner.email, "at": action.created_at}
                    for action in actions
                ],
            },
        )

    def patch(self, request, company_id):
        company = self.company(company_id)
        serializer = PlanSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        changes = serializer.validated_data
        if not changes:
            raise ClientException("Nothing to change.")
        for field, value in changes.items():
            setattr(company, field, value)
        company.save(update_fields=[*changes, "updated_at"])
        limit = company.field_user_limit or "no limit"
        self.record(company, "PLAN", f"{company.get_plan_display()}, {limit} field users, ৳{company.monthly_price()} each")
        return success_response("Plan updated", company_row(company))


class ExtendTrialView(OwnerView):
    def post(self, request, company_id):
        company = self.company(company_id)
        try:
            days = int(request.data.get("days"))
        except (TypeError, ValueError):
            raise ClientException("Choose how many days.")
        if not 1 <= days <= 365:
            raise ClientException("Extend by 1 to 365 days.")
        start = max(timezone.now(), company.trial_ends_at or timezone.now())
        company.status = Company.Status.TRIAL
        company.trial_ends_at = start + timedelta(days=days)
        company.save(update_fields=["status", "trial_ends_at", "updated_at"])
        self.record(company, "TRIAL_EXTENDED", f"{days} days, until {company.trial_ends_at:%d %b %Y}")
        return success_response("Trial extended", company_row(company))


class ActivateView(OwnerView):
    """Marks the company as paying: no trial end, nothing blocked, and monthly
    invoices from today (the first one straight away)."""

    def post(self, request, company_id):
        from billing.services import start_billing

        company = self.company(company_id)
        company.status = Company.Status.ACTIVE
        company.trial_ends_at = None
        company.suspension_reason = ""
        company.save(update_fields=["status", "trial_ends_at", "suspension_reason", "updated_at"])
        start_billing(company)
        self.record(company, "ACTIVATED", str(request.data.get("note") or ""))
        return success_response("Company is active", company_row(company))


class SuspendView(OwnerView):
    """Stops the company's people from using Routara. Nothing is deleted;
    activating or extending the trial lets them back in at once."""

    def post(self, request, company_id):
        company = self.company(company_id)
        company.status = Company.Status.SUSPENDED
        company.suspension_reason = ""
        company.save(update_fields=["status", "suspension_reason", "updated_at"])
        self.record(company, "SUSPENDED", str(request.data.get("note") or ""))
        return success_response("Company suspended", company_row(company))


class SupportSignInView(OwnerView):
    """Signs the owner in as one of the company's admins, to help them. The
    owner's own session ends here; they sign back in as themselves after."""

    def post(self, request, company_id):
        from users.models import User
        from users.serializers import PeopleTrackerTokenObtainPairSerializer
        from users.views import signed_in

        company = self.company(company_id)
        admin = (
            User.objects.filter(company=company, is_deleted=False, is_active=True, role__in=ADMIN_ROLES)
            .order_by("-role", "id")
            .first()
        )
        if admin is None:
            raise ClientException("This company has no admin to sign in as.")
        self.record(company, "SUPPORT_SIGN_IN", f"as {admin.email}")
        refresh = PeopleTrackerTokenObtainPairSerializer.get_token(admin)
        return signed_in(f"Signed in as {admin.email}", admin, str(refresh.access_token), str(refresh))
