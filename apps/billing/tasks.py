import logging

from celery import shared_task

from .services import run_billing

logger = logging.getLogger(__name__)


@shared_task(acks_late=True)
def daily_billing():
    """Issues the day's invoices, sends reminders and pauses long-overdue companies."""
    run_billing()
    logger.info("daily_billing: done")
