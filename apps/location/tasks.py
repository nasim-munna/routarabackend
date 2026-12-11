import json
import logging
import time
from collections import defaultdict

from celery import shared_task
from django.conf import settings
from django.contrib.gis.geos import Point

from fieldwork.models import FieldSettings
from tenancy.context import all_companies, use_company
from users.models import User

from .models import LocationSnapshot
from .redis_client import LIVE_INDEX_KEY, get_client, live_location_key

logger = logging.getLogger(__name__)

LAST_FLUSH_KEY = f"{settings.REDIS_PREFIX}location:last_flush"

# The minute-by-minute check never lands exactly on time.
BEAT_TOLERANCE_SECONDS = 5


def last_flush_key(company_id):
    return f"{LAST_FLUSH_KEY}:{company_id}"


@shared_task(acks_late=True)
def flush_location_snapshots():
    """Checks every minute, and saves one LocationSnapshot per live rep each
    time their company's chosen interval has passed. A phone that has gone
    quiet for longer than the interval is skipped, so an old position is never
    saved as a new point on the route. Users whose live key has expired, or
    who no longer exist, are dropped from the index."""

    client = get_client()
    now = time.time()
    live_ids = {int(raw) for raw in client.smembers(LIVE_INDEX_KEY)}

    by_company = defaultdict(list)
    with all_companies():
        people = list(User.objects.filter(id__in=live_ids).values_list("id", "company_id"))
    for user_id, company_id in people:
        if company_id:
            by_company[company_id].append(user_id)
    for gone in live_ids - {user_id for ids in by_company.values() for user_id in ids}:
        client.srem(LIVE_INDEX_KEY, gone)

    created = 0
    for company_id, user_ids in by_company.items():
        with use_company(company_id):
            created += _flush_company(client, company_id, user_ids, now)

    logger.info("flush_location_snapshots: persisted %s snapshot(s)", created)
    return created


def _flush_company(client, company_id, user_ids, now):
    interval = FieldSettings.load().snapshot_minutes * 60
    key = last_flush_key(company_id)
    last_flush = client.get(key)
    if last_flush is not None and now - float(last_flush) < interval - BEAT_TOLERANCE_SECONDS:
        return 0
    client.set(key, now)

    created = 0
    for user_id in user_ids:
        raw = client.get(live_location_key(user_id))
        if raw is None:
            client.srem(LIVE_INDEX_KEY, user_id)
            continue

        try:
            data = json.loads(raw)
            if now - data["synced_at"] > interval:
                continue
            LocationSnapshot.objects.create(
                user_id=user_id,
                latitude=data["lat"],
                longitude=data["lng"],
                location=Point(data["lng"], data["lat"]),
                mock=data.get("mock"),
                accuracy_m=data.get("acc"),
            )
            created += 1
        except Exception:
            logger.exception("Failed to flush location snapshot for user %s", user_id)
    return created
