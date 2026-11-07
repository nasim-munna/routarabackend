"""
Redis-backed presence tracking (via Django's cache framework, pointed at a
dedicated Redis DB index in settings.CACHES). Mirrors the legacy
PresenceService's heartbeat-timestamp behavior, but survives multi-worker/
multi-process deployment since it isn't an in-process dict.
"""

import time
from datetime import datetime, timezone

from django.conf import settings
from django.core.cache import cache

_KEY_PREFIX = "presence:"

# Cheap hygiene bound, not a real expiry - the point is this key must
# survive well past PRESENCE_ACTIVE_WINDOW_SECONDS so get_last_active_at()
# still has something to report right when it's needed most (e.g. deciding
# an auto-checkout timestamp for someone who's gone stale).
_TIMESTAMP_TTL_SECONDS = 60 * 60 * 24 * 30


def _key(user_id):
    return f"{_KEY_PREFIX}{user_id}"


def record_heartbeat(user_id):
    """Called whenever a heartbeat is received (Channels consumer, Phase 3)."""
    cache.set(_key(user_id), time.time(), timeout=_TIMESTAMP_TTL_SECONDS)


def is_user_active(user_id):
    """Active means a heartbeat within the window, checked at read time -
    the stored timestamp itself lives far longer than the window (see
    _TIMESTAMP_TTL_SECONDS) so it doesn't just vanish the moment someone
    goes stale."""

    ts = cache.get(_key(user_id))
    return ts is not None and (time.time() - ts) <= settings.PRESENCE_ACTIVE_WINDOW_SECONDS


def get_last_active_at(user_id):
    ts = cache.get(_key(user_id))
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc)


def clear_presence(user_id):
    cache.delete(_key(user_id))


ONLINE = "ONLINE"
IDLE = "IDLE"
OFFLINE = "OFFLINE"


def get_last_seen_map(user_ids):
    """{user_id: unix timestamp} in one cache round trip, for list views.
    Users with no recorded heartbeat are simply missing from the result."""

    user_ids = list(user_ids)
    found = cache.get_many([_key(user_id) for user_id in user_ids])
    return {user_id: found[_key(user_id)] for user_id in user_ids if _key(user_id) in found}


def presence_status(last_seen_ts, now=None):
    """ONLINE within the active window, IDLE up to the idle window, else
    OFFLINE (which includes never having sent a heartbeat)."""

    if last_seen_ts is None:
        return OFFLINE
    age = (now if now is not None else time.time()) - last_seen_ts
    if age <= settings.PRESENCE_ACTIVE_WINDOW_SECONDS:
        return ONLINE
    if age <= settings.PRESENCE_IDLE_WINDOW_SECONDS:
        return IDLE
    return OFFLINE


def timestamp_to_datetime(ts):
    return None if ts is None else datetime.fromtimestamp(ts, tz=timezone.utc)
