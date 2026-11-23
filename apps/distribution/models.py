from django.core.validators import MinValueValidator
from django.db import models

from common.models import TimeStampedModel
from tenancy.models import CompanyOwned


class StockMovement(CompanyOwned):
    """The stock ledger. Rows are only ever added, so a distributor's stock is
    always the sum of its movements and every figure can be traced back."""

    class Kind(models.TextChoices):
        RECEIPT = "RECEIPT", "Received from company"
        DELIVERY = "DELIVERY", "Delivered to outlet"
        DAMAGE = "DAMAGE", "Damaged"
        ADJUSTMENT = "ADJUSTMENT", "Adjustment"

    distributor = models.ForeignKey("trade.Distributor", on_delete=models.PROTECT, related_name="stock_movements")
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="stock_movements")
    quantity = models.IntegerField(help_text="Positive adds stock, negative removes it.")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    date = models.DateField()
    reference = models.CharField(max_length=40, blank=True)
    note = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey("users.User", on_delete=models.PROTECT, related_name="+")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        indexes = [models.Index(fields=["distributor", "product", "date"])]


class Indent(CompanyOwned, TimeStampedModel):
    """A distributor's request for stock from the company."""

    class Status(models.TextChoices):
        REQUESTED = "REQUESTED", "Requested"
        INVOICED = "INVOICED", "Invoiced"
        REJECTED = "REJECTED", "Rejected"

    number = models.CharField(max_length=20, null=True, blank=True)
    distributor = models.ForeignKey("trade.Distributor", on_delete=models.PROTECT, related_name="indents")
    date = models.DateField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.REQUESTED)
    note = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey("users.User", on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["company", "number"], name="unique_indent_number_per_company"),
        ]
        ordering = ["-date", "-id"]


class IndentLine(CompanyOwned):
    indent = models.ForeignKey(Indent, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="+")
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])


class PrimaryInvoice(CompanyOwned, TimeStampedModel):
    """Goods the company bills to a distributor. Stock only changes when the
    distributor confirms they arrived."""

    class Status(models.TextChoices):
        ISSUED = "ISSUED", "Issued"
        RECEIVED = "RECEIVED", "Received"

    number = models.CharField(max_length=20, null=True, blank=True)
    indent = models.OneToOneField(Indent, on_delete=models.PROTECT, related_name="invoice")
    distributor = models.ForeignKey("trade.Distributor", on_delete=models.PROTECT, related_name="primary_invoices")
    date = models.DateField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ISSUED)
    total = models.DecimalField(max_digits=14, decimal_places=2)
    received_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["company", "number"], name="unique_primaryinvoice_number_per_company"),
        ]
        ordering = ["-date", "-id"]


class PrimaryInvoiceLine(CompanyOwned):
    invoice = models.ForeignKey(PrimaryInvoice, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="+")
    quantity = models.PositiveIntegerField()
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    amount = models.DecimalField(max_digits=14, decimal_places=2)


class Deposit(CompanyOwned, TimeStampedModel):
    """Money a distributor pays the company. It only counts once confirmed."""

    class Status(models.TextChoices):
        PENDING = "PENDING", "Pending"
        CONFIRMED = "CONFIRMED", "Confirmed"
        REJECTED = "REJECTED", "Rejected"

    class Method(models.TextChoices):
        BANK = "BANK", "Bank"
        CASH = "CASH", "Cash"
        MOBILE = "MOBILE", "Mobile banking"

    distributor = models.ForeignKey("trade.Distributor", on_delete=models.PROTECT, related_name="deposits")
    date = models.DateField()
    amount = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(0.01)])
    method = models.CharField(max_length=20, choices=Method.choices)
    reference = models.CharField(max_length=80, blank=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.PENDING)
    created_by = models.ForeignKey("users.User", on_delete=models.PROTECT, related_name="+")
    confirmed_by = models.ForeignKey("users.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+")

    class Meta:
        ordering = ["-date", "-id"]


