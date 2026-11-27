"""Salesperson ranking: who sold the most, hit their target, took the most
orders or turned the most visits into orders, over a period.

Only field reps (Employees) are ranked. Sales are submitted orders, the same
as the sales report and the rep's monthly progress; cancelled orders don't
count. Targets are monthly, so a period's target is each month's target in
proportion to the days of that month the period covers.
"""

import calendar
from datetime import date, timedelta
from decimal import Decimal

from django.db.models import Count, Q, Sum

from common.dates import business_date
from common.exceptions import ClientException
from common.roles import Role
from fieldwork.models import Order, Visit
from planning.models import MonthlyTarget
from users.models import User

PERIODS = ("today", "week", "month", "custom")
MEASURES = ("sales", "achievement", "orders", "strike_rate")
MAX_DAYS = 366
TOP_FOR_REPS = 10
CENTS = Decimal("0.01")


def week_start(day):
    """Bangladesh's working week starts on Saturday."""
    return day - timedelta(days=(day.weekday() - 5) % 7)


def period_range(period, today, first=None, last=None):
    """The period asked for, and the comparable period just before it."""
    if period == "today":
        return (today, today), (today - timedelta(days=1),) * 2
    if period == "week":
        start = week_start(today)
        span = (today - start).days
        return (start, today), (start - timedelta(days=7), start - timedelta(days=7) + timedelta(days=span))
    if period == "month":
        start = today.replace(day=1)
        previous_end = start - timedelta(days=1)
        previous_start = previous_end.replace(day=1)
        same_day = previous_start.replace(day=min(today.day, previous_end.day))
        return (start, today), (previous_start, same_day)
    if first is None or last is None:
        raise ClientException("Choose both dates for a custom range.")
    if first > last:
        raise ClientException("The start date must be before the end date.")
    if (last - first).days + 1 > MAX_DAYS:
        raise ClientException("Choose a range of one year or less.")
    length = (last - first).days + 1
    return (first, last), (first - timedelta(days=length), first - timedelta(days=1))


def prorated_targets(rep_ids, first, last):
    """Each rep's target for the days from `first` to `last`."""
    months = []
    cursor = first.replace(day=1)
    while cursor <= last:
        days_in_month = calendar.monthrange(cursor.year, cursor.month)[1]
        month_end = cursor.replace(day=days_in_month)
        covered = (min(last, month_end) - max(first, cursor)).days + 1
        months.append((cursor, Decimal(covered) / Decimal(days_in_month)))
        cursor = month_end + timedelta(days=1)

    share = dict(months)
    targets = {}
    for employee_id, month, amount in MonthlyTarget.objects.filter(
        employee_id__in=rep_ids, month__in=list(share)
    ).values_list("employee_id", "month", "amount"):
        targets[employee_id] = targets.get(employee_id, Decimal("0")) + amount * share[month]
    return targets


def figures(reps, first, last):
    """Sales, orders, visits and target for each rep, over the period."""
    ids = [rep.id for rep in reps]
    orders = {
        row["employee_id"]: row
        for row in Order.objects.filter(employee_id__in=ids, date__range=(first, last), status=Order.Status.SUBMITTED)
        .values("employee_id")
        .annotate(sales=Sum("total"), orders=Count("id"), outlets=Count("outlet", distinct=True))
    }
    visits = {
        row["employee_id"]: row
        for row in Visit.objects.filter(employee_id__in=ids, date__range=(first, last))
        .values("employee_id")
        .annotate(visits=Count("id"), productive=Count("id", filter=Q(outcome=Visit.Outcome.PRODUCTIVE)))
    }
    targets = prorated_targets(ids, first, last)

    rows = []
    for rep in reps:
        sold = orders.get(rep.id, {})
        seen = visits.get(rep.id, {})
        sales = sold.get("sales") or Decimal("0")
        count = sold.get("orders") or 0
        visit_count = seen.get("visits") or 0
        productive = seen.get("productive") or 0
        target = targets.get(rep.id)
        rows.append({
            "user_id": rep.id,
            "name": rep.get_full_name(),
            "division_name": rep.division.name if rep.division_id else None,
            "territory_name": rep.territory.name if rep.territory_id else None,
            "sales": sales,
            "orders": count,
            "outlets": sold.get("outlets") or 0,
            "average_order": sales / count if count else Decimal("0"),
            "visits": visit_count,
            "productive": productive,
            "strike_rate": round(productive / visit_count * 100, 1) if visit_count else 0.0,
            "target": target,
            "achievement": round(float(sales / target * 100), 1) if target else None,
        })
    return rows


