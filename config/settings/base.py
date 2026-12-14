"""
Base settings shared by all environments.
Environment-specific overrides live in dev.py / prod.py.
"""

import sys
from datetime import timedelta
from pathlib import Path

from celery.schedules import crontab
from dotenv import load_dotenv
import os

BASE_DIR = Path(__file__).resolve().parent.parent.parent

load_dotenv(BASE_DIR / ".env")

# Apps live under apps/<name> but are imported as top-level packages (e.g. "users.models"),
# matching the apps/ layout requested for this project.
sys.path.insert(0, str(BASE_DIR / "apps"))


def env(key, default=None):
    return os.environ.get(key, default)


def env_bool(key, default=False):
    value = os.environ.get(key)
    if value is None:
        return default
    return value.strip().lower() in ("1", "true", "yes", "on")


SECRET_KEY = env("DJANGO_SECRET_KEY", "insecure-dev-key-change-me")

INSTALLED_APPS = [
    "django.contrib.admin",
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.messages",
    "django.contrib.staticfiles",
    "django.contrib.gis",

    # Third-party
    "rest_framework",
    "rest_framework_simplejwt.token_blacklist",
    "drf_spectacular",
    "corsheaders",
    "django_filters",
    "channels",
    "django_celery_beat",

    # Local apps
    "common",
    "tenancy",
    "users",
    "company",
    "attendance",
    "location",
    "presence",
    "conversation",
    "notification",
    "reports",
    "payroll",
    "leave",
    "shifts",
    "holidays",
    "audit",
    "territory",
    "trade",
    "catalog",
    "planning",
    "fieldwork",
    "distribution",
    "expenses",
    "billing",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "tenancy.middleware.CompanyMiddleware",
    "django.contrib.messages.middleware.MessageMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.debug",
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
                "django.contrib.messages.context_processors.messages",
            ],
        },
    },
]

WSGI_APPLICATION = "config.wsgi.application"
ASGI_APPLICATION = "config.asgi.application"

# ── Database ──────────────────────────────────────────────────────────────
# PostGIS-backed Postgres. Same physical database as the legacy Spring Boot
# app during the migration/cutover window (see Phase 9 of the rewrite plan).
DATABASES = {
    "default": {
        "ENGINE": "django.contrib.gis.db.backends.postgis",
        "NAME": env("DB_NAME", "tracking_database"),
        "USER": env("DB_USERNAME", "tracking_db_user"),
        "PASSWORD": env("DB_PASSWORD", ""),
        "HOST": env("DB_HOST", "localhost"),
        "PORT": env("DB_PORT", "5432"),
    }
}

# Read-only connection to the OLD legacy Spring Boot app's own database
# (still live today, running independently on the same VPS) - used only by
# `common.management.commands.import_legacy_employees` to pull real
# employee accounts across one time. Not used anywhere else in the app.
if env("LEGACY_DB_NAME"):
    DATABASES["legacy"] = {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("LEGACY_DB_NAME"),
        "USER": env("LEGACY_DB_USERNAME"),
        "PASSWORD": env("LEGACY_DB_PASSWORD", ""),
        "HOST": env("LEGACY_DB_HOST", "localhost"),
        "PORT": env("LEGACY_DB_PORT", "5432"),
    }

DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

AUTH_USER_MODEL = "users.User"

# Django's admin site at /admin/. Off on servers unless switched on.
DJANGO_ADMIN_ENABLED = env_bool("DJANGO_ADMIN_ENABLED", False)

# Email alone isn't unique: one person can work for several companies.
AUTHENTICATION_BACKENDS = ["users.backends.EmailBackend"]
# Django warns that the email isn't unique; that backend is built for it.
SILENCED_SYSTEM_CHECKS = ["auth.W004"]

# The legacy Spring app hashed passwords with Spring Security's
# BCryptPasswordEncoder - raw bcrypt, no SHA256 pre-hash. Django's default
# hasher (PBKDF2, first in this list) is used for all NEW/changed
# passwords, but BCryptPasswordHasher (NOT BCryptSHA256PasswordHasher,
# which pre-hashes differently and would NOT verify Spring's hashes) stays
# in the list so migrated users' existing passwords keep working after
# Phase 9's data migration prefixes them with "bcrypt$" - see
# common/management/commands/migrate_legacy_data.py.
PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
    "django.contrib.auth.hashers.BCryptPasswordHasher",
]

