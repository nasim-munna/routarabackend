"""
Which calendar day something belongs to.

Timestamps stay UTC everywhere, on purpose: the Kotlin app parses them as UTC
and ignores any offset, so changing TIME_ZONE would shift every time it shows.
Days, though, are what people experience, so they follow
settings.BUSINESS_TIME_ZONE. Anything deciding "which date is this?" goes
through here rather than timezone.localdate() or datetime.date().
"""

from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.utils import timezone


def business_tz():
    return ZoneInfo(settings.BUSINESS_TIME_ZONE)


def business_date(moment=None):
    """The business-day date of `moment` (default: now)."""
    return (moment or timezone.now()).astimezone(business_tz()).date()


def business_day_bounds(day):
    """[start, end) of `day` as aware datetimes, for range filters that can
    use the (user, created_at) index."""
    start = datetime.combine(day, time.min, tzinfo=business_tz())
    return start, start + timedelta(days=1)
