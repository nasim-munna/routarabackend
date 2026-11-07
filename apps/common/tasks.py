import logging

from celery import shared_task
from django.core.management import call_command

logger = logging.getLogger(__name__)


@shared_task(acks_late=True)
def flush_expired_jwt_tokens():
    """Nightly sweep of simplejwt's OutstandingToken/BlacklistedToken tables.

    ROTATE_REFRESH_TOKENS + BLACKLIST_AFTER_ROTATION means every single
    refresh leaves two rows behind, and nothing deletes them on its own -
    with a year-long REFRESH_TOKEN_LIFETIME and a few hundred users
    refreshing a couple of times a day, that is hundreds of thousands of
    dead rows a year. simplejwt ships a management command for exactly this;
    it only removes tokens whose lifetime has already fully elapsed, so no
    still-valid session is ever affected.
    """

    call_command("flushexpiredtokens")
    logger.info("flush_expired_jwt_tokens: flushed expired refresh tokens")
