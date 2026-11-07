from rest_framework import serializers

from common.exceptions import ClientException

from .models import Category, Offer, Product, ProductPrice


class CategorySerializer(serializers.ModelSerializer):
    class Meta:
        model = Category
        fields = ("id", "name", "is_active")


class ProductSerializer(serializers.ModelSerializer):
    category_name = serializers.CharField(source="category.name", read_only=True)
    trade_price = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True, default=None)
    mrp = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True, default=None)

    class Meta:
        model = Product
        fields = ("id", "sku", "name", "category", "category_name", "unit_name", "units_per_case", "trade_price", "mrp", "is_active")


class ProductPriceSerializer(serializers.ModelSerializer):
    class Meta:
        model = ProductPrice
        fields = ("id", "trade_price", "mrp", "effective_from")

    def validate(self, attrs):
        if attrs["trade_price"] > attrs["mrp"]:
            raise ClientException("Trade price can't be higher than MRP.")
        return attrs


class OfferSerializer(serializers.ModelSerializer):
    class Meta:
        model = Offer
        fields = ("id", "title", "details", "start_date", "end_date", "is_active")

    def validate(self, attrs):
        start = attrs.get("start_date", getattr(self.instance, "start_date", None))
        end = attrs.get("end_date", getattr(self.instance, "end_date", None))
        if start and end and end < start:
            raise serializers.ValidationError("The end date can't be before the start date.")
        return attrs
