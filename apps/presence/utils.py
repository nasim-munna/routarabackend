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
