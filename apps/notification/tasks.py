import logging

from celery import shared_task
from django.conf import settings

logger = logging.getLogger(__name__)

# FCM's answers that mean the token will never work again.
DEAD_TOKEN_ERRORS = ("UnregisteredError", "SenderIdMismatchError")


@shared_task(bind=True, max_retries=3, default_retry_delay=10)
def send_push_notification(self, user_id, data):
    """Sends one notification to every phone of one person. One task per
    person, so a retry never re-sends to people who already got it.

    The message is data only: the app builds the notification itself, in the
    rep's own language, from the English text and keys in `data`.
    """

    if not settings.FIREBASE_CREDENTIALS_PATH:
        return 0

    from firebase_admin import messaging

    from .firebase import ensure_initialized
    from .models import DeviceToken

    tokens = list(DeviceToken.objects.filter(user_id=user_id).values_list("token", flat=True))
    if not tokens:
        return 0

    ensure_initialized()
    message = messaging.MulticastMessage(
        tokens=tokens,
        data={str(key): str(value) for key, value in data.items()},
        android=messaging.AndroidConfig(priority="high", ttl=24 * 3600),
    )
    try:
        result = messaging.send_each_for_multicast(message)
    except Exception as exc:
        logger.exception("FCM send failed for user %s", user_id)
        raise self.retry(exc=exc)

    dead = [
        token
        for token, response in zip(tokens, result.responses)
        if not response.success and type(response.exception).__name__ in DEAD_TOKEN_ERRORS
    ]
    if dead:
        DeviceToken.objects.filter(token__in=dead).delete()
    return result.success_count


@shared_task(acks_late=True)
def checkin_reminders():
    """Every five minutes: reminds reps who haven't checked in (see services)."""
    from .services import send_checkin_reminders

    return send_checkin_reminders()
