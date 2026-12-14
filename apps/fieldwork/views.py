import uuid
from datetime import timedelta

from django.conf import settings
from django.shortcuts import get_object_or_404
from django.utils.dateparse import parse_date
from PIL import Image, UnidentifiedImageError
from rest_framework.decorators import action
from rest_framework.parsers import JSONParser, MultiPartParser
from rest_framework.response import Response
from rest_framework.views import APIView

from catalog.models import Product
from catalog.views import with_current_prices
from common.dates import business_date
from common.exceptions import ClientException
from common.permissions import role_required
from common.response import success_response
from common.roles import Role
from common.viewsets import ADMIN_ROLES, STAFF_ROLES, SetupViewSet
from planning.models import Beat
from planning.services import parse_month
from trade.models import Outlet, OutletChannel
from users.selectors import visible_field_staff

from . import services
from .models import FieldSettings, NonProductiveReason, Order, Visit
from .serializers import FieldSettingsSerializer, OrderSerializer, ReasonSerializer, VisitSerializer

FIELD_ROLES = (Role.EMPLOYEE, Role.MANAGER)


class FieldView(APIView):
    permission_classes = [role_required(*FIELD_ROLES)]

    def day(self, request):
        value = request.query_params.get("date")
        day = parse_date(value) if value else business_date()
        if day is None:
            raise ClientException("`date` must be in YYYY-MM-DD format.")
        return day


def _outlet_row(outlet):
    return {
        "id": outlet.id,
        "code": outlet.code,
        "name": outlet.name,
        "name_bn": outlet.name_bn,
        "owner_name": outlet.owner_name,
        "phone": outlet.phone,
        "address": outlet.address,
        "address_bn": outlet.address_bn,
        "channel": outlet.channel_id,
        "channel_name": outlet.channel.name,
        "latitude": outlet.latitude,
        "longitude": outlet.longitude,
        "status": outlet.status,
    }


class BootstrapView(FieldView):
    """Everything the phone needs to work offline for the day."""

    def get(self, request):
        user = request.user
        day = business_date()
        rules = FieldSettings.load()

        outlets = Outlet.objects.filter(territory_id=user.territory_id, is_active=True).select_related("channel")
        beats = Beat.objects.filter(territory_id=user.territory_id, is_active=True).prefetch_related("stops")
        today = services.beat_for_today(user)
        priced = with_current_prices(Product.objects.filter(is_active=True))

        return success_response(
            data={
                "date": day,
                "visit_radius_m": rules.order_radius_m,
                "photo_required": rules.photo_required,
                "max_discount_percent": float(rules.max_discount_percent),
                "territory": user.territory.name if user.territory else None,
                "today_beat": today.id if today else None,
                "beats": [
                    {"id": beat.id, "name": beat.name, "outlet_ids": [stop.outlet_id for stop in beat.stops.all()]}
                    for beat in beats
                ],
                "outlets": [_outlet_row(outlet) for outlet in outlets.exclude(status=Outlet.Status.REJECTED)],
                "products": [
                    {
                        "id": product.id,
                        "sku": product.sku,
                        "name": product.name,
                        "category": product.category.name,
                        "unit_name": product.unit_name,
                        "units_per_case": product.units_per_case,
                        "trade_price": str(product.trade_price),
                        "mrp": str(product.mrp),
                    }
                    for product in priced.select_related("category")
                    if product.trade_price is not None
                ],
                "reasons": list(NonProductiveReason.objects.filter(is_active=True).values("id", "name")),
                "channels": list(OutletChannel.objects.filter(is_active=True).values("id", "name")),
                "visited_outlet_ids": list(Visit.objects.filter(employee=user, date=day).values_list("outlet_id", flat=True).distinct()),
                "modules": user.company.modules(),
            }
        )


class SummaryView(FieldView):
    def get(self, request):
        day = business_date()
        return success_response(
            data={"today": services.day_summary(request.user, day), "month": services.month_progress(request.user, day)}
        )


class SyncView(FieldView):
    # Plain JSON parser: the batch keeps the phone's own camelCase keys, which
    # the API's default parser would otherwise rename on the way in.
    parser_classes = [JSONParser]

    def post(self, request):
        return success_response("Synced.", services.sync(request.user, request.data))


PHOTO_TYPES = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}