AUTH_PASSWORD_VALIDATORS = [
    {"NAME": "django.contrib.auth.password_validation.UserAttributeSimilarityValidator"},
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": int(env("PASSWORD_LENGTH_MINIMUM", 8))},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]
# Mirrors the old app's configurable min/max password length (see AppConstants).
PASSWORD_LENGTH_MINIMUM = int(env("PASSWORD_LENGTH_MINIMUM", 8))
PASSWORD_LENGTH_MAXIMUM = int(env("PASSWORD_LENGTH_MAXIMUM", 20))

LANGUAGE_CODE = "en-us"
# The legacy app stamped all timestamps in UTC (DateUtil.currentUTCZonedDateTime) - keep parity.
TIME_ZONE = "UTC"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
MEDIA_URL = "media/"
MEDIA_ROOT = BASE_DIR / "media"

# Whitenoise serves collected static files (admin CSS/JS, drf-spectacular's
# Swagger UI assets, etc.) directly from the Django app - works the same
# whether Apache, Nginx, or nothing is in front, so `collectstatic` +
# gunicorn alone is enough without any web-server-side static config.
STORAGES = {
    "default": {
        "BACKEND": "django.core.files.storage.FileSystemStorage",
    },
    "staticfiles": {
        "BACKEND": "whitenoise.storage.CompressedManifestStaticFilesStorage",
    },
}

# ── DRF ───────────────────────────────────────────────────────────────────
REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": (
        "common.authentication.CompanyJWTAuthentication",
    ),
    "DEFAULT_PERMISSION_CLASSES": (
        "rest_framework.permissions.IsAuthenticated",
        "common.permissions.IsNotDeleted",
    ),
    "DEFAULT_PAGINATION_CLASS": "common.pagination.StandardPageNumberPagination",
    "PAGE_SIZE": 20,
    "DEFAULT_FILTER_BACKENDS": ("django_filters.rest_framework.DjangoFilterBackend",),
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "EXCEPTION_HANDLER": "common.exceptions.custom_exception_handler",
    # Behind the server's proxy every visitor shares one address, so these are
    # overall limits; password emails are also limited per email address.
    "DEFAULT_THROTTLE_RATES": {
        "signup": "60/hour",
        "signup_code_per_address": "6/hour",
        "password_email": "120/hour",
        "password_email_per_address": "5/hour",
        "login": "1200/hour",
        "login_per_address": "15/hour",
    },
    # Wire format is camelCase (matches the existing/updated Kotlin app's
    # data classes) even though every serializer/service internally uses
    # Python's snake_case convention - these renderer/parser classes
    # transparently convert both directions at the HTTP boundary.
    "DEFAULT_RENDERER_CLASSES": (
        "djangorestframework_camel_case.render.CamelCaseJSONRenderer",
        "rest_framework.renderers.BrowsableAPIRenderer",
    ),
    "DEFAULT_PARSER_CLASSES": (
        "djangorestframework_camel_case.parser.CamelCaseJSONParser",
        "djangorestframework_camel_case.parser.CamelCaseFormParser",
        "djangorestframework_camel_case.parser.CamelCaseMultiPartParser",
    ),
}

SPECTACULAR_SETTINGS = {
    "TITLE": "PeopleTracker API",
    "DESCRIPTION": "Employee location tracking, attendance, and chat backend.",
    "VERSION": "1.0.0",
}

