from django.db import models
from django.db.models import Q

from common.models import TimeStampedModel

from .context import CompanyScopeError, get_company_id, scope_disabled


class Company(TimeStampedModel):
    """A customer of Routara. Everything its people create belongs to it, and
    nobody outside it can see that data."""

    class Status(models.TextChoices):
        TRIAL = "TRIAL", "Trial"
        ACTIVE = "ACTIVE", "Active"
        SUSPENDED = "SUSPENDED", "Suspended"
        CANCELLED = "CANCELLED", "Cancelled"

    name = models.CharField(max_length=200)
    slug = models.SlugField(max_length=60, unique=True)
    status = models.CharField(max_length=20, choices=Status.choices, default=Status.ACTIVE)
    phone = models.CharField(max_length=50, blank=True)
    email = models.EmailField(blank=True, help_text="Who signed the company up, checked with an emailed code.")
    setup_checklist_hidden = models.BooleanField(default=False, help_text="An admin hid the first-steps checklist.")
    trial_ends_at = models.DateTimeField(null=True, blank=True, help_text="Empty for companies that aren't on a trial.")
    plan = models.ForeignKey(
        "billing.Plan", on_delete=models.PROTECT, null=True, blank=True, related_name="companies",
        help_text="Empty while on the free trial, which has every module.",
    )
    billing_cycle = models.CharField(max_length=10, default="MONTHLY", help_text="MONTHLY or YEARLY.")
    paid_until = models.DateField(null=True, blank=True, help_text="Last day the company has paid for.")
    pending_plan = models.ForeignKey(
        "billing.Plan", on_delete=models.PROTECT, null=True, blank=True, related_name="+",
        help_text="A smaller plan, or another billing cycle, starting at the next renewal.",
    )
    pending_cycle = models.CharField(max_length=10, blank=True)
    cancel_at_period_end = models.BooleanField(default=False, help_text="Stops at paid_until instead of renewing.")
    ended_at = models.DateTimeField(null=True, blank=True, help_text="When the company stopped: trial ended, paused or cancelled.")
    delete_data_on = models.DateField(
        null=True, blank=True, help_text="Everything the company has is deleted on this day, unless it comes back first.",
    )
    deletion_notices_sent = models.PositiveSmallIntegerField(default=0)
    data_deleted_at = models.DateTimeField(null=True, blank=True, help_text="When its data was deleted. Invoices are kept.")
    field_user_limit = models.PositiveIntegerField(
        null=True, blank=True, help_text="This company's own limit on reps and managers. Empty uses the plan's.",
    )
    price_per_field_user = models.DecimalField(
        max_digits=10, decimal_places=2, null=True, blank=True,
        help_text="Taka per field user per month. Empty uses the plan's price.",
    )
    suspension_reason = models.CharField(
        max_length=20, blank=True, help_text="UNPAID when paused for an overdue invoice, so paying reopens it.",
    )

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "companies"

    def __str__(self):
        return self.name

    def blocked_reason(self, now=None):
        """Why the company's people can't use Routara right now, or None."""
        from django.utils import timezone

        if self.status == self.Status.SUSPENDED:
            return "UNPAID" if self.suspension_reason == "UNPAID" else "SUSPENDED"
        if self.status == self.Status.CANCELLED:
            return "CANCELLED"
        if self.status == self.Status.TRIAL and self.trial_ends_at and self.trial_ends_at <= (now or timezone.now()):
            return "TRIAL_ENDED"
        return None

    def field_user_count(self):
        """Reps and managers: the people who use the mobile app."""
        from common.roles import Role
        from users.models import User

        from .context import all_companies

        with all_companies():
            return User.objects.filter(
                company=self, is_deleted=False, role__in=(Role.EMPLOYEE, Role.MANAGER)
            ).count()

    def monthly_price(self, plan=None):
        """Taka per field user per month: the company's own price, or its plan's."""
        from decimal import Decimal

        if self.price_per_field_user is not None:
            return self.price_per_field_user
        plan = plan or self.plan
        return plan.price_per_user if plan else Decimal("0")

    def modules(self):
        """The modules this company can use. A free trial has them all, also
        when the owner gives a trial to a company that already has a plan."""
        from billing import modules

        if self.plan_id is None or self.status == self.Status.TRIAL:
            return list(modules.ALL)
        return modules.clean(self.plan.modules)

    def has_module(self, code):
        return code in self.modules()

    def user_limit(self):
        """How many field users the company may have: its own limit if the
        owner set one, otherwise its plan's. None means no limit."""
        if self.field_user_limit is not None:
            return self.field_user_limit
        if self.plan_id is None or self.status == self.Status.TRIAL:
            return None
        return self.plan.max_field_users

    def trial_days_left(self, now=None):
        if self.status != self.Status.TRIAL or self.trial_ends_at is None:
            return None
        from django.utils import timezone

        seconds = (self.trial_ends_at - (now or timezone.now())).total_seconds()
        return max(0, -(-int(seconds) // 86400))

    @classmethod
    def only_one(cls):
        """The company, on a server that has exactly one. Lets a single-company
        install keep working when something is created outside a request,
        such as `createsuperuser`."""
        companies = list(cls.objects.all()[:2])
        return companies[0] if len(companies) == 1 else None


class CompanyQuerySet(models.QuerySet):
    """Adds "this company only" just before the query runs, not when it is
    built. Serializers and forms build querysets once, when the code loads,
    before anyone has signed in; filtering at run time keeps those correct for
    every request."""

    # Strict querysets refuse to run with no company set. The user list isn't
    # strict, because signing in has to find a user before any company is known.
    strict = True

    def _scope(self):
        if scope_disabled():
            return
        company_id = get_company_id()
        if company_id is None:
            if self.strict:
                raise CompanyScopeError(f"No company is set, so {self.model.__name__} records can't be used.")
            return
        self.query.add_q(Q(company_id=company_id))

    def _fetch_all(self):
        if self._result_cache is None and not getattr(self, "_company_scoped", False):
            self._scope()
            self._company_scoped = True
        super()._fetch_all()

    def _scoped_clone(self):
        clone = self._chain()
        clone._scope()
        clone._company_scoped = True
        return clone

    def count(self):
        if self._result_cache is not None:
            return len(self._result_cache)
        return super(CompanyQuerySet, self._scoped_clone()).count()

    def exists(self):
        if self._result_cache is not None:
            return bool(self._result_cache)
        return super(CompanyQuerySet, self._scoped_clone()).exists()

    def aggregate(self, *args, **kwargs):
        return super(CompanyQuerySet, self._scoped_clone()).aggregate(*args, **kwargs)

    def update(self, **kwargs):
        return super(CompanyQuerySet, self._scoped_clone()).update(**kwargs)

    update.alters_data = True

    def delete(self):
        return super(CompanyQuerySet, self._scoped_clone()).delete()

    delete.alters_data = True

    def iterator(self, *args, **kwargs):
        return super(CompanyQuerySet, self._scoped_clone()).iterator(*args, **kwargs)

    def bulk_create(self, objs, *args, **kwargs):
        objs = list(objs)
        for obj in objs:
            if hasattr(obj, "fill_company"):
                obj.fill_company()
        return super().bulk_create(objs, *args, **kwargs)

    bulk_create.alters_data = True


class CompanyManager(models.Manager.from_queryset(CompanyQuerySet)):
    pass


class CompanyOwned(models.Model):
    """Base for every table that belongs to one company.

    `objects` only ever sees the current company. `all_companies` sees every
    company and is only for the platform owner's tools and maintenance."""

    company = models.ForeignKey(Company, on_delete=models.PROTECT, related_name="+", editable=False)

    objects = CompanyManager()
    all_companies = models.Manager()

    class Meta:
        abstract = True

    def fill_company(self):
        current = get_company_id()
        if self.company_id is None:
            if current is None:
                raise CompanyScopeError(f"No company is set, so this {type(self).__name__} can't be saved.")
            self.company_id = current
        elif current is not None and self.company_id != current:
            raise CompanyScopeError(f"This {type(self).__name__} belongs to another company.")

    def save(self, *args, **kwargs):
        self.fill_company()
        super().save(*args, **kwargs)


class SupportContact(TimeStampedModel):
    """Who customers can reach at Metaboxsoft, shown behind the contact
    button in every company's panel. Set by the platform owner."""

    label = models.CharField(max_length=80, help_text='What it is for, such as "Emergency support".')
    name = models.CharField(max_length=120, blank=True)
    phone = models.CharField(max_length=50, blank=True)
    whatsapp = models.CharField(max_length=50, blank=True)
    email = models.EmailField(blank=True)
    hours = models.CharField(max_length=120, blank=True, help_text='When to call, such as "Every day, 9am to 9pm".')
    note = models.CharField(max_length=300, blank=True)
    is_active = models.BooleanField(default=True)
    sort_order = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ["sort_order", "id"]

    def __str__(self):
        return self.label


class Counter(models.Model):
    """Running numbers per company, so each company's outlets, invoices and
    deliveries start at 1."""

    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="+")
    name = models.CharField(max_length=20)
    value = models.PositiveBigIntegerField(default=0)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["company", "name"], name="unique_counter_per_company")]


class OwnerAction(models.Model):
    """What the platform owner did to a company, for the record."""

    owner = models.ForeignKey("users.User", on_delete=models.PROTECT, related_name="+")
    company = models.ForeignKey(Company, on_delete=models.CASCADE, related_name="owner_actions")
    action = models.CharField(max_length=40)
    detail = models.CharField(max_length=300, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]
