import logging

from celery import shared_task
from django.conf import settings
from firebase_admin import messaging

from .firebase import ensure_initialized

logger = logging.getLogger(__name__)


@shared_task(bind=True, max_retries=3, default_retry_delay=10)
def send_push_notification(self, user_id, title, body, data=None):
    """One task per recipient (fan-out happens at the call site in
    notification/services.py) so a retry never risks re-sending to
    recipients who already succeeded - the legacy code sent inline,
    synchronously, in a loop with no such isolation."""

    if not settings.FIREBASE_CREDENTIALS_PATH:
        return

    ensure_initialized()

    try:
        message = messaging.Message(
            notification=messaging.Notification(title=title, body=body),
            data={str(k): str(v) for k, v in (data or {}).items()},
            topic=f"user_{user_id}",
        )
        messaging.send(message)
    except Exception as exc:
        logger.exception("FCM send failed for user %s", user_id)
        raise self.retry(exc=exc)
