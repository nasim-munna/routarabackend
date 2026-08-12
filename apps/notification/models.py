# No models needed: FCM push uses per-user topic subscriptions
# ("user_{id}"), matching the legacy design - no device-token table to
# maintain. See notification/services.py and notification/tasks.py.
