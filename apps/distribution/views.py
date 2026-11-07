from django.shortcuts import get_object_or_404
from django.utils.dateparse import parse_date
from rest_framework import mixins, viewsets
from rest_framework.decorators import action
from rest_framework.filters import SearchFilter
from rest_framework.response import Response
from rest_framework.views import APIView

from django_filters.rest_framework import DjangoFilterBackend

from catalog.models import Product
from common.dates import business_date
from common.exceptions import ClientException
from common.permissions import role_required
from common.response import success_response
from common.roles import Role
from common.viewsets import ADMIN_ROLES, STAFF_ROLES
from fieldwork.models import Order
from fieldwork.serializers import OrderSerializer
from planning.services import parse_month
from trade.models import Distributor, Outlet

from . import reports, services
from .models import DamageClaim, Delivery, Deposit, Indent, PrimaryInvoice, StockMovement
from .serializers import (
    ClaimInput,
    DamageClaimSerializer,
    DeliverInput,
    DeliverySerializer,
    DepositSerializer,
    IndentInput,
    IndentSerializer,
    MovementSerializer,
    PrimaryInvoiceSerializer,
)

DISTRIBUTION_ROLES = (*STAFF_ROLES, Role.DISTRIBUTOR)
MANAGER_UP = STAFF_ROLES


def visible_distributors(user):
    """Operators see their own distributor, Managers those serving their
    division, and admins everyone."""

    base = Distributor.objects.all()
    role = getattr(user, "role", None)
    if role == Role.DISTRIBUTOR:
        return base.filter(pk=user.distributor_id)
    if role == Role.MANAGER:
        return base.filter(territories__division_id=user.division_id).distinct()
    return base if role in ADMIN_ROLES else base.none()


def chosen_distributor(request, value):
    """The distributor a request acts for. Operators always act for their own,
    and nobody can reach one outside their scope."""

    if request.user.role == Role.DISTRIBUTOR:
        return get_object_or_404(visible_distributors(request.user))
    if not value:
        raise ClientException("Choose a distributor.")
    return get_object_or_404(visible_distributors(request.user), pk=value)


class ScopedViewSet(mixins.ListModelMixin, mixins.RetrieveModelMixin, viewsets.GenericViewSet):
    """Read access scoped to the caller's distributors, in the API's envelope."""

    filter_backends = [DjangoFilterBackend, SearchFilter]
    action_roles = {}

    def get_permissions(self):
        return [role_required(*self.action_roles.get(self.action, DISTRIBUTION_ROLES))()]

    def get_queryset(self):
        return super().get_queryset().filter(distributor__in=visible_distributors(self.request.user))

    def finalize_response(self, request, response, *args, **kwargs):
        wrapped = isinstance(response.data, dict) and "success" in response.data
        if isinstance(response, Response) and response.status_code < 400 and not wrapped:
            response = success_response(data=response.data, status=response.status_code)
        return super().finalize_response(request, response, *args, **kwargs)


