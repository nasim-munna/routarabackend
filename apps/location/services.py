from django.db import connection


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
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT ST_Length(ST_MakeLine(location::geometry ORDER BY created_at)::geography)
            FROM location_locationsnapshot
            WHERE user_id = %s AND created_at::date = %s
            """,
            [user_id, date],
        )
        row = cursor.fetchone()

    meters = row[0] if row and row[0] is not None else 0
    return round(meters / 1000, 2)
