from calendar import monthrange
from datetime import date

from django.db import transaction

from common.dates import business_date
from common.exceptions import ClientException
from trade.models import Outlet

from .models import Beat, BeatOutlet, ItineraryDay, MonthlyTarget


def parse_month(value):
    """"2026-11" -> (first day, last day)."""
    try:
        year, month = (int(part) for part in str(value).split("-"))
        return date(year, month, 1), date(year, month, monthrange(year, month)[1])
    except ValueError:
        raise ClientException("`month` must be in YYYY-MM format.")


@transaction.atomic
def set_beat_outlets(beat, outlet_ids):
    """Replaces the beat's stops, in the order given."""

    if len(set(outlet_ids)) != len(outlet_ids):
        raise ClientException("An outlet can only appear once in a beat.")

    outlets = Outlet.objects.filter(
        pk__in=outlet_ids, territory_id=beat.territory_id, status=Outlet.Status.APPROVED, is_active=True
    ).values_list("pk", flat=True)
    if len(outlets) != len(outlet_ids):
        raise ClientException("Beats can only use approved outlets from their own territory.")

    beat.stops.all().delete()
    BeatOutlet.objects.bulk_create(
        BeatOutlet(beat=beat, outlet_id=outlet_id, sequence=index)
        for index, outlet_id in enumerate(outlet_ids, start=1)
    )


@transaction.atomic
def set_itinerary(employee, first, last, days):
    """Replaces today onward in the month. Earlier days are history, so
    they're left exactly as they were worked."""

    if not employee.territory_id:
        raise ClientException("Assign this person to a territory first.")

    today = business_date()
    wanted = {row["date"]: row["beat"] for row in days if row["date"] >= today}

    if any(not first <= day <= last for day in wanted):
        raise ClientException("Every date must be inside the chosen month.")

    valid_beats = set(
        Beat.objects.filter(pk__in=wanted.values(), territory_id=employee.territory_id, is_active=True)
        .values_list("pk", flat=True)
    )
    if set(wanted.values()) - valid_beats:
        raise ClientException("Only active beats from this person's territory can be planned.")

    ItineraryDay.objects.filter(employee=employee, date__range=(max(first, today), last)).delete()
    ItineraryDay.objects.bulk_create(
        ItineraryDay(employee=employee, date=day, beat_id=beat) for day, beat in wanted.items()
    )


@transaction.atomic
def set_targets(first, rows):
    for row in rows:
        MonthlyTarget.objects.update_or_create(
            employee_id=row["employee"], month=first, defaults={"amount": row["amount"]}
        )
