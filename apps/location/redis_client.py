"""
Raw redis-py client for the live-location cache. Django's generic cache
framework (used by `presence`) can't enumerate keys by pattern on the
native RedisCache backend, but the location flush task needs to know
*which* users currently have a live location - so this uses a small
Redis SET as an index alongside per-user keys, via a direct client
rather than Django's cache abstraction.
"""

import redis
import redis.asyncio as aredis
from django.conf import settings

# Same Redis instance/DB index as the Celery broker (index 1) would work too,
# but a dedicated index keeps this app's keys visually separate in `redis-cli`.
_client = None
_async_client = None


def get_client():
    """Sync client - used by the Celery flush task (runs in a worker
    process, not the ASGI event loop, so a blocking client is fine there)."""
    global _client
    if _client is None:
        _client = redis.from_url(f"{settings.REDIS_URL}/4", decode_responses=True)
    return _client


def get_async_client():
    """Async client - used by the Channels consumer so a Redis round-trip
    never blocks the ASGI event loop."""
    global _async_client
    if _async_client is None:
        _async_client = aredis.from_url(f"{settings.REDIS_URL}/4", decode_responses=True)
    return _async_client


LIVE_INDEX_KEY = f"{settings.REDIS_PREFIX}location:live:index"


def live_location_key(user_id):
    return f"{settings.REDIS_PREFIX}location:live:{user_id}"


def live_alert_key(user_id, kind):
    """Set for a few minutes after a live GPS alert, so the next ones wait."""
    return f"{settings.REDIS_PREFIX}location:alert:{kind}:{user_id}"
