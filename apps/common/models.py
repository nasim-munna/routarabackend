from django.db import models


class TimeStampedModel(models.Model):
    """Abstract base adding created_at/updated_at, matching the timestamp
    convention used on every table in the legacy schema."""

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True
