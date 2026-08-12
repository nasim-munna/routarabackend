from collections import defaultdict
from calendar import monthrange
from datetime import date as date_cls

from django.conf import settings
from django.contrib.gis.geos import Point
from django.contrib.gis.measure import D
from django.utils import timezone

from common.exceptions import ClientException
from company.models import District

from .models import Attendance


def is_within_geofence(user, lat, lng):
    """PostGIS ST_DWithin (via the `dwithin` lookup) against the user's
    assigned District center point - the district's field is a `geography`
    point, so this is an accurate geodesic (meters) check, not a naive
    flat-earth degree comparison."""

    if not user.district_id:
        raise ClientException("No district assigned - cannot verify attendance location.")

    point = Point(lng, lat, srid=4326)
    radius = settings.ATTENDANCE_GEOFENCE_RADIUS_M

    return District.objects.filter(pk=user.district_id, location__dwithin=(point, D(m=radius))).exists()


def record_attendance(user, attendance_type, lat, lng):
    """Validates geofence + sane check-in/check-out ordering, then writes
    the event. Unlike the legacy system (which never actually wired a real
    check-in path - see rewrite-plan notes), this enforces you can't check
    in twice in a row or check out without having checked in."""

    if not is_within_geofence(user, lat, lng):
        raise ClientException(
            f"You must be within {settings.ATTENDANCE_GEOFENCE_RADIUS_M}m of your assigned "
            f"district to {attendance_type.replace('_', ' ').lower()}."
        )

    last_record = Attendance.objects.filter(user=user).order_by("-timestamp").first()

    if attendance_type == Attendance.Type.CHECK_IN:
        if last_record is not None and last_record.type == Attendance.Type.CHECK_IN:
            raise ClientException("You are already checked in.")
    else:
        if last_record is None or last_record.type == Attendance.Type.CHECK_OUT:
            raise ClientException("You are not currently checked in.")

    now = timezone.now()
    return Attendance.objects.create(user=user, date=now.date(), timestamp=now, type=attendance_type)


def build_blocks(records):
    """records: an iterable of Attendance rows already ordered by timestamp
    ascending. Ported from the legacy AttendanceServiceImpl.createBlocks -
    a second CHECK_IN with no CHECK_OUT in between is silently dropped
    (matches legacy), an orphan CHECK_OUT (no preceding CHECK_IN) still
    emits a block with check_in_time=None, and a still-open check-in at the
    end emits a trailing block with check_out_time=None."""

    blocks = []
    current_check_in = None

    for record in records:
        if record.type == Attendance.Type.CHECK_IN:
            if current_check_in is not None:
                continue
            current_check_in = record.timestamp
        else:  # CHECK_OUT
            if current_check_in is not None:
                blocks.append({"check_in_time": current_check_in, "check_out_time": record.timestamp})
                current_check_in = None
            else:
                blocks.append({"check_in_time": None, "check_out_time": record.timestamp})

    if current_check_in is not None:
        blocks.append({"check_in_time": current_check_in, "check_out_time": None})

    return blocks


def calculate_total_hours(blocks):
    """Note: an open (not-yet-checked-out) block uses timezone.now() as its
    end time, so the total is a live number that changes on every re-fetch
    during an open session - same behavior as the legacy calculation."""

    total_seconds = 0
    now = timezone.now()

    for block in blocks:
        check_in = block["check_in_time"]
        if check_in is None:
            continue
        check_out = block["check_out_time"] or now
        total_seconds += (check_out - check_in).total_seconds()

    return round(total_seconds / 3600, 2)


def get_daily_overview(for_date):
    """One row per user with at least one attendance record on for_date -
    company-wide (view layer applies role/division scoping on top)."""

    records = list(
        Attendance.objects.filter(date=for_date).select_related("user").order_by("timestamp")
    )
    by_user = defaultdict(list)
    for record in records:
        by_user[record.user_id].append(record)

    overview = []
    for user_id, user_records in by_user.items():
        blocks = build_blocks(user_records)
        if not blocks:
            continue
        overview.append(
            {
                "user_id": user_id,
                "user_name": user_records[0].user.get_full_name(),
                "first_check_in": blocks[0]["check_in_time"],
                "last_check_out": blocks[-1]["check_out_time"],
            }
        )
    return overview


def get_user_daily(user, for_date):
    records = list(Attendance.objects.filter(user=user, date=for_date).order_by("timestamp"))
    blocks = build_blocks(records)
    return {
        "user_id": user.id,
        "user_name": user.get_full_name(),
        "date": for_date,
        "blocks": blocks,
    }


def get_user_monthly(user, year, month):
    start = date_cls(year, month, 1)
    end = date_cls(year, month, monthrange(year, month)[1])

    records = list(
        Attendance.objects.filter(user=user, date__range=(start, end)).order_by("timestamp")
    )
    by_date = defaultdict(list)
    for record in records:
        by_date[record.date].append(record)

    result = []
    for day in sorted(by_date.keys()):
        blocks = build_blocks(by_date[day])
        result.append(
            {
                "date": day,
                "first_check_in": blocks[0]["check_in_time"] if blocks else None,
                "last_check_out": blocks[-1]["check_out_time"] if blocks else None,
                "total_hours": calculate_total_hours(blocks),
                "blocks": blocks,
            }
        )
    return result
