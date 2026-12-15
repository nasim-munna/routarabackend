"""The first steps a new company takes, for the checklist on the panel's
overview. Each step ticks itself from the company's own data. Only yes/no
and a count go out, never the rows themselves."""

from datetime import timedelta

from rest_framework.views import APIView

from common.exceptions import ClientException
from common.permissions import role_required
from common.response import success_response
from common.roles import Role

from .context import require_company_id
from .models import Company

ADMINS = (Role.SUPER_ADMIN, Role.ADMIN)
STAFF = (Role.SUPER_ADMIN, Role.ADMIN, Role.MANAGER)


def _territories():
    from territory.models import Territory

    return Territory.objects.filter(is_active=True).count()


def _products():
    from catalog.models import Product

    # A product counts once it has a price, since reps can't order it before.
    return Product.objects.filter(is_active=True, prices__isnull=False).distinct().count()


def _distributors():
    from trade.models import Distributor

    return Distributor.objects.filter(is_active=True).count()


def _outlets():
    from trade.models import Outlet

    return Outlet.objects.filter(is_active=True).count()


def _team():
    from users.models import User

    return User.objects.filter(is_deleted=False, role=Role.EMPLOYEE).count()


def _beats():
    from planning.models import Beat

    return Beat.objects.filter(is_active=True).count()


def _field_rules():
    from fieldwork.models import FieldSettings

    rules = FieldSettings.objects.first()
    # Made with defaults at sign-up; saved by an admin later on.
    return int(bool(rules and rules.updated_at - rules.created_at > timedelta(seconds=5)))


def _orders():
    from fieldwork.models import Order

    return Order.objects.count()


# In the order a company should do them. `roles` are the people the API
# lets make that change, so nobody is shown a step they can't do.
STEPS = (
    ("territories", ADMINS, _territories),
    ("products", ADMINS, _products),
    ("distributors", ADMINS, _distributors),
    ("outlets", STAFF, _outlets),
    ("team", STAFF, _team),
    ("beats", STAFF, _beats),
    ("field_rules", ADMINS, _field_rules),
    ("first_order", STAFF, _orders),
)


class SetupChecklistView(APIView):
    """GET: the steps this person may do, each with done and a count.
    PATCH {"hidden": bool}: admins hide the checklist or bring it back."""

    def get_permissions(self):
        return [role_required(*(STAFF if self.request.method == "GET" else ADMINS))()]

    def get(self, request):
        company = Company.objects.get(pk=require_company_id())
        steps = []
        for key, roles, count in STEPS:
            if request.user.role in roles:
                number = count()
                steps.append({"key": key, "done": number > 0, "count": number})
        return success_response("Setup progress retrieved successfully", {
            "steps": steps,
            "done": all(step["done"] for step in steps),
            "hidden": company.setup_checklist_hidden,
            "can_hide": request.user.role in ADMINS,
        })

    def patch(self, request):
        hidden = request.data.get("hidden")
        if not isinstance(hidden, bool):
            raise ClientException("Say hidden: true or false.")
        Company.objects.filter(pk=require_company_id()).update(setup_checklist_hidden=hidden)
        return success_response("Checklist hidden" if hidden else "Checklist shown", {"hidden": hidden})
