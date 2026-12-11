from collections import defaultdict
from calendar import monthrange
from datetime import date as date_cls

from django.db.models import Count
from django.utils import timezone

from common.dates import business_date, business_day_bounds
from common.exceptions import ClientException
from common.geo import distance_m
from common.roles import Role
from location.gps import FAKE_GPS_MESSAGE, UPDATE_APP_MESSAGE, record_alert
from location.models import GpsAlert

from .models import Attendance


def check_in_zone(user, lat, lng):
    """Employees check in inside their territory's zone. A Manager with no
    territory covers a whole division, so has no single zone to be in."""

    if user.role == Role.MANAGER and not user.territory_id:
        return
    if not user.territory_id:
        raise ClientException("You don't have a territory yet. Ask your admin to assign one.")

    territory = user.territory
    if not territory.has_zone:
        raise ClientException("Your zone isn't set up yet. Ask your admin to set it.")

    distance = distance_m(lat, lng, territory.zone_latitude, territory.zone_longitude)
    if distance > territory.zone_radius_m:
        outside = round(distance - territory.zone_radius_m)
        raise ClientException(f"You are {outside} m from your zone. Go inside {territory.name} to check in.")


def check_real_location(user, attendance_type, lat, lng, mock):
    """A check-in from a fake GPS app is refused. A check-out from one still
    goes through, so nobody is stuck checked in, but it is flagged. Either way
    the manager sees an alert. When the company asks for it, an app too old
    to say whether its GPS is fake can't check in at all."""

    from fieldwork.models import FieldSettings

    checking_in = attendance_type == Attendance.Type.CHECK_IN
    if mock:
        source = GpsAlert.Source.CHECK_IN if checking_in else GpsAlert.Source.CHECK_OUT
        record_alert(user, GpsAlert.Kind.FAKE_GPS, source, lat, lng, blocked=checking_in)
        if checking_in:
            raise ClientException(FAKE_GPS_MESSAGE)
    elif mock is None and checking_in and FieldSettings.load().require_gps_check:
        raise ClientException(UPDATE_APP_MESSAGE)


def record_attendance(user, attendance_type, lat, lng, mock=None, accuracy=None):
    """Check-in must be inside the zone. Check-out works anywhere, so nobody
    is stuck checked in, and its location is still kept. You can't check in
    twice in a row, or check out without having checked in."""

    check_real_location(user, attendance_type, lat, lng, mock)
    if attendance_type == Attendance.Type.CHECK_IN:
        check_in_zone(user, lat, lng)

    last_record = Attendance.objects.filter(user=user).order_by("-timestamp").first()

    if attendance_type == Attendance.Type.CHECK_IN:
        if last_record is not None and last_record.type == Attendance.Type.CHECK_IN:
            raise ClientException("You are already checked in.")
    else:
        if last_record is None or last_record.type == Attendance.Type.CHECK_OUT:
            raise ClientException("You are not currently checked in.")

    now = timezone.now()
    # A check-out belongs to the day of the check-in it closes, the same rule
    # as auto_checkout_stale_users, so a shift past midnight stays one block.
    date = last_record.date if attendance_type == Attendance.Type.CHECK_OUT else business_date(now)
    return Attendance.objects.create(
        user=user, date=date, timestamp=now, type=attendance_type, latitude=lat, longitude=lng, mock=mock, accuracy_m=accuracy
    )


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


WORKING = "WORKING"
COMPLETED = "COMPLETED"
ABSENT = "ABSENT"
ON_LEAVE = "ON_LEAVE"


def get_roster(viewer, for_date):
    """One row per person `viewer` supervises, including those with no
    attendance that day - get_daily_overview only knows about people who
    checked in, so it can't show who is absent."""

    from users.selectors import visible_field_staff

    from leave.models import Decision, LeaveRequest

    staff = list(visible_field_staff(viewer).order_by("first_name", "last_name", "id"))
    on_leave = set(
        LeaveRequest.objects.filter(
            status=Decision.APPROVED, start_date__lte=for_date, end_date__gte=for_date
        ).values_list("employee_id", flat=True)
    )

    by_user = defaultdict(list)
    for record in Attendance.objects.filter(
        date=for_date, user_id__in=[person.id for person in staff]
    ).order_by("timestamp"):
        by_user[record.user_id].append(record)

    start, end = business_day_bounds(for_date)
    alerts = dict(
        GpsAlert.objects.filter(user_id__in=[person.id for person in staff], created_at__gte=start, created_at__lt=end)
        .values("user_id")
        .annotate(count=Count("id"))
        .values_list("user_id", "count")
    )

    roster = []
    for person in staff:
        blocks = build_blocks(by_user.get(person.id, []))
        if not blocks:
            status = ON_LEAVE if person.id in on_leave else ABSENT
        elif blocks[-1]["check_out_time"] is None:
            status = WORKING
        else:
            status = COMPLETED

        roster.append(
            {
                "user_id": person.id,
                "user_name": person.get_full_name(),
                "email": person.email,
                "role": person.role,
                "division_id": person.division_id,
                "division_name": person.division.name if person.division else None,
                "district_name": person.district.name if person.district else None,
                "status": status,
                "first_check_in": blocks[0]["check_in_time"] if blocks else None,
                "last_check_out": blocks[-1]["check_out_time"] if blocks else None,
                "total_hours": calculate_total_hours(blocks),
                "sessions": len(blocks),
                "gps_alerts": alerts.get(person.id, 0),
            }
        )
    return roster
