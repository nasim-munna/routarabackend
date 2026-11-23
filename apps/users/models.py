from django.contrib.auth.base_user import AbstractBaseUser
from django.contrib.auth.models import PermissionsMixin
from django.db import models

from common.models import TimeStampedModel
from common.roles import Role

from .managers import UserManager


class User(AbstractBaseUser, PermissionsMixin, TimeStampedModel):
    """Matches the legacy table_user_identity data, plus the new MANAGER
    role and is_active (Django auth convention - kept alongside is_deleted,
    which is our own business-level soft-delete flag; delete_user() below
    keeps both in sync so Django's own auth backends also reject deleted
    accounts, not just our custom permission checks)."""

    # A person has one email and password for every company they work for,
    # and one of these records in each of those companies, holding their role
    # and place there. See users/accounts.py.
    email = models.EmailField(db_index=True)
    company = models.ForeignKey(
        "tenancy.Company", on_delete=models.PROTECT, null=True, blank=True, related_name="users",
        help_text="Empty only for the platform's own staff.",
    )
    first_name = models.CharField(max_length=255, null=True, blank=True)
    last_name = models.CharField(max_length=255, null=True, blank=True)
    phone = models.CharField(max_length=50, null=True, blank=True)
    date_of_birth = models.CharField(max_length=50, null=True, blank=True)
    nid = models.CharField(max_length=100, null=True, blank=True)
    address_line = models.TextField(null=True, blank=True)

    division = models.ForeignKey(
        "company.Division", on_delete=models.PROTECT, null=True, blank=True, related_name="users"
    )
    district = models.ForeignKey(
        "company.District", on_delete=models.PROTECT, null=True, blank=True, related_name="users"
    )

    territory = models.ForeignKey(
        "territory.Territory", on_delete=models.SET_NULL, null=True, blank=True, related_name="staff"
    )

    distributor = models.ForeignKey(
        "trade.Distributor", on_delete=models.PROTECT, null=True, blank=True, related_name="operators",
        help_text="For Distributor Operators: the one distributor they work for.",
    )

    role = models.CharField(max_length=20, choices=Role.choices, default=Role.EMPLOYEE)

    is_account_completed = models.BooleanField(default=False)
    is_deleted = models.BooleanField(default=False)
    is_active = models.BooleanField(default=True)
    is_staff = models.BooleanField(default=False)

    objects = UserManager()

    USERNAME_FIELD = "email"
    REQUIRED_FIELDS = ["first_name", "last_name"]

    class Meta:
        ordering = ["-created_at"]
        constraints = [models.UniqueConstraint(fields=["company", "email"], name="unique_user_email_per_company")]

    def __str__(self):
        return f"{self.get_full_name()} <{self.email}>"

    def get_full_name(self):
        return " ".join(part for part in (self.first_name, self.last_name) if part) or self.email

    def get_short_name(self):
        return self.first_name or self.email

    def save(self, *args, **kwargs):
        # Platform owners run Routara itself and never belong to a company.
        if self.company_id is None and self.role != Role.PLATFORM_OWNER:
            from tenancy.context import get_company_id
            from tenancy.models import Company

            company_id = get_company_id()
            if company_id is None:
                only = Company.only_one()
                company_id = only.pk if only else None
            self.company_id = company_id
        super().save(*args, **kwargs)

    def soft_delete(self):
        self.is_deleted = True
        self.is_active = False
        self.save(update_fields=["is_deleted", "is_active", "updated_at"])

    @property
    def is_company_wide_role(self):
        from common.roles import COMPANY_WIDE_ROLES

        return self.role in COMPANY_WIDE_ROLES
