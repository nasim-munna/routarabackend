from django.db.models import OuterRef, Subquery
from rest_framework.decorators import action
from rest_framework.response import Response

from common.dates import business_date
from common.exceptions import ClientException
from common.roles import Role
from common.viewsets import STAFF_ROLES, SetupViewSet

from .models import Category, Offer, Product, ProductPrice
from .serializers import CategorySerializer, OfferSerializer, ProductPriceSerializer, ProductSerializer


def with_current_prices(queryset):
    """Adds the trade price and MRP in force today to each product."""
    current = ProductPrice.objects.filter(
        product=OuterRef("pk"), effective_from__lte=business_date()
    ).order_by("-effective_from")
    return queryset.annotate(
        trade_price=Subquery(current.values("trade_price")[:1]),
        mrp=Subquery(current.values("mrp")[:1]),
    )


class OfferViewSet(SetupViewSet):
    read_roles = (*STAFF_ROLES, Role.EMPLOYEE)
    queryset = Offer.objects.all()
    serializer_class = OfferSerializer
    filterset_fields = ["is_active"]
    search_fields = ["title"]

    def get_queryset(self):
        queryset = super().get_queryset()
        if self.request.user.role == Role.EMPLOYEE:
            today = business_date()
            return queryset.filter(is_active=True, start_date__lte=today, end_date__gte=today)
        return queryset


class CategoryViewSet(SetupViewSet):
    queryset = Category.objects.all()
    serializer_class = CategorySerializer
    pagination_class = None


class ProductViewSet(SetupViewSet):
    read_roles = (*STAFF_ROLES, Role.DISTRIBUTOR)
    queryset = Product.objects.select_related("category")
    serializer_class = ProductSerializer
    filterset_fields = ["category", "is_active"]
    search_fields = ["sku", "name"]

    def get_queryset(self):
        return with_current_prices(super().get_queryset())

    @action(detail=True, methods=["get", "post"], pagination_class=None, filter_backends=[])
    def prices(self, request, pk=None):
        product = self.get_object()

        if request.method == "GET":
            return Response(ProductPriceSerializer(product.prices.all(), many=True).data)

        serializer = ProductPriceSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if product.prices.filter(effective_from=serializer.validated_data["effective_from"]).exists():
            raise ClientException("This product already has a price from that date.")
        serializer.save(product=product, created_by=request.user)
        return Response(serializer.data, status=201)
