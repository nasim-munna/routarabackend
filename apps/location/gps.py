"""Catching faked locations.

Two signs, checked in different places:

- The phone itself says the fix came from a fake GPS ("mock location") app.
  App 1.3.0 and later send `mock` with every location. A check-in, visit or
  outlet location from a fake GPS app is refused; a check-out still goes
  through, so nobody is stuck checked in, but it is flagged.
- The rep moved faster than anyone can travel between two live points, which
  is what a fake GPS app that hides itself still gives away.

Every sign is kept as a GpsAlert, so a manager can see who tried and when.
"""

from common.exceptions import ClientException
from common.geo import distance_m

from .models import GpsAlert

FAKE_GPS_MESSAGE = "Fake GPS is on. Turn off the fake location app, then try again."
UPDATE_APP_MESSAGE = "Update the SalesTracker app to check in. This version can't check for fake GPS."

# A jump only counts when it is long and fast enough that GPS drift can't explain it.
JUMP_MIN_M = 1_000
JUMP_MAX_KMH = 150
# A fix less certain than this proves nothing either way.
JUMP_MAX_ACCURACY_M = 500
# One live alert of each kind per rep in this window, so a phone sending a
# fake point every 15 seconds doesn't fill the list.
LIVE_ALERT_GAP_SECONDS = 10 * 60


def parse_mock(value):
    """True or False from app 1.3.0 and later; None from older apps."""
    if isinstance(value, bool):
        return value
    if isinstance(value, str) and value.lower() in ("true", "false"):
        return value.lower() == "true"
    return None


def parse_accuracy(value):
    try:
        accuracy = float(value)
    except (TypeError, ValueError):
        return None
    return round(accuracy, 1) if 0 <= accuracy <= 100_000 else None


def record_alert(user, kind, source, latitude=None, longitude=None, detail="", blocked=False):
    """Keeps the alert and tells the rep's managers on their phones."""
    from notification.services import notify_gps_alert

    alert = GpsAlert.objects.create(
        user=user, kind=kind, source=source, latitude=latitude, longitude=longitude, detail=detail[:200], blocked=blocked
    )
    notify_gps_alert(alert)
    return alert


class FakeLocation(ClientException):
    """Refuses an action whose location came from a fake GPS app. Raised
    inside a transaction that is then rolled back, so the alert is saved by
    whoever catches it (see save_alert)."""

    def __init__(self, user, source, latitude=None, longitude=None):
        super().__init__(FAKE_GPS_MESSAGE)
        self.alert = dict(user=user, source=source, latitude=latitude, longitude=longitude)

    def save_alert(self):
        return record_alert(kind=GpsAlert.Kind.FAKE_GPS, blocked=True, **self.alert)


def refuse_fake(user, source, data):
    """For the offline sync: stops a visit or outlet location that came from a fake GPS app."""
    if parse_mock(data.get("mock")):
        raise FakeLocation(user, source, data.get("latitude"), data.get("longitude"))


def jump_kmh(previous, latitude, longitude, accuracy, seconds):
    """The speed between a rep's last live point and this one, in km/h, when
    it is too fast to be real; otherwise None."""
    if seconds <= 0:
        return None
    if any(value is not None and value > JUMP_MAX_ACCURACY_M for value in (previous.get("acc"), accuracy)):
        return None
    meters = distance_m(previous["lat"], previous["lng"], latitude, longitude)
    if meters < JUMP_MIN_M:
        return None
    kmh = meters / seconds * 3.6
    return round(kmh) if kmh > JUMP_MAX_KMH else None
