import json

from django.db import connection

from common.dates import business_day_bounds


def get_daily_distance_km(user_id, date):
    """Total distance traveled on `date`, computed by PostGIS from the
    day's ordered LocationSnapshot points: ST_Length(ST_MakeLine(...)::geography).
    `location` is stored as `geography`, but ST_MakeLine only has geometry
    overloads - cast to ::geometry going in, then the result back to
    ::geography going out, so ST_Length measures meters on the sphere
    rather than raw degrees (same reasoning as the geofence check in
    attendance/services.py) without erroring on the aggregate itself.

    Raw SQL because Django's ORM has no clean built-in for "length of an
    ordered-by-time line built from a queryset's points."
    """
    start, end = business_day_bounds(date)

    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT ST_Length(ST_MakeLine(location::geometry ORDER BY created_at)::geography)
            FROM location_locationsnapshot
            WHERE user_id = %s AND created_at >= %s AND created_at < %s
            """,
            [user_id, start, end],
        )
        row = cursor.fetchone()

    meters = row[0] if row and row[0] is not None else 0
    return round(meters / 1000, 2)


def get_live_positions(viewer):
    """Where everyone `viewer` supervises is right now, for the map's first
    paint (the /ws/tracking/ socket only delivers changes after that).

    Redis holds the live position for anyone who pinged within the flush
    window; everyone else falls back to their latest stored snapshot with
    is_live=False, so a stale point is never presented as a current one.
    People with no location at all are left out."""

    from presence.utils import get_last_seen_map, presence_status, timestamp_to_datetime
    from users.selectors import visible_field_staff

    from .models import LocationSnapshot
    from .redis_client import get_client, live_location_key

    staff = list(visible_field_staff(viewer))
    if not staff:
        return []

    ids = [person.id for person in staff]
    raw_values = get_client().mget([live_location_key(user_id) for user_id in ids])
    live = {user_id: json.loads(raw) for user_id, raw in zip(ids, raw_values) if raw}

    missing = [user_id for user_id in ids if user_id not in live]
    stored = {
        snapshot.user_id: snapshot
        for snapshot in LocationSnapshot.objects.filter(user_id__in=missing)
        .order_by("user_id", "-created_at", "-id")
        .distinct("user_id")
    }

    last_seen = get_last_seen_map(ids)

    positions = []
    for person in staff:
        if person.id in live:
            point = live[person.id]
            latitude, longitude = point["lat"], point["lng"]
            sync_time = int(point["synced_at"] * 1000)
            mock = bool(point.get("mock"))
        elif person.id in stored:
            snapshot = stored[person.id]
            latitude, longitude = snapshot.latitude, snapshot.longitude
            sync_time = int(snapshot.created_at.timestamp() * 1000)
            mock = bool(snapshot.mock)
        else:
            continue

        positions.append(
            {
                "user_id": person.id,
                "name": person.get_full_name(),
                "email": person.email,
                "phone": person.phone,
                "role": person.role,
                "division_id": person.division_id,
                "division_name": person.division.name if person.division else None,
                "district_id": person.district_id,
                "district_name": person.district.name if person.district else None,
                "latitude": latitude,
                "longitude": longitude,
                "sync_time": sync_time,
                "is_live": person.id in live,
                "mock": mock,
                "status": presence_status(last_seen.get(person.id)),
                "last_active_at": timestamp_to_datetime(last_seen.get(person.id)),
            }
        )
    return positions
