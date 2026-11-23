"""Plain-text emails. Which service sends them is set by the EMAIL_* settings
in .env; without them, emails are written to the log instead of sent."""

import logging

from django.conf import settings
from django.core.mail import send_mail
from django.db import transaction

logger = logging.getLogger(__name__)


def send(to, subject, text):
    """Sends after the current database transaction commits, so nobody is told
    about an account that was then rolled back. A sending failure is logged and
    never breaks the request."""

    def deliver():
        try:
            send_mail(subject, text, settings.DEFAULT_FROM_EMAIL, [to], fail_silently=False)
        except Exception:
            logger.exception("Could not send %r to %s", subject, to)

    transaction.on_commit(deliver)


def panel_link(path):
    return settings.PANEL_URL.rstrip("/") + path


def company_address():
    """What reps type as the company address in the mobile app."""
    from urllib.parse import urlparse

    return urlparse(settings.PANEL_URL).netloc
