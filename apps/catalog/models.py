from django.core.validators import MinValueValidator
from django.db import models

from common.models import TimeStampedModel
from tenancy.models import CompanyOwned


class Category(CompanyOwned, TimeStampedModel):
    name = models.CharField(max_length=120)
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["company", "name"], name="unique_category_name_per_company"),
        ]
        ordering = ["name"]
        verbose_name_plural = "categories"

    def __str__(self):
        return self.name


class Product(CompanyOwned, TimeStampedModel):
    sku = models.CharField(max_length=40)
    name = models.CharField(max_length=200)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="products")
    unit_name = models.CharField(max_length=30, default="pcs")
    units_per_case = models.PositiveIntegerField(default=1, validators=[MinValueValidator(1)])
    is_active = models.BooleanField(default=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["company", "sku"], name="unique_product_sku_per_company"),
        ]
        ordering = ["name"]

    def __str__(self):
        return f"{self.sku} {self.name}"


class Offer(CompanyOwned, TimeStampedModel):
    """A trade offer reps can see. It's information only: prices and discounts
    on orders never change because of it."""

    title = models.CharField(max_length=120)
    details = models.CharField(max_length=500, blank=True)
    start_date = models.DateField()
    end_date = models.DateField()
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["-start_date", "-id"]

    def __str__(self):
        return self.title


class ProductPrice(CompanyOwned, TimeStampedModel):
    """Prices are dated rather than overwritten, so an order placed in March
    can still be explained after the price changes in April."""

    product = models.ForeignKey(Product, on_delete=models.CASCADE, related_name="prices")
    trade_price = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0.01)])
    mrp = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(0.01)])
    effective_from = models.DateField()
    created_by = models.ForeignKey("users.User", on_delete=models.SET_NULL, null=True, related_name="+")

    class Meta:
        ordering = ["-effective_from"]
        constraints = [models.UniqueConstraint(fields=["product", "effective_from"], name="unique_price_per_product_day")]
