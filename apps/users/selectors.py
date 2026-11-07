"""Read-side helpers shared by the admin-panel endpoints."""

from common.roles import Role

from .models import User


def visible_field_staff(viewer):
    """The people `viewer` supervises: everyone who checks in and shares a
    location. Super Admin/Admin see Employees and Managers company-wide;
    Manager sees Employees in their own division - the same reach as
    common.permissions.authorize_can_view_user_data."""

    base = User.objects.filter(is_deleted=False).select_related("division", "district", "territory")

    if viewer.role in (Role.SUPER_ADMIN, Role.ADMIN):
        return base.filter(role__in=(Role.EMPLOYEE, Role.MANAGER))
    if viewer.role == Role.MANAGER:
        return base.filter(role=Role.EMPLOYEE, division_id=viewer.division_id)
    return base.none()
