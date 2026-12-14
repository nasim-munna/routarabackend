from decimal import ROUND_HALF_UP, Decimal

from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models
from django.db.models import Q

from common.models import TimeStampedModel
from tenancy.models import CompanyOwned


class Cycle(models.TextChoices):
    MONTHLY = "MONTHLY", "Monthly"
    YEARLY = "YEARLY", "Yearly"


class Plan(TimeStampedModel):
    """What a company can buy. Set by the platform owner; prices are taka per
    field user (rep or manager) per month. A price change applies from each
    company's next invoice, never to one already issued."""

    code = models.SlugField(max_length=40, unique=True)
    name = models.CharField(max_length=80)
    description = models.CharField(max_length=300, blank=True)
    price_per_user = models.DecimalField(max_digits=10, decimal_places=2, validators=[MinValueValidator(Decimal("0"))])
    yearly_months = models.PositiveSmallIntegerField(
        default=10, validators=[MinValueValidator(1), MaxValueValidator(12)],
        help_text="Months charged for a year paid at once: 10 means two months free.",
    )
    max_field_users = models.PositiveIntegerField(null=True, blank=True, help_text="Empty means no limit.")
    modules = models.JSONField(default=list, blank=True, help_text="Module codes on top of field sales; see billing/modules.py.")
    is_public = models.BooleanField(default=True, help_text="Customers can pick it. Turn off for a plan made for one customer.")
    is_active = models.BooleanField(default=True, help_text="Off: nobody new can choose it. Companies already on it keep it.")
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "price_per_user", "id"]

    def __str__(self):
        return self.name

    def months_charged(self, cycle):
        return self.yearly_months if cycle == Cycle.YEARLY else 1

    def price(self, cycle, users):
        """Taka for one whole period of `cycle` for `users` field users."""
        return whole_taka(self.price_per_user * self.months_charged(cycle) * max(1, users))


def whole_taka(value):
    return Decimal(value).quantize(Decimal("1"), rounding=ROUND_HALF_UP)


class Invoice(CompanyOwned):
    """What a company owes for one period of its plan, or for an upgrade part
    way through one."""

    class Status(models.TextChoices):
        UNPAID = "UNPAID", "Unpaid"
        PAID = "PAID", "Paid"
        VOID = "VOID", "Cancelled"

    class Kind(models.TextChoices):
        SUBSCRIBE = "SUBSCRIBE", "New subscription"
        RENEWAL = "RENEWAL", "Renewal"
        UPGRADE = "UPGRADE", "Upgrade"

    class Via(models.TextChoices):
        MANUAL = "MANUAL", "Recorded by Metaboxsoft"
        TRANSFER = "TRANSFER", "Bank or mobile payment"
        SSLCOMMERZ = "SSLCOMMERZ", "Paid online"

    kind = models.CharField(max_length=12, choices=Kind.choices, default=Kind.RENEWAL)
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, null=True, blank=True, related_name="+")
    plan_name = models.CharField(max_length=80, blank=True, help_text="The plan's name when issued, kept if it's renamed.")
    cycle = models.CharField(max_length=10, choices=Cycle.choices, default=Cycle.MONTHLY)
    description = models.CharField(max_length=200, blank=True)
    period_start = models.DateField()
    period_end = models.DateField(help_text="Last day the invoice covers.")
    field_users = models.PositiveIntegerField()
    unit_price = models.DecimalField(max_digits=10, decimal_places=2, help_text="Taka per field user per month.")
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
        indexes = [models.Index(fields=["status", "due_on"])]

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


class Method(models.TextChoices):
    BKASH = "BKASH", "bKash"
    NAGAD = "NAGAD", "Nagad"
    ROCKET = "ROCKET", "Rocket"
    BANK = "BANK", "Bank transfer"
    OTHER = "OTHER", "Other"


class PaymentAccount(TimeStampedModel):
    """Where customers send money: a bKash number, a bank account. Set by the
    platform owner and shown on every company's Billing page."""

    method = models.CharField(max_length=10, choices=Method.choices)
    label = models.CharField(max_length=80, help_text='For example "bKash merchant".')
    details = models.TextField(help_text="Account name, number, branch: whatever the payer needs.")
    instructions = models.CharField(max_length=300, blank=True)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]

    def __str__(self):
        return self.label


class PaymentSubmission(CompanyOwned):
    """A customer saying "we paid": method, transaction ID and amount. The
    platform owner checks it against the account and approves or rejects it;
    approving pays the invoice."""

    class Status(models.TextChoices):
        PENDING = "PENDING", "Waiting for approval"
        APPROVED = "APPROVED", "Approved"
        REJECTED = "REJECTED", "Rejected"

    invoice = models.ForeignKey(Invoice, on_delete=models.CASCADE, related_name="submissions")
    method = models.CharField(max_length=10, choices=Method.choices)
    account = models.ForeignKey(PaymentAccount, on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    transaction_id = models.CharField(max_length=80)
    amount = models.DecimalField(max_digits=12, decimal_places=2, validators=[MinValueValidator(Decimal("1"))])
    paid_on = models.DateField()
    payer_note = models.CharField(max_length=300, blank=True)
    submitted_by = models.ForeignKey("users.User", on_delete=models.SET_NULL, null=True, related_name="+")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    reviewed_by = models.ForeignKey("users.User", on_delete=models.SET_NULL, null=True, blank=True, related_name="+")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_note = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
        constraints = [
            # The same transaction can't pay twice, across every company.
            models.UniqueConstraint(
                fields=["method", "transaction_id"], condition=~Q(status="REJECTED"), name="one_live_claim_per_transaction"
            ),
        ]
