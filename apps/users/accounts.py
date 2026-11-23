"""One person, several companies.

A person signs in with one email and password. Each company they work for has
its own User record for them, holding their role, division and territory
there, so every existing permission rule keeps working unchanged. Switching
company swaps to the record in the other company.

Only admins and managers can belong to more than one company. Reps and
distributor operators work in the field app, which signs in to one company.
"""

from common.roles import Role
from tenancy.context import all_companies

from .models import User

MULTI_COMPANY_ROLES = (Role.SUPER_ADMIN, Role.ADMIN, Role.MANAGER)


def records_of(email):
    """Every live record for this email, in all companies."""
    with all_companies():
        return list(
            User.objects.filter(email=email, is_deleted=False, is_active=True)
            .select_related("company")
            .order_by("company__name", "id")
        )


def other_records(user):
    return [record for record in records_of(user.email) if record.pk != user.pk]


def works_elsewhere(user):
    """True when the person also has a record in another company. Admins in one
    company must not change such a person's sign-in details, or they could take
    over the person's access to the other company."""
    return bool(other_records(user))


def set_password_everywhere(user, raw_password):
    """A person has one password, so it changes in every company at once."""
    user.set_password(raw_password)
    user.save(update_fields=["password", "updated_at"])
    with all_companies():
        User.objects.filter(email=user.email).exclude(pk=user.pk).update(password=user.password)


def companies_of(user):
    return [
        {"id": record.company_id, "name": record.company.name, "role": record.role, "current": record.pk == user.pk}
        for record in records_of(user.email)
        if record.company_id
    ]


def record_in(user, company_id):
    """The person's record in `company_id`, or None if they don't work there."""
    for record in records_of(user.email):
        if record.company_id == company_id:
            return record
    return None
