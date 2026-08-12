import json
import logging

from celery import shared_task
from django.contrib.gis.geos import Point

from .models import LocationSnapshot
from .redis_client import LIVE_INDEX_KEY, get_client, live_location_key

logger = logging.getLogger(__name__)


@shared_task(acks_late=True)
def flush_location_snapshots():
    """Runs every LOCATION_SNAPSHOT_FLUSH_INTERVAL_SECONDS (default 15 min,
    see Celery beat schedule in settings). For every user with a live
    location in Redis, persists one LocationSnapshot row - mirroring the
    legacy syncLocationCache scheduled job's cadence and effect. Users
    whose live-location key has already expired are dropped from the
    index (self-cleaning, no separate staleness check needed since the
    key's TTL already enforces the same 15-minute staleness window the
    legacy in-memory cache used).
    """

    client = get_client()
    user_ids = client.smembers(LIVE_INDEX_KEY)

    created = 0
    for raw_user_id in user_ids:
        key = live_location_key(raw_user_id)
        raw = client.get(key)

        if raw is None:
            client.srem(LIVE_INDEX_KEY, raw_user_id)
            continue

        try:
            data = json.loads(raw)
            LocationSnapshot.objects.create(
                user_id=int(raw_user_id),
                latitude=data["lat"],
                longitude=data["lng"],
                location=Point(data["lng"], data["lat"]),
            )
            created += 1
        except Exception:
            logger.exception("Failed to flush location snapshot for user %s", raw_user_id)

    logger.info("flush_location_snapshots: persisted %s snapshot(s)", created)
    return created
