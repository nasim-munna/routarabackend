from collections import Counter
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db.models import Count, Sum

from common.dates import business_date, business_tz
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
    """Division-scoped employee counts plus the Manager's own work summary -
    Managers check in/out and share location exactly like Employees do, so
    they get the same self-service figures for themselves on top of the
    division numbers they supervise."""

    stats = _get_division_employee_counts(manager.division_id)
    stats.update(_get_self_work_summary(manager))
    return stats


def _get_self_work_summary(user):
    """Today's own attendance/activity figures, for whoever is asking about
    themselves. Scoped to business_date(), so it naturally starts over
    at midnight rather than needing anything to reset it."""

    from attendance.services import calculate_total_hours, get_user_daily
    from location.services import get_daily_distance_km

    today = business_date()
    blocks = get_user_daily(user, today)["blocks"]

    return {
        "shift_start_time": blocks[0]["check_in_time"] if blocks else None,
        "last_active_at": get_last_active_at(user.id),
        "is_active": is_user_active(user.id),
        "active_hours": calculate_total_hours(blocks),
        "daily_distance_km": get_daily_distance_km(user.id, today),
    }


def get_employee_dashboard_stats(user):
    """Division-scoped employee counts (same shape Manager sees for their
    division) plus self-service stats: shift start time, last active time,
    active hours, and today's total distance traveled."""

    stats = _get_division_employee_counts(user.division_id)
    stats.update(_get_self_work_summary(user))
    return stats


TREND_DAYS = 7


def _sales_overview(ids, today):
    from fieldwork.models import Order, Visit
    from planning.models import BeatOutlet, ItineraryDay, MonthlyTarget
    from planning.services import parse_month

    first, last = parse_month(today.strftime("%Y-%m"))
    orders = Order.objects.filter(employee_id__in=ids, status=Order.Status.SUBMITTED)
    today_orders = orders.filter(date=today)
    visits = Visit.objects.filter(employee_id__in=ids, date=today)

    beats = ItineraryDay.objects.filter(employee_id__in=ids, date=today).values_list("beat_id", flat=True)
    scheduled = BeatOutlet.objects.filter(beat_id__in=list(beats)).count()
    calls = visits.count()
    productive = visits.filter(outcome=Visit.Outcome.PRODUCTIVE).count()
    value = today_orders.aggregate(value=Sum("total"))["value"] or Decimal("0")
    memos = today_orders.count()
    target = MonthlyTarget.objects.filter(employee_id__in=ids, month=first).aggregate(value=Sum("amount"))["value"] or Decimal("0")
    achieved = orders.filter(date__range=(first, last)).aggregate(value=Sum("total"))["value"] or Decimal("0")

    return {
        "scheduled": scheduled,
        "calls": calls,
        "productive": productive,
        "call_percent": round(calls / scheduled * 100, 1) if scheduled else 0,
        "productive_percent": round(productive / calls * 100, 1) if calls else 0,
        "memos": memos,
        "net_order": str(value),
        "value_per_memo": str(round(value / memos, 2)) if memos else "0.00",
        "month_target": str(target),
        "month_achieved": str(achieved),
        "month_percent": round(float(achieved / target * 100), 1) if target else 0,
    }


def get_ops_overview(viewer):
    """Everything the admin panel's dashboard shows, scoped to the people
    `viewer` supervises, by business day and business-time hours."""

    from attendance.models import Attendance
    from presence.utils import IDLE, OFFLINE, ONLINE, get_last_seen_map, presence_status
    from users.selectors import visible_field_staff

    today = business_date()
    staff = list(visible_field_staff(viewer))
    ids = [person.id for person in staff]

    records = list(Attendance.objects.filter(date=today, user_id__in=ids).order_by("timestamp"))
    present_ids = {record.user_id for record in records if record.type == Attendance.Type.CHECK_IN}

    latest_type = {record.user_id: record.type for record in records}
    working = sum(1 for kind in latest_type.values() if kind == Attendance.Type.CHECK_IN)

    last_seen = get_last_seen_map(ids)
    statuses = {user_id: presence_status(last_seen.get(user_id)) for user_id in ids}
    status_counts = Counter(statuses.values())

    zone = business_tz()
    first_check_in_hour = {}
    for record in records:
        if record.type == Attendance.Type.CHECK_IN and record.user_id not in first_check_in_hour:
            first_check_in_hour[record.user_id] = record.timestamp.astimezone(zone).hour
    hour_counts = Counter(first_check_in_hour.values())

    divisions = {}
    for person in staff:
        row = divisions.setdefault(
            person.division_id,
            {
                "division_id": person.division_id,
                "name": person.division.name if person.division else None,
                "total": 0,
                "present": 0,
                "online": 0,
            },
        )
        row["total"] += 1
        row["present"] += person.id in present_ids
        row["online"] += statuses[person.id] == ONLINE

    start = today - timedelta(days=TREND_DAYS - 1)
    present_by_day = dict(
        Attendance.objects.filter(
            date__range=(start, today), user_id__in=ids, type=Attendance.Type.CHECK_IN
        )
        .order_by()
        .values_list("date")
        .annotate(present=Count("user_id", distinct=True))
    )

    return {
        "sales": _sales_overview(ids, today),
        "date": today,
        "time_zone": settings.BUSINESS_TIME_ZONE,
        "field_staff": len(staff),
        "present": len(present_ids),
        "working": working,
        "absent": len(staff) - len(present_ids),
        "attendance_rate": round(len(present_ids) / len(staff) * 100, 1) if staff else 0,
        "presence": {
            "online": status_counts[ONLINE],
            "idle": status_counts[IDLE],
            "offline": status_counts[OFFLINE],
        },
        "divisions": sorted(divisions.values(), key=lambda row: (-row["total"], row["name"] or "")),
        "check_ins_by_hour": [{"hour": hour, "count": hour_counts[hour]} for hour in range(24)],
        "trend": [
            {"date": day, "present": present_by_day.get(day, 0)}
            for day in (start + timedelta(days=offset) for offset in range(TREND_DAYS))
        ],
    }