def _sort_key(measure):
    if measure == "achievement":
        return lambda row: (-(row["achievement"] if row["achievement"] is not None else -1), -row["sales"], row["name"])
    if measure == "orders":
        return lambda row: (-row["orders"], -row["sales"], row["name"])
    if measure == "strike_rate":
        return lambda row: (-row["strike_rate"], -row["productive"], -row["sales"], row["name"])
    return lambda row: (-row["sales"], -row["orders"], row["name"])


def rank(rows, measure):
    """Sorts and numbers the rows. Reps level on everything the ranking uses,
    tie-breaks included, share a rank (1, 2, 2, 4); the name only orders them."""
    key = _sort_key(measure)
    rows = sorted(rows, key=key)
    previous_score, previous_rank = None, 0
    for position, row in enumerate(rows, start=1):
        score = key(row)[:-1]
        row["rank"] = previous_rank if score == previous_score else position
        previous_score, previous_rank = score, row["rank"]
    return rows


def ranked_reps(viewer, division_id=None):
    """The reps `viewer` may see ranked: a manager's or rep's own division, or
    everyone for admins."""
    reps = User.objects.filter(role=Role.EMPLOYEE, is_deleted=False, is_active=True).select_related("division", "territory")
    if viewer.role in (Role.SUPER_ADMIN, Role.ADMIN):
        if division_id:
            reps = reps.filter(division_id=division_id)
    elif viewer.role in (Role.MANAGER, Role.EMPLOYEE) and viewer.division_id:
        reps = reps.filter(division_id=viewer.division_id)
    elif viewer.role == Role.MANAGER:
        reps = reps.none()
    return list(reps)


def _money(value):
    return str(Decimal(value).quantize(CENTS)) if value is not None else None


def leaderboard(viewer, period="month", measure="sales", first=None, last=None, division_id=None, today=None):
    if period not in PERIODS:
        raise ClientException("Choose today, week, month or a custom range.")
    if measure not in MEASURES:
        raise ClientException("Choose what to rank by: sales, achievement, orders or strike rate.")
    today = today or business_date()
    (first, last), (previous_first, previous_last) = period_range(period, today, first, last)

    reps = ranked_reps(viewer, division_id)
    rows = rank(figures(reps, first, last), measure)
    earlier = figures(reps, previous_first, previous_last)
    active_before = {row["user_id"] for row in earlier if row["orders"] or row["visits"]}
    before = {row["user_id"]: row["rank"] for row in rank(earlier, measure)}

    for row in rows:
        # Places moved since the previous period; None for someone with no
        # activity then, so a newcomer doesn't look like they jumped.
        row["rank_change"] = before[row["user_id"]] - row["rank"] if row["user_id"] in active_before else None
        for field in ("sales", "average_order", "target"):
            row[field] = _money(row[field])

    me = next((row for row in rows if row["user_id"] == viewer.id), None)
    if viewer.role == Role.EMPLOYEE:
        shown = rows[:TOP_FOR_REPS]
    else:
        shown = rows

    totals = {
        "sales": _money(sum((Decimal(row["sales"]) for row in rows), Decimal("0"))),
        "orders": sum(row["orders"] for row in rows),
        "visits": sum(row["visits"] for row in rows),
        "productive": sum(row["productive"] for row in rows),
    }
    return {
        "period": period,
        "by": measure,
        "from": first,
        "to": last,
        "previous": {"from": previous_first, "to": previous_last},
        "total_reps": len(rows),
        "totals": totals,
        "me": me,
        "rows": shown,
    }


def parse_day(value):
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        raise ClientException("Dates must look like 2026-11-27.")