# ── Auth / JWT ────────────────────────────────────────────────────────────
# NOTE: the legacy Spring app only had a single long-lived access token with no
# refresh/blacklist mechanism. We use standard rotating refresh tokens here -
# a deliberate improvement, not a straight port (see recovered-source notes).
#
# The refresh window is deliberately long (a year by default). Because
# ROTATE_REFRESH_TOKENS hands back a brand-new refresh token on every use,
# anyone who opens the app at all keeps sliding the window forward, so in
# practice they stay signed in indefinitely - the app only ever asks for a
# password again after a full year of not being opened. Shortening this is
# what made the app appear to sign people out on its own.
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(hours=int(env("JWT_ACCESS_VALIDITY_HOURS", 12))),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=int(env("JWT_REFRESH_VALIDITY_DAYS", 365))),
    "ROTATE_REFRESH_TOKENS": True,
    "BLACKLIST_AFTER_ROTATION": True,
    "UPDATE_LAST_LOGIN": True,
    "ALGORITHM": "HS256",
    "SIGNING_KEY": env("JWT_ACCESS_SECRET", SECRET_KEY),
    "USER_ID_FIELD": "id",
    "USER_ID_CLAIM": "user_id",
    "AUTH_TOKEN_CLASSES": ("rest_framework_simplejwt.tokens.AccessToken",),
    "TOKEN_OBTAIN_SERIALIZER": "users.serializers.PeopleTrackerTokenObtainPairSerializer",
}

# ── CORS ──────────────────────────────────────────────────────────────────
CORS_ALLOW_ALL_ORIGINS = env_bool("CORS_ALLOW_ALL_ORIGINS", True)

# ── Channels / Redis ──────────────────────────────────────────────────────
REDIS_URL = env("REDIS_URL", "redis://localhost:6379")

# Several client copies can share one Redis. Each sets its own prefix, such as
# "acme:", so their live positions, sockets and background jobs stay apart.
REDIS_PREFIX = env("REDIS_PREFIX", "")

CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        "CONFIG": {
            "hosts": [f"{REDIS_URL}/0"],
            "prefix": f"{REDIS_PREFIX}asgi",
        },
    },
}

# General-purpose cache (separate Redis DB index from Channels/Celery).
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": f"{REDIS_URL}/3",
        "KEY_PREFIX": REDIS_PREFIX,
    }
}

# ── Domain-specific settings ──────────────────────────────────────────────
# How long (seconds) a presence heartbeat is considered "still active" -
# mirrors the legacy PresenceService's 5-minute (300s) staleness window.
PRESENCE_ACTIVE_WINDOW_SECONDS = int(env("PRESENCE_ACTIVE_WINDOW_SECONDS", 300))

# After the active window, how long someone still counts as IDLE before
# they're reported OFFLINE.
PRESENCE_IDLE_WINDOW_SECONDS = int(env("PRESENCE_IDLE_WINDOW_SECONDS", 3600))

# Calendar days and working hours follow this zone (see common/dates.py).
# Timestamps stay UTC: the Kotlin app reads them as UTC and ignores offsets,
# so don't "fix" this by changing TIME_ZONE.
BUSINESS_TIME_ZONE = env("BUSINESS_TIME_ZONE", "Asia/Dhaka")

VISIT_PHOTO_MAX_BYTES = int(env("VISIT_PHOTO_MAX_BYTES", 5 * 1024 * 1024))

# How long a position counts as live after the phone's last update. How often
# positions are saved to history is an admin setting (fieldwork.FieldSettings).
LIVE_LOCATION_TTL_SECONDS = int(env("LIVE_LOCATION_TTL_SECONDS", 900))

FIREBASE_CREDENTIALS_PATH = env("FIREBASE_CREDENTIALS_PATH", "")

# ── Email ─────────────────────────────────────────────────────────────────
# Any SMTP service works (Brevo, Amazon SES, Gmail...). Without EMAIL_HOST,
# emails are printed to the log instead of sent.
EMAIL_HOST = env("EMAIL_HOST", "")
EMAIL_BACKEND = (
    "django.core.mail.backends.smtp.EmailBackend" if EMAIL_HOST else "django.core.mail.backends.console.EmailBackend"
)
EMAIL_PORT = int(env("EMAIL_PORT", 587))
EMAIL_HOST_USER = env("EMAIL_HOST_USER", "")
EMAIL_HOST_PASSWORD = env("EMAIL_HOST_PASSWORD", "")
EMAIL_USE_TLS = env_bool("EMAIL_USE_TLS", True)
EMAIL_TIMEOUT = 10
DEFAULT_FROM_EMAIL = env("DEFAULT_FROM_EMAIL", "Metaboxsoft SalesTracker <no-reply@localhost>")