class Delivery(CompanyOwned, TimeStampedModel):
    """Goods handed to an outlet against one order. This is the sales invoice:
    it can be less than the order when stock runs short."""

    number = models.CharField(max_length=20, null=True, blank=True)
    order = models.OneToOneField("fieldwork.Order", on_delete=models.PROTECT, related_name="delivery")
    distributor = models.ForeignKey("trade.Distributor", on_delete=models.PROTECT, related_name="deliveries")
    outlet = models.ForeignKey("trade.Outlet", on_delete=models.PROTECT, related_name="deliveries")
    date = models.DateField()
    gross_total = models.DecimalField(max_digits=14, decimal_places=2)
    discount_amount = models.DecimalField(max_digits=14, decimal_places=2)
    total = models.DecimalField(max_digits=14, decimal_places=2)
    created_by = models.ForeignKey("users.User", on_delete=models.PROTECT, related_name="+")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["company", "number"], name="unique_delivery_number_per_company"),
        ]
        ordering = ["-date", "-id"]
        verbose_name_plural = "deliveries"


class DeliveryLine(CompanyOwned):
    delivery = models.ForeignKey(Delivery, on_delete=models.CASCADE, related_name="lines")
    order_line = models.OneToOneField("fieldwork.OrderLine", on_delete=models.PROTECT, related_name="delivery_line")
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="+")
    quantity = models.PositiveIntegerField()
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    amount = models.DecimalField(max_digits=14, decimal_places=2)


class OutletPayment(CompanyOwned, TimeStampedModel):
    """Money an outlet pays its distributor, at delivery or later."""

    distributor = models.ForeignKey("trade.Distributor", on_delete=models.PROTECT, related_name="outlet_payments")
    outlet = models.ForeignKey("trade.Outlet", on_delete=models.PROTECT, related_name="payments")
    delivery = models.ForeignKey(Delivery, on_delete=models.PROTECT, null=True, blank=True, related_name="payments")
    date = models.DateField()
    amount = models.DecimalField(max_digits=14, decimal_places=2, validators=[MinValueValidator(0.01)])
    created_by = models.ForeignKey("users.User", on_delete=models.PROTECT, related_name="+")

    class Meta:
        ordering = ["-date", "-id"]


class DamageClaim(CompanyOwned, TimeStampedModel):
    """Damaged goods the company is asked to cover. Warehouse damage is stock
    the distributor holds, so approving it removes that stock. Trade damage
    came back from outlets and was never in stock."""

    class Kind(models.TextChoices):
        WAREHOUSE = "WAREHOUSE", "Warehouse"
        TRADE = "TRADE", "Trade"

    class Status(models.TextChoices):
        SUBMITTED = "SUBMITTED", "Submitted"
        VERIFIED = "VERIFIED", "Verified"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    number = models.CharField(max_length=20, null=True, blank=True)
    distributor = models.ForeignKey("trade.Distributor", on_delete=models.PROTECT, related_name="damage_claims")
    outlet = models.ForeignKey("trade.Outlet", on_delete=models.PROTECT, null=True, blank=True, related_name="damage_claims")
    kind = models.CharField(max_length=20, choices=Kind.choices)
    date = models.DateField()
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.SUBMITTED)
    total = models.DecimalField(max_digits=14, decimal_places=2)
    note = models.CharField(max_length=300, blank=True)
    rejection_reason = models.CharField(max_length=300, blank=True)
    created_by = models.ForeignKey("users.User", on_delete=models.PROTECT, related_name="+")
    verified_by = models.ForeignKey("users.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    approved_by = models.ForeignKey("users.User", on_delete=models.PROTECT, null=True, blank=True, related_name="+")

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["company", "number"], name="unique_damageclaim_number_per_company"),
        ]
        ordering = ["-date", "-id"]


class DamageLine(CompanyOwned):
    claim = models.ForeignKey(DamageClaim, on_delete=models.CASCADE, related_name="lines")
    product = models.ForeignKey("catalog.Product", on_delete=models.PROTECT, related_name="+")
    quantity = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    unit_price = models.DecimalField(max_digits=12, decimal_places=2)
    amount = models.DecimalField(max_digits=14, decimal_places=2)
