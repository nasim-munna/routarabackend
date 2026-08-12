"""
Base settings shared by all environments.
Environment-specific overrides live in dev.py / prod.py.
"""

import sys
from datetime import timedelta
from pathlib import Path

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
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "whitenoise.middleware.WhiteNoiseMiddleware",
    "corsheaders.middleware.CorsMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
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
        "rest_framework_simplejwt.authentication.JWTAuthentication",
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
SIMPLE_JWT = {
    "ACCESS_TOKEN_LIFETIME": timedelta(hours=int(env("JWT_ACCESS_VALIDITY_HOURS", 12))),
    "REFRESH_TOKEN_LIFETIME": timedelta(days=int(env("JWT_REFRESH_VALIDITY_DAYS", 30))),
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

CHANNEL_LAYERS = {
    "default": {
        "BACKEND": "channels_redis.core.RedisChannelLayer",
        "CONFIG": {
            "hosts": [f"{REDIS_URL}/0"],
        },
    },
}

# General-purpose cache (separate Redis DB index from Channels/Celery).
CACHES = {
    "default": {
        "BACKEND": "django.core.cache.backends.redis.RedisCache",
        "LOCATION": f"{REDIS_URL}/3",
    }
}

# ── Domain-specific settings ──────────────────────────────────────────────
# Geofence radius (meters) used by the attendance app's check-in/check-out
# validation against the user's assigned District center point.
ATTENDANCE_GEOFENCE_RADIUS_M = int(env("ATTENDANCE_GEOFENCE_RADIUS_M", 200))

# How long (seconds) a presence heartbeat is considered "still active" -
# mirrors the legacy PresenceService's 5-minute (300s) staleness window.
PRESENCE_ACTIVE_WINDOW_SECONDS = int(env("PRESENCE_ACTIVE_WINDOW_SECONDS", 300))

# How often (seconds) the location app flushes the live-location cache to
# LocationSnapshot rows - mirrors the legacy 15-minute scheduled job.
LOCATION_SNAPSHOT_FLUSH_INTERVAL_SECONDS = int(
    env("LOCATION_SNAPSHOT_FLUSH_INTERVAL_SECONDS", 900)
)

FIREBASE_CREDENTIALS_PATH = env("FIREBASE_CREDENTIALS_PATH", str(BASE_DIR / "ezma_firebase_service_account.json"))

# ── Celery ────────────────────────────────────────────────────────────────
CELERY_BROKER_URL = f"{REDIS_URL}/1"
CELERY_RESULT_BACKEND = f"{REDIS_URL}/2"
CELERY_RESULT_EXPIRES = timedelta(hours=6)
CELERY_ACCEPT_CONTENT = ["json"]
CELERY_TASK_SERIALIZER = "json"
CELERY_RESULT_SERIALIZER = "json"
CELERY_TIMEZONE = TIME_ZONE
CELERY_BEAT_SCHEDULER = "django_celery_beat.schedulers:DatabaseScheduler"

# Static default schedule (still editable/overridable at runtime via
# django-celery-beat's admin-backed PeriodicTask model, since
# DatabaseScheduler layers on top of this rather than replacing it).
CELERY_BEAT_SCHEDULE = {
    "flush-location-snapshots": {
        "task": "location.tasks.flush_location_snapshots",
        "schedule": LOCATION_SNAPSHOT_FLUSH_INTERVAL_SECONDS,
    },
    "auto-checkout-stale-users": {
        "task": "attendance.tasks.auto_checkout_stale_users",
        "schedule": 60,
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
