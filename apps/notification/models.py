from django.db import models


class DeviceToken(models.Model):
    """A phone that can receive push notifications for one person.

    Pushes go to these tokens, never to an FCM topic: anyone holding the app's
    Firebase settings can subscribe to any topic, but only the phone itself
    knows its token. A token moves to whoever signed in on that phone last.
    """

    user = models.ForeignKey("users.User", on_delete=models.CASCADE, related_name="device_tokens")
    token = models.CharField(max_length=255, unique=True)
    platform = models.CharField(max_length=20, default="android")
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=["user"])]

    def __str__(self):
        return f"{self.user_id} {self.platform} {self.token[:12]}…"
