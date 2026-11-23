"""
Role choices live in `common` (not `users`) so that any app can depend on
them without importing the `users` app's models at module load time -
avoids the circular-import trap called out in the architecture research
(common -> users/company -> everything else, never the reverse).
"""

from django.db import models


class Role(models.TextChoices):
    SUPER_ADMIN = "SUPER_ADMIN", "Super Admin"
    ADMIN = "ADMIN", "Admin"
    MANAGER = "MANAGER", "Manager"
    EMPLOYEE = "EMPLOYEE", "Employee"
    DISTRIBUTOR = "DISTRIBUTOR", "Distributor Operator"
    # Runs Routara itself and belongs to no company. Every company endpoint
    # names the roles it allows, so this role is turned away from all of them.
    PLATFORM_OWNER = "PLATFORM_OWNER", "Platform owner"


# Roles other than SUPER_ADMIN/ADMIN that are considered "company-wide staff"
# vs. division-scoped. Kept here as the single source of truth for the
# visibility matrix described in the rewrite plan.
COMPANY_WIDE_ROLES = (Role.SUPER_ADMIN, Role.ADMIN)
DIVISION_SCOPED_ROLES = (Role.MANAGER,)