class VisitPhotoView(FieldView):
    parser_classes = [MultiPartParser]

    def post(self, request, client_id):
        visit = get_object_or_404(Visit, client_id=client_id, employee=request.user)
        photo = request.FILES.get("photo")
        if photo is None:
            raise ClientException("Attach a photo.")
        if photo.size > settings.VISIT_PHOTO_MAX_BYTES:
            raise ClientException("That photo is too large.")
        # The phone's own description of the file isn't trusted: the content
        # must really be a JPEG, PNG or WebP picture. Anything else (an SVG or
        # HTML page with a script in it, say) would otherwise be served from
        # the panel's own address.
        try:
            image = Image.open(photo)
            kind = image.format
            image.verify()
        except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError):
            raise ClientException("That file isn't an image.")
        if kind not in PHOTO_TYPES:
            raise ClientException("Send the photo as a JPEG, PNG or WebP picture.")
        photo.seek(0)
        photo.name = f"{uuid.uuid4().hex}.{PHOTO_TYPES[kind]}"
        visit.photo = photo
        visit.save(update_fields=["photo", "updated_at"])
        return success_response("Photo saved.")


class MyOrdersView(FieldView):
    """The rep's last 30 days of orders and how each one was delivered."""

    def get(self, request):
        since = business_date() - timedelta(days=30)
        orders = (
            Order.objects.filter(employee=request.user, date__gte=since)
            .select_related("outlet", "delivery")
            .prefetch_related("lines", "delivery__lines")
            .order_by("-date", "-id")[:100]
        )
        return success_response(data=[services.order_status_row(order) for order in orders])


class TerritoryDuesView(FieldView):
    def get(self, request):
        return success_response(data=services.territory_dues(request.user))


class DayEndView(FieldView):
    def post(self, request):
        closed = services.close_day(request.user)
        return success_response("Day closed.", {"date": closed.date, "closed_at": closed.closed_at})


class SkuReportView(FieldView):
    def get(self, request):
        return success_response(data=services.sku_report(request.user, self.day(request)))


class OutletReportView(FieldView):
    def get(self, request):
        return success_response(data=services.outlet_report(request.user, self.day(request)))


class KpiReportView(FieldView):
    def get(self, request):
        month = request.query_params.get("month") or business_date().strftime("%Y-%m")
        first, last = parse_month(month)
        return success_response(data=services.kpi_report(request.user, first, last))


class TimelineView(FieldView):
    def get(self, request):
        return success_response(data=services.timeline(request.user, self.day(request)))


class FieldSettingsView(APIView):
    def get_permissions(self):
        roles = STAFF_ROLES if self.request.method == "GET" else ADMIN_ROLES
        return [role_required(*roles)()]

    def get(self, request):
        return success_response(data=FieldSettingsSerializer(FieldSettings.load()).data)

    def patch(self, request):
        serializer = FieldSettingsSerializer(FieldSettings.load(), data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save()
        return success_response("Field rules saved.", serializer.data)


class ReasonViewSet(SetupViewSet):
    queryset = NonProductiveReason.objects.all()
    serializer_class = ReasonSerializer
    pagination_class = None


class _StaffScopedViewSet(SetupViewSet):
    """Records made in the field: staff read them for the people they
    supervise, and nothing here can be created or edited from the panel."""

    http_method_names = ["get", "head", "options"]
    filterset_fields = ["date", "employee", "outlet"]
    search_fields = ["outlet__name", "outlet__code", "employee__first_name", "employee__last_name"]

    def get_queryset(self):
        queryset = super().get_queryset()
        user = self.request.user
        if getattr(user, "role", None) not in STAFF_ROLES:
            return queryset.none()
        return queryset.filter(employee__in=visible_field_staff(user))


class OrderViewSet(_StaffScopedViewSet):
    queryset = Order.objects.select_related("employee", "outlet", "distributor").prefetch_related("lines__product")
    serializer_class = OrderSerializer
    http_method_names = ["get", "post", "head", "options"]
    filterset_fields = ["date", "employee", "outlet", "status", "kind"]
    write_roles = STAFF_ROLES

    def create(self, request, *args, **kwargs):
        raise ClientException("Orders are created in the mobile app.")

    @action(detail=True, methods=["post"])
    def cancel(self, request, pk=None):
        order = self.get_object()
        if hasattr(order, "delivery"):
            raise ClientException("This order has been delivered, so it can't be cancelled.")
        if order.status == Order.Status.CANCELLED:
            raise ClientException("This order is already cancelled.")
        order.status = Order.Status.CANCELLED
        order.save(update_fields=["status", "updated_at"])
        return Response(self.get_serializer(order).data)


class VisitViewSet(_StaffScopedViewSet):
    queryset = Visit.objects.select_related("employee", "outlet", "reason")
    serializer_class = VisitSerializer
    filterset_fields = ["date", "employee", "outlet", "outcome", "within_range"]
