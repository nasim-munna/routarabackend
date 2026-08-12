import logging

from celery import shared_task
from django.db.models import Max
from django.utils import timezone

from presence.utils import get_last_active_at, is_user_active

from .models import Attendance

logger = logging.getLogger(__name__)


@shared_task(acks_late=True)
def auto_checkout_stale_users():
    """Runs every 60s (see Celery beat schedule in settings). A dead
    connection means no more heartbeats or location snapshots can possibly
    arrive, so leaving a user "checked in" indefinitely would silently
    inflate their active-hours report with time they were never actually
    reachable for. Finds everyone whose latest attendance event is an open
    CHECK_IN and closes it out the moment their presence goes stale (no
    heartbeat within PRESENCE_ACTIVE_WINDOW_SECONDS), timestamped at their
    real last-heartbeat time rather than "now" so the report reflects when
    they actually went quiet, not when this sweep happened to run.

    Bypasses attendance.services.record_attendance() on purpose - that
    validates geofence using live lat/lng, which an automatic sweep with
    no current location doesn't have.
    """

    latest_ids = (
        Attendance.objects.values("user_id")
        .annotate(latest_id=Max("id"))
        .values_list("latest_id", flat=True)
    )
    open_records = Attendance.objects.filter(id__in=latest_ids, type=Attendance.Type.CHECK_IN).select_related("user")

    checked_out = 0
    for record in open_records:
        user = record.user
        if is_user_active(user.id):
            continue

        checkout_time = get_last_active_at(user.id) or timezone.now()
        # Dated to match the CHECK_IN it's closing (not the checkout
        # moment's own calendar date) - get_user_daily() looks up a day's
        # events by this date column, so an overnight-stale session (check
        # in at 11pm, goes quiet, auto-checkout lands after midnight) would
        # otherwise leave the check-in's day still showing "open forever"
        # while stranding an orphan checkout with no pair on the next day.
        Attendance.objects.create(
            user=user, date=record.date, timestamp=checkout_time, type=Attendance.Type.CHECK_OUT
        )
        checked_out += 1

    logger.info("auto_checkout_stale_users: checked out %s stale user(s)", checked_out)
    return checked_out
