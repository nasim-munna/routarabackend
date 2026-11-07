from rest_framework import serializers

from .models import DamageClaim, DamageLine, Delivery, DeliveryLine, Deposit, Indent, IndentLine, PrimaryInvoice, PrimaryInvoiceLine, StockMovement


class _NamedLine(serializers.ModelSerializer):
    product_name = serializers.CharField(source="product.name", read_only=True)
    sku = serializers.CharField(source="product.sku", read_only=True)


class IndentLineSerializer(_NamedLine):
    class Meta:
        model = IndentLine
        fields = ("id", "product", "product_name", "sku", "quantity")


class IndentSerializer(serializers.ModelSerializer):
    distributor_name = serializers.CharField(source="distributor.name", read_only=True)
    lines = IndentLineSerializer(many=True, read_only=True)

    class Meta:
        model = Indent
        fields = ("id", "number", "distributor", "distributor_name", "date", "status", "note", "lines")
        read_only_fields = fields


class InvoiceLineSerializer(_NamedLine):
    class Meta:
        model = PrimaryInvoiceLine
        fields = ("id", "product", "product_name", "sku", "quantity", "unit_price", "amount")


class PrimaryInvoiceSerializer(serializers.ModelSerializer):
    distributor_name = serializers.CharField(source="distributor.name", read_only=True)
    distributor_address = serializers.CharField(source="distributor.address", read_only=True)
    lines = InvoiceLineSerializer(many=True, read_only=True)

    class Meta:
        model = PrimaryInvoice
        fields = ("id", "number", "distributor", "distributor_name", "distributor_address", "date", "status", "total", "lines")
        read_only_fields = fields


class DepositSerializer(serializers.ModelSerializer):
    distributor_name = serializers.CharField(source="distributor.name", read_only=True)

    class Meta:
        model = Deposit
        fields = ("id", "distributor", "distributor_name", "date", "amount", "method", "reference", "status")
        read_only_fields = ("status",)


class DeliveryLineSerializer(_NamedLine):
    class Meta:
        model = DeliveryLine
        fields = ("id", "product", "product_name", "sku", "quantity", "unit_price", "amount")


class DeliverySerializer(serializers.ModelSerializer):
    outlet_name = serializers.CharField(source="outlet.name", read_only=True)
    outlet_address = serializers.CharField(source="outlet.address", read_only=True)
    distributor_name = serializers.CharField(source="distributor.name", read_only=True)
    distributor_address = serializers.CharField(source="distributor.address", read_only=True)
    distributor_phone = serializers.CharField(source="distributor.phone", read_only=True)
    lines = DeliveryLineSerializer(many=True, read_only=True)
    collected = serializers.SerializerMethodField()

    class Meta:
        model = Delivery
        fields = (
            "id", "number", "order", "outlet", "outlet_name", "outlet_address", "distributor", "distributor_name",
            "distributor_address", "distributor_phone", "date",
            "gross_total", "discount_amount", "total", "collected", "lines",
        )
        read_only_fields = fields

    def get_collected(self, obj):
        return str(sum((payment.amount for payment in obj.payments.all()), 0))


class DeliverLineInput(serializers.Serializer):
    order_line = serializers.IntegerField()
    quantity = serializers.IntegerField(min_value=0)


class DeliverInput(serializers.Serializer):
    order = serializers.IntegerField()
    lines = DeliverLineInput(many=True)
    collected = serializers.DecimalField(max_digits=14, decimal_places=2, min_value=0, default=0)


class ProductLineInput(serializers.Serializer):
    product = serializers.IntegerField()
    quantity = serializers.IntegerField(min_value=1)


class IndentInput(serializers.Serializer):
    distributor = serializers.IntegerField(required=False)
    note = serializers.CharField(required=False, allow_blank=True, default="", max_length=300)
    lines = ProductLineInput(many=True)


class ClaimInput(IndentInput):
    kind = serializers.ChoiceField(choices=DamageClaim.Kind.choices)
    outlet = serializers.IntegerField(required=False, allow_null=True)


class DamageLineSerializer(_NamedLine):
    class Meta:
        model = DamageLine
        fields = ("id", "product", "product_name", "sku", "quantity", "unit_price", "amount")


class DamageClaimSerializer(serializers.ModelSerializer):
    distributor_name = serializers.CharField(source="distributor.name", read_only=True)
    outlet_name = serializers.CharField(source="outlet.name", read_only=True, default=None)
    lines = DamageLineSerializer(many=True, read_only=True)

    class Meta:
        model = DamageClaim
        fields = (
            "id", "number", "distributor", "distributor_name", "outlet", "outlet_name", "kind", "date",
            "status", "total", "note", "rejection_reason", "lines",
        )
        read_only_fields = fields


class MovementSerializer(serializers.ModelSerializer):
    product_name = serializers.CharField(source="product.name", read_only=True)

    class Meta:
        model = StockMovement
        fields = ("id", "product", "product_name", "quantity", "kind", "date", "reference", "note", "created_at")
        read_only_fields = fields
