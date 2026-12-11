from rest_framework import serializers

from .models import FieldSettings, NonProductiveReason, Order, OrderLine, Visit


class FieldSettingsSerializer(serializers.ModelSerializer):
    class Meta:
        model = FieldSettings
        fields = ("snapshot_minutes", "order_radius_m", "photo_required", "max_discount_percent", "require_gps_check")


class ReasonSerializer(serializers.ModelSerializer):
    class Meta:
        model = NonProductiveReason
        fields = ("id", "name", "is_active")


class OrderLineSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="product.name", read_only=True)
    sku = serializers.CharField(source="product.sku", read_only=True)

    class Meta:
        model = OrderLine
        fields = ("id", "product", "product_name", "sku", "quantity", "trade_price", "mrp", "amount")


class OrderSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.get_full_name", read_only=True)
    outlet_name = serializers.CharField(source="outlet.name", read_only=True)
    distributor_name = serializers.CharField(source="distributor.name", read_only=True)
    lines = OrderLineSerializer(many=True, read_only=True)

    class Meta:
        model = Order
        fields = (
            "id", "date", "captured_at", "kind", "status",
            "gross_total", "discount_percent", "discount_amount", "total", "note",
            "employee", "employee_name", "outlet", "outlet_name", "distributor", "distributor_name", "lines",
        )
        read_only_fields = fields


class VisitSerializer(serializers.ModelSerializer):
    employee_name = serializers.CharField(source="employee.get_full_name", read_only=True)
    outlet_name = serializers.CharField(source="outlet.name", read_only=True)
    reason_name = serializers.CharField(source="reason.name", read_only=True, default=None)
    photo_url = serializers.SerializerMethodField()

    class Meta:
        model = Visit
        fields = (
            "id", "date", "captured_at", "employee", "employee_name", "outlet", "outlet_name",
            "outcome", "reason_name", "note", "distance_m", "within_range", "mock", "accuracy_m", "photo_url",
        )
        read_only_fields = fields

    def get_photo_url(self, obj):
        return obj.photo.url if obj.photo else None