# Taka per field user per month, by plan. The owner console can set a
# different price for any one company.
# Renewal invoices are issued this many days before the paid period ends.
RENEW_DAYS_BEFORE = 7
# A company that has stopped (trial over, paused, cancelled) keeps its data
# this long, and its admins are emailed this many days before it's deleted.
DATA_RETENTION_DAYS = int(env("DATA_RETENTION_DAYS", "90"))
DELETION_NOTICE_DAYS = (30, 7, 1)
# Days a company has to pay an invoice, and the days after the due date when
# reminders go out. After the last reminder the company is paused.
INVOICE_DUE_DAYS = 7
INVOICE_REMINDER_DAYS = (1, 5, 10)

# SSLCommerz (cards, bKash, Nagad, banks). Without a store id, companies pay
# by bank or cash and the owner records it. SANDBOX=true uses the test site.
SSLCOMMERZ_STORE_ID = env("SSLCOMMERZ_STORE_ID", "")
SSLCOMMERZ_STORE_PASSWORD = env("SSLCOMMERZ_STORE_PASSWORD", "")
SSLCOMMERZ_SANDBOX = env_bool("SSLCOMMERZ_SANDBOX", True)

# Who invoices come from, printed at the top of each one.
BILLING_SELLER = {
    "name": env("BILLING_SELLER_NAME", "Metaboxsoft Technologies"),
    "details": env("BILLING_SELLER_DETAILS", ""),
}

# Where the web panel is, for links in emails.
PANEL_URL = env("PANEL_URL", "http://localhost:3000")

# Links in password and invitation emails work for this long.
PASSWORD_RESET_TIMEOUT = 60 * 60 * 24 * 3

# ── Celery ────────────────────────────────────────────────────────────────
CELERY_BROKER_URL = f"{REDIS_URL}/1"
CELERY_RESULT_BACKEND = f"{REDIS_URL}/2"
CELERY_RESULT_EXPIRES = timedelta(hours=6)
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = TIME_ZONE
CELERY_BEAT_SCHEDULER = "django_celery_beat.schedulers:DatabaseScheduler"
if REDIS_PREFIX:
    CELERY_BROKER_TRANSPORT_OPTIONS = {"global_keyprefix": REDIS_PREFIX}
    CELERY_RESULT_BACKEND_TRANSPORT_OPTIONS = {"global_keyprefix": REDIS_PREFIX}
    CELERY_TASK_DEFAULT_QUEUE = f"{REDIS_PREFIX}celery"

# Static default schedule (still editable/overridable at runtime via
# django-celery-beat's admin-backed PeriodicTask model, since
# DatabaseScheduler layers on top of this rather than replacing it).
CELERY_BEAT_SCHEDULE = {
    "flush-location-snapshots": {
        "task": "location.tasks.flush_location_snapshots",
        "schedule": 60,  # the task itself follows the admin's snapshot interval
    },
    "checkin-reminders": {
        "task": "notification.tasks.checkin_reminders",
        "schedule": 300,
    },
    "auto-checkout-stale-users": {
        "task": "attendance.tasks.auto_checkout_stale_users",
        "schedule": 60,
    },
    # Every rotated refresh token leaves a row behind in the blacklist
    # tables, and with a year-long refresh window nothing expires them on
    # its own - a nightly sweep keeps those two tables from growing without
    # bound as users refresh a couple of times a day each.
    # 03:00 UTC is 09:00 in Dhaka, so emails arrive in the working day.
    "daily-billing": {
        "task": "billing.tasks.daily_billing",
        "schedule": crontab(hour=3, minute=0),
    },
    "flush-expired-jwt-tokens": {
        "task": "common.tasks.flush_expired_jwt_tokens",
        "schedule": crontab(hour=3, minute=17),
    },
}

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "handlers": {
        "console": {"class": "logging.StreamHandler"},
    },
    "root": {
        "handlers": ["console"],
        "level": env("DJANGO_LOG_LEVEL", "INFO"),
    },
}
