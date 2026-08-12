"""
Firebase Admin SDK bootstrap. init() is idempotent (guarded by
firebase_admin.get_app() raising if uninitialized) so it's safe to call at
the top of every task - each Celery worker process initializes it once,
lazily, on first use rather than at import/module-load time.
"""

import logging

import firebase_admin
from django.conf import settings
from firebase_admin import credentials

logger = logging.getLogger(__name__)


def ensure_initialized():
    try:
        firebase_admin.get_app()
    except ValueError:
        cred = credentials.Certificate(settings.FIREBASE_CREDENTIALS_PATH)
        firebase_admin.initialize_app(cred)
        logger.info("Firebase Admin SDK initialized.")
