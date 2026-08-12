from django.utils import timezone

from common.roles import Role
from presence.utils import get_last_active_at, is_user_active


def get_admin_dashboard_stats():
    """Company-wide - Super Admin/Admin. Note the tile meaning is cleaner
    than the legacy 3-role dashboard (where "Total Managers" actually meant
    Admin count, since Manager didn't exist yet): now every tile name
    matches its real role."""

    from users.models import User

    active_users = User.objects.filter(
        role=Role.EMPLOYEE, is_deleted=False
    ).values_list("id", flat=True)

    return {
        "total_users": User.objects.filter(role=Role.EMPLOYEE, is_deleted=False).count(),
        "active_users": sum(1 for user_id in active_users if is_user_active(user_id)),
        "total_managers": User.objects.filter(role=Role.MANAGER, is_deleted=False).count(),
        "admin_users": User.objects.filter(role=Role.ADMIN, is_deleted=False).count(),
    }


def _get_division_employee_counts(division_id):
    """Shared by Manager and Employee dashboards - both see the same
    division-scoped "how many employees, how many active right now"
    figures for their own division."""

    from users.models import User

    employee_ids = list(
        User.objects.filter(
            role=Role.EMPLOYEE, division_id=division_id, is_deleted=False
        ).values_list("id", flat=True)
    )

    return {
        "total_employees": len(employee_ids),
        "active_employees": sum(1 for user_id in employee_ids if is_user_active(user_id)),
    }


def get_manager_dashboard_stats(manager):
    """Division-scoped equivalent for Manager."""

    return _get_division_employee_counts(manager.division_id)


def get_employee_dashboard_stats(user):
    """Division-scoped employee counts (same shape Manager sees for their
    division) plus self-service stats: shift start time, last active time,
    active hours, and today's total distance traveled."""

    from attendance.services import calculate_total_hours, get_user_daily
    from location.services import get_daily_distance_km

    today = timezone.localdate()
    daily = get_user_daily(user, today)
    blocks = daily["blocks"]

    stats = _get_division_employee_counts(user.division_id)
    stats.update(
        {
            "shift_start_time": blocks[0]["check_in_time"] if blocks else None,
            "last_active_at": get_last_active_at(user.id),
            "is_active": is_user_active(user.id),
            "active_hours": calculate_total_hours(blocks),
            "daily_distance_km": get_daily_distance_km(user.id, today),
        }
    )
    return stats
