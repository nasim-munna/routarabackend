from django.db import models

from tenancy.models import CompanyOwned


class Invoice(CompanyOwned):
    """One month of Routara for one company, priced per field user."""

    class Status(models.TextChoices):
        UNPAID = "UNPAID", "Unpaid"
        PAID = "PAID", "Paid"
        VOID = "VOID", "Cancelled"

    class Via(models.TextChoices):
        MANUAL = "MANUAL", "Recorded by Metaboxsoft"
        SSLCOMMERZ = "SSLCOMMERZ", "Paid online"

    period_start = models.DateField()
    period_end = models.DateField(help_text="Last day the invoice covers.")
    field_users = models.PositiveIntegerField()
    unit_price = models.DecimalField(max_digits=10, decimal_places=2)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    issued_on = models.DateField()
    due_on = models.DateField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.UNPAID)
    paid_at = models.DateTimeField(null=True, blank=True)
    paid_via = models.CharField(max_length=20, choices=Via.choices, blank=True)
    payment_reference = models.CharField(max_length=120, blank=True)
    reminders_sent = models.PositiveSmallIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-issued_on", "-id"]
        constraints = [
            models.UniqueConstraint(fields=["company", "period_start"], name="one_invoice_per_company_period"),
        ]

    @property
    def number(self):
        return f"INV-{self.pk:06d}"


class Payment(CompanyOwned):
    """One attempt to pay an invoice online. SSLCommerz knows it by tran_id."""

    class Status(models.TextChoices):
        STARTED = "STARTED", "Started"
        PAID = "PAID", "Paid"
        FAILED = "FAILED", "Failed"

    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="payments")
    tran_id = models.CharField(max_length=40, unique=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.STARTED)
    val_id = models.CharField(max_length=80, blank=True)
    gateway_reply = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-created_at"]
