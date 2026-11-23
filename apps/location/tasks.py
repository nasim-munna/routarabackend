import json
import logging
import time

from celery import shared_task
from django.conf import settings
from django.contrib.gis.geos import Point

from fieldwork.models import FieldSettings

from .models import LocationSnapshot
from .redis_client import LIVE_INDEX_KEY, get_client, live_location_key

logger = logging.getLogger(__name__)

LAST_FLUSH_KEY = f"{settings.REDIS_PREFIX}location:last_flush"

# The minute-by-minute check never lands exactly on time.
BEAT_TOLERANCE_SECONDS = 5


@shared_task(acks_late=True)
def flush_location_snapshots():
    """Checks every minute, and saves one LocationSnapshot per live rep each
    time the admin's chosen interval has passed. A phone that has gone quiet
    for longer than the interval is skipped, so an old position is never saved
    as a new point on the route. Users whose live key has expired are dropped
    from the index."""

    interval = FieldSettings.load().snapshot_minutes * 60
    client = get_client()
    now = time.time()

    last_flush = client.get(LAST_FLUSH_KEY)
    if last_flush is not None and now - float(last_flush) < interval - BEAT_TOLERANCE_SECONDS:
        return 0
    client.set(LAST_FLUSH_KEY, now)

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
            if now - data["synced_at"] > interval:
                continue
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
