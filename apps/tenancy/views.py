from rest_framework import permissions
from rest_framework.throttling import ScopedRateThrottle
from rest_framework.views import APIView

from common.permissions import role_required
from common.response import success_response
from common.roles import Role

from .context import require_company_id
from .models import Company
from .onboarding import start_company
from .serializers import CompanySerializer, SignupSerializer

ADMINS = (Role.SUPER_ADMIN, Role.ADMIN)


class SignupView(APIView):
    """A new company signs itself up and starts a free trial. Answers like
    signing in, so the panel can go straight in."""

    permission_classes = [permissions.AllowAny]
    authentication_classes = []
    throttle_classes = [ScopedRateThrottle]
    throttle_scope = "signup"

    def post(self, request):
        from users.serializers import PeopleTrackerTokenObtainPairSerializer
        from users.views import signed_in

        serializer = SignupSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        _, admin = start_company(**serializer.validated_data)
        refresh = PeopleTrackerTokenObtainPairSerializer.get_token(admin)
        return signed_in("Your company is ready", admin, str(refresh.access_token), str(refresh), status=201)


class CompanyView(APIView):
    """The signed-in person's company: everyone can read it, admins can rename it."""

    allowed_when_paused = True

    def get_permissions(self):
        if self.request.method == "GET":
            return [permissions.IsAuthenticated()]
        return [role_required(*ADMINS)()]

    def get(self, request):
        return success_response("Company retrieved successfully", CompanySerializer(self._company()).data)

    def patch(self, request):
        serializer = CompanySerializer(self._company(), data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return success_response("Company updated successfully", serializer.data)

    def _company(self):
        return Company.objects.get(pk=require_company_id())


class SetupProgressView(APIView):
    """How far a new company has got with setting up, for the panel's
    getting-started list."""

    permission_classes = [role_required(*ADMINS)]

    def get(self, request):
        from catalog.models import ProductPrice
        from territory.models import Territory
        from trade.models import Distributor, Outlet
        from users.models import User

        steps = {
            "territories": Territory.objects.filter(is_active=True).exists(),
            "distributors": Distributor.objects.filter(is_active=True).exists(),
            "products": ProductPrice.objects.exists(),
            "outlets": Outlet.objects.filter(is_active=True).exists(),
            "team": User.objects.filter(is_deleted=False, role=Role.EMPLOYEE).exists(),
        }
        return success_response("Setup progress retrieved successfully", {**steps, "done": all(steps.values())})