class IndentViewSet(ScopedViewSet):
    queryset = Indent.objects.select_related("distributor").prefetch_related("lines__product")
    serializer_class = IndentSerializer
    filterset_fields = ["status", "distributor"]
    search_fields = ["number", "distributor__name"]
    action_roles = {"approve": ADMIN_ROLES, "reject": ADMIN_ROLES}

    def create(self, request):
        data = IndentInput(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        distributor = chosen_distributor(request, values.get("distributor"))
        indent = services.create_indent(request.user, distributor, values["lines"], values["note"])
        return Response(self.get_serializer(indent).data, status=201)

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        invoice = services.approve_indent(self.get_object())
        return Response(PrimaryInvoiceSerializer(invoice).data)

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        indent = self.get_object()
        if indent.status != Indent.Status.REQUESTED:
            raise ClientException("This indent has already been handled.")
        indent.status = Indent.Status.REJECTED
        indent.save(update_fields=["status", "updated_at"])
        return Response(self.get_serializer(indent).data)


class PrimaryInvoiceViewSet(ScopedViewSet):
    queryset = PrimaryInvoice.objects.select_related("distributor").prefetch_related("lines__product")
    serializer_class = PrimaryInvoiceSerializer
    filterset_fields = ["status", "distributor"]
    search_fields = ["number", "distributor__name"]
    action_roles = {"receive": (Role.DISTRIBUTOR, *ADMIN_ROLES)}

    @action(detail=True, methods=["post"])
    def receive(self, request, pk=None):
        return Response(self.get_serializer(services.receive_invoice(request.user, self.get_object())).data)


class DepositViewSet(ScopedViewSet):
    queryset = Deposit.objects.select_related("distributor")
    serializer_class = DepositSerializer
    filterset_fields = ["status", "distributor"]
    search_fields = ["reference", "distributor__name"]
    action_roles = {"confirm": ADMIN_ROLES, "reject": ADMIN_ROLES, "create": (Role.DISTRIBUTOR, *ADMIN_ROLES)}

    def create(self, request):
        body = {**request.data, "distributor": chosen_distributor(request, request.data.get("distributor")).pk}
        serializer = self.get_serializer(data=body)
        serializer.is_valid(raise_exception=True)
        serializer.save(created_by=request.user)
        return Response(serializer.data, status=201)

    def _decide(self, status, user=None):
        deposit = self.get_object()
        if deposit.status != Deposit.Status.PENDING:
            raise ClientException("This deposit has already been handled.")
        deposit.status = status
        deposit.confirmed_by = user
        deposit.save(update_fields=["status", "confirmed_by", "updated_at"])
        return Response(self.get_serializer(deposit).data)

    @action(detail=True, methods=["post"])
    def confirm(self, request, pk=None):
        return self._decide(Deposit.Status.CONFIRMED, request.user)

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        return self._decide(Deposit.Status.REJECTED)


class DeliveryViewSet(ScopedViewSet):
    queryset = Delivery.objects.select_related("distributor", "outlet").prefetch_related("lines__product", "payments")
    serializer_class = DeliverySerializer
    filterset_fields = ["distributor", "outlet", "date"]
    search_fields = ["number", "outlet__name"]
    action_roles = {"create": (Role.DISTRIBUTOR, *ADMIN_ROLES)}

    def create(self, request):
        data = DeliverInput(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data

        order = get_object_or_404(Order, pk=values["order"], distributor__in=visible_distributors(request.user))
        quantities = {row["order_line"]: row["quantity"] for row in values["lines"]}
        delivery = services.deliver(request.user, order, quantities, values["collected"])
        return Response(self.get_serializer(delivery).data, status=201)


class PendingOrdersViewSet(ScopedViewSet):
    """Orders waiting to go out."""

    queryset = Order.objects.select_related("employee", "outlet", "distributor").prefetch_related("lines__product")
    serializer_class = OrderSerializer
    filterset_fields = ["distributor", "date"]
    search_fields = ["outlet__name"]

    def get_queryset(self):
        return super().get_queryset().filter(status=Order.Status.SUBMITTED, delivery__isnull=True).order_by("date", "id")


class DamageClaimViewSet(ScopedViewSet):
    queryset = DamageClaim.objects.select_related("distributor", "outlet").prefetch_related("lines__product")
    serializer_class = DamageClaimSerializer
    filterset_fields = ["status", "kind", "distributor"]
    search_fields = ["number", "distributor__name"]
    action_roles = {"verify": MANAGER_UP, "approve": ADMIN_ROLES, "reject": MANAGER_UP}

    def create(self, request):
        data = ClaimInput(data=request.data)
        data.is_valid(raise_exception=True)
        values = data.validated_data
        distributor = chosen_distributor(request, values.get("distributor"))
        outlet = Outlet.objects.filter(pk=values.get("outlet"), distributor=distributor).first() if values.get("outlet") else None
        if values.get("outlet") and outlet is None:
            raise ClientException("That outlet isn't served by this distributor.")
        claim = services.create_claim(request.user, distributor, values["kind"], outlet, values["lines"], values["note"])
        return Response(self.get_serializer(claim).data, status=201)

    @action(detail=True, methods=["post"])
    def verify(self, request, pk=None):
        claim = self.get_object()
        if claim.status != DamageClaim.Status.SUBMITTED:
            raise ClientException("This claim has already been handled.")
        claim.status = DamageClaim.Status.VERIFIED
        claim.verified_by = request.user
        claim.save(update_fields=["status", "verified_by", "updated_at"])
        return Response(self.get_serializer(claim).data)

    @action(detail=True, methods=["post"])
    def approve(self, request, pk=None):
        return Response(self.get_serializer(services.approve_claim(request.user, self.get_object())).data)

    @action(detail=True, methods=["post"])
    def reject(self, request, pk=None):
        reason = str(request.data.get("reason", "")).strip()
        if not reason:
            raise ClientException("Give a reason for rejecting this claim.")
        claim = self.get_object()
        if claim.status not in (DamageClaim.Status.SUBMITTED, DamageClaim.Status.VERIFIED):
            raise ClientException("This claim has already been handled.")
        claim.status = DamageClaim.Status.REJECTED
        claim.rejection_reason = reason[:300]
        claim.save(update_fields=["status", "rejection_reason", "updated_at"])
        return Response(self.get_serializer(claim).data)


class MovementViewSet(ScopedViewSet):
    queryset = StockMovement.objects.select_related("product")
    serializer_class = MovementSerializer
    filterset_fields = ["distributor", "product", "kind", "date"]


class DistributionView(APIView):
    permission_classes = [role_required(*DISTRIBUTION_ROLES)]

    def distributor(self, request):
        return chosen_distributor(request, request.query_params.get("distributor"))


class StockView(DistributionView):
    def get(self, request):
        return success_response(data=services.stock_report(self.distributor(request).pk))


class DailyStockView(DistributionView):
    def get(self, request):
        value = request.query_params.get("date")
        day = parse_date(value) if value else business_date()
        if day is None:
            raise ClientException("`date` must be in YYYY-MM-DD format.")
        return success_response(data={"date": day, "rows": services.daily_stock(self.distributor(request).pk, day)})


class StockAdjustView(APIView):
    permission_classes = [role_required(*ADMIN_ROLES)]

    def post(self, request):
        distributor = chosen_distributor(request, request.data.get("distributor"))
        product = get_object_or_404(Product, pk=request.data.get("product"))
        counted = request.data.get("counted")
        if not isinstance(counted, int) or isinstance(counted, bool) or counted < 0:
            raise ClientException("Enter the counted quantity as a whole number.")
        services.adjust_stock(request.user, distributor.pk, product, counted, str(request.data.get("note") or ""))
        return success_response("Stock adjusted.", services.stock_report(distributor.pk))


class BalanceView(DistributionView):
    def get(self, request):
        return success_response(data=services.balance(self.distributor(request).pk))


class OutletDuesView(DistributionView):
    def get(self, request):
        return success_response(data=services.outlet_dues(self.distributor(request).pk))


class OutletPaymentView(APIView):
    permission_classes = [role_required(Role.DISTRIBUTOR, *ADMIN_ROLES)]

    def post(self, request):
        distributor = chosen_distributor(request, request.data.get("distributor"))
        outlet = get_object_or_404(Outlet, pk=request.data.get("outlet"))
        amount = DeliverInput().fields["collected"].to_internal_value(request.data.get("amount"))
        if amount <= 0:
            raise ClientException("Enter an amount above zero.")
        services.take_payment(request.user, distributor.pk, outlet, amount)
        return success_response("Payment recorded.", services.outlet_dues(distributor.pk))


class SalesReportView(DistributionView):
    def get(self, request):
        params = request.query_params
        today = business_date()
        first = parse_date(params.get("from") or "") or today.replace(day=1)
        last = parse_date(params.get("to") or "") or today
        if first > last:
            raise ClientException("The start date must be before the end date.")

        group = params.get("group") or "rep"
        if group not in reports.GROUPS:
            raise ClientException("Choose a valid report grouping.")

        orders = Order.objects.filter(
            status=Order.Status.SUBMITTED, date__range=(first, last), distributor__in=visible_distributors(request.user)
        )
        if request.user.role == Role.MANAGER:
            orders = orders.filter(outlet__territory__division_id=request.user.division_id)
        if params.get("distributor"):
            orders = orders.filter(distributor_id=params["distributor"])

        return success_response(data={"from": first, "to": last, "group": group, "rows": reports.sales_report(orders, group)})


class StockSummaryView(APIView):
    permission_classes = [role_required(*MANAGER_UP)]

    def get(self, request):
        return success_response(data=reports.stock_summary(visible_distributors(request.user).order_by("name")))


class MoneySummaryView(APIView):
    permission_classes = [role_required(*MANAGER_UP)]

    def get(self, request):
        return success_response(data=reports.money_summary(list(visible_distributors(request.user).order_by("name"))))


class OrderVsDeliveryView(DistributionView):
    def get(self, request):
        month = request.query_params.get("month") or business_date().strftime("%Y-%m")
        first, last = parse_month(month)
        value = request.query_params.get("distributor")
        scope = visible_distributors(request.user)
        ids = [get_object_or_404(scope, pk=value).pk] if value else list(scope.values_list("pk", flat=True))
        return success_response(data=services.order_vs_delivery(ids, first, last))

