"""Starting a new company: the trial, its first admin and sensible defaults."""

from datetime import timedelta

from django.db import transaction
from django.utils import timezone
from django.utils.text import slugify

from common import emails
from common.roles import Role

from .context import use_company
from .models import Company

TRIAL_DAYS = 14
TRIAL_FIELD_USERS = 10

# Reps can't record a no-order visit without a reason, so every company starts
# with the common ones. Admins can add more.
DEFAULT_REASONS = ["Credit limit reached", "Enough stock", "Owner not available", "Shop closed"]


def unique_slug(name):
    base = slugify(name)[:50] or "company"
    slug, number = base, 2
    while Company.objects.filter(slug=slug).exists():
        slug = f"{base}-{number}"
        number += 1
    return slug


def start_company(*, company_name, first_name, email, phone, last_name="", password=None, password_hash=None):
    """Creates the company on a 14-day trial with its first admin. Pass
    `password_hash` instead of `password` for someone who already has a login."""

    from fieldwork.models import FieldSettings, NonProductiveReason
    from users.models import User

    with transaction.atomic():
        company = Company.objects.create(
            name=company_name,
            slug=unique_slug(company_name),
            phone=phone,
            email=email,
            status=Company.Status.TRIAL,
            trial_ends_at=timezone.now() + timedelta(days=TRIAL_DAYS),
            field_user_limit=TRIAL_FIELD_USERS,
        )
        with use_company(company):
            for name in DEFAULT_REASONS:
                NonProductiveReason.objects.create(name=name)
            FieldSettings.load()
            admin = User.objects.create_user(
                email=email, password=password, role=Role.SUPER_ADMIN, first_name=first_name, last_name=last_name,
                phone=phone, is_account_completed=True,
            )
            if password_hash:
                admin.password = password_hash
                admin.save(update_fields=["password", "updated_at"])

    emails.send(
        email,
        f"Welcome to Metaboxsoft SalesTracker, {company.name}",
        f"""Hello {first_name},

Your company {company.name} is set up on Metaboxsoft SalesTracker, with a free trial for the next {TRIAL_DAYS} days.

Sign in to the web panel: {emails.panel_link("/login")}

To get going, add your territories, products and outlets, then add your team. Your reps sign in to the SalesTracker mobile app with the email you give them.

The Metaboxsoft team
""",
    )
    return company, admin
