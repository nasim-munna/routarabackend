"""Fake GPS: refused where it would let a rep cheat, flagged everywhere, and
listed for the rep's own managers only."""

import asyncio
import json
import time

import fakeredis
import pytest

from attendance.models import Attendance
from fieldwork.models import FieldSettings, Visit
from fieldwork.tests.test_field_api import NEARBY, SHOP, World, client_for, data, sync
from location import gps
from location.consumers import TrackingConsumer
from location.models import GpsAlert
from trade.models import Outlet

pytestmark = pytest.mark.django_db


@pytest.fixture
def world():
    world = World()
    world.home.zone_latitude, world.home.zone_longitude, world.home.zone_radius_m = SHOP[0], SHOP[1], 1000
    world.home.save()
    return world


def check(user, kind, **extra):
    point = {"lat": NEARBY[0], "lng": NEARBY[1], **extra}
    return client_for(user).post(f"/api/v1/attendance/{kind}", point, format="json")


def message(response):
    return json.loads(response.content)["message"]


def test_fake_gps_check_in_is_refused_and_flagged(world):
    response = check(world.rep, "check-in", mock=True, accuracy=5)

    assert response.status_code == 400
    assert message(response) == gps.FAKE_GPS_MESSAGE
    assert not Attendance.objects.exists()
    alert = GpsAlert.objects.get()
    assert (alert.user, alert.kind, alert.source, alert.blocked) == (world.rep, "FAKE_GPS", "CHECK_IN", True)


def test_real_check_in_keeps_the_gps_details(world):
    assert check(world.rep, "check-in", mock=False, accuracy=8.5).status_code == 200

    record = Attendance.objects.get()
    assert (record.mock, record.accuracy_m) == (False, 8.5)
    assert not GpsAlert.objects.exists()


def test_fake_gps_check_out_goes_through_but_is_flagged(world):
    check(world.rep, "check-in", mock=False)

    assert check(world.rep, "check-out", mock=True).status_code == 200
    assert Attendance.objects.get(type="CHECK_OUT").mock is True
    alert = GpsAlert.objects.get()
    assert (alert.source, alert.blocked) == ("CHECK_OUT", False)


def test_old_app_checks_in_until_the_company_asks_for_the_check(world):
    assert check(world.rep, "check-in").status_code == 200
    assert Attendance.objects.get().mock is None
    check(world.rep, "check-out")

    FieldSettings.objects.update(require_gps_check=True)

    refused = check(world.rep, "check-in")
    assert refused.status_code == 400 and message(refused) == gps.UPDATE_APP_MESSAGE
    assert check(world.rep, "check-in", mock=False).status_code == 200


def test_admin_turns_the_check_on(world):
    client = client_for(world.admin)
    saved = data(client.patch("/api/v1/field-settings", {"requireGpsCheck": True}, format="json"))

    assert saved["requireGpsCheck"] is True
    assert FieldSettings.load().require_gps_check is True


def test_fake_gps_visit_is_refused_and_its_order_with_it(world):
    visit = world.visit(mock=True)
    order = world.order(visitClientId=visit["clientId"])

    result = sync(world.rep, visits=[visit], orders=[order])

    assert result["visits"][0]["ok"] is False
    assert result["visits"][0]["error"] == gps.FAKE_GPS_MESSAGE
    assert result["orders"][0]["ok"] is False
    assert not Visit.objects.exists()
    # The visit was rolled back, but the alert stays.
    alert = GpsAlert.objects.get()
    assert (alert.source, alert.blocked, alert.latitude) == ("VISIT", True, NEARBY[0])


def test_real_visit_keeps_the_gps_details(world):
    result = sync(world.rep, visits=[world.visit(mock=False, accuracy=12)])

    assert result["visits"][0]["ok"] is True
    visit = Visit.objects.get()
    assert (visit.mock, visit.accuracy_m) == (False, 12)


def test_fake_gps_cannot_place_a_new_outlet(world):
    outlet = {"clientId": "6b0f5a2e-1111-4a6e-9a51-0c8a7b1d2e3f", "name": "Fake shop", "channelId": world.channel.id,
              "latitude": 23.9, "longitude": 90.5, "mock": True}

    result = sync(world.rep, newOutlets=[outlet])

    assert result["newOutlets"][0]["ok"] is False
    assert not Outlet.objects.filter(name="Fake shop").exists()
    assert GpsAlert.objects.get().source == "OUTLET"


def test_fake_gps_cannot_fill_in_a_missing_outlet_location(world):
    Outlet.objects.filter(pk=world.outlet.pk).update(latitude=None, longitude=None)

    result = sync(world.rep, outletUpdates=[{"outletId": world.outlet.id, "latitude": 23.9, "longitude": 90.5, "mock": True}])

    assert result["outletUpdates"][0]["ok"] is False
    assert Outlet.objects.get(pk=world.outlet.pk).latitude is None


@pytest.mark.parametrize(
    ("meters_north", "seconds", "accuracy", "flagged"),
    [
        (5_000, 60, 10, True),  # 300 km/h
        (5_000, 600, 10, False),  # 30 km/h, a motorbike
        (800, 1, 10, False),  # GPS drift, too short to count
        (5_000, 60, 900, False),  # too rough a fix to judge
    ],
)
def test_impossible_jump(meters_north, seconds, accuracy, flagged):
    previous = {"lat": 23.8, "lng": 90.4, "acc": 10}
    latitude = 23.8 + meters_north / 111_320

    assert (gps.jump_kmh(previous, latitude, 90.4, accuracy, seconds) is not None) is flagged


class LiveSocket:
    """Just enough of the tracking socket to run its checks, collecting
    alerts instead of saving them."""

    def __init__(self, user):
        self.consumer = TrackingConsumer()
        self.consumer.user, self.consumer.user_id, self.consumer.company_id = user, user.id, user.company_id
        self.redis = fakeredis.FakeAsyncRedis(decode_responses=True)
        self.alerts = []

        async def save(kind, lat, lng, detail):
            self.alerts.append((kind, detail))

        self.consumer._save_alert = save

    def send(self, lat, mock=False, previous=None, seconds_ago=60):
        previous_raw = json.dumps({**previous, "synced_at": time.time() - seconds_ago}) if previous else None
        asyncio.run(self.consumer._check_live_point(self.redis, previous_raw, lat, 90.4, mock, 10, time.time()))


def test_live_fake_gps_alerts_once_per_gap(world):
    socket = LiveSocket(world.rep)

    socket.send(23.8, mock=True)
    socket.send(23.8, mock=True)

    assert socket.alerts == [("FAKE_GPS", "")]


def test_live_impossible_jump_is_flagged(world):
    socket = LiveSocket(world.rep)

    socket.send(23.85, previous={"lat": 23.8, "lng": 90.4, "acc": 10}, seconds_ago=60)

    assert len(socket.alerts) == 1
    kind, detail = socket.alerts[0]
    assert kind == "IMPOSSIBLE_JUMP" and detail.startswith("Moved at about")


def test_coming_back_from_a_fake_point_is_not_a_jump(world):
    socket = LiveSocket(world.rep)

    socket.send(23.85, previous={"lat": 23.8, "lng": 90.4, "mock": True}, seconds_ago=60)

    assert socket.alerts == []


def test_alerts_list_follows_who_you_supervise(world):
    gps.record_alert(world.rep, GpsAlert.Kind.FAKE_GPS, GpsAlert.Source.LIVE, *NEARBY)
    gps.record_alert(world.far_rep, GpsAlert.Kind.IMPOSSIBLE_JUMP, GpsAlert.Source.LIVE, detail="Moved at about 300 km/h")

    def names(user, query=""):
        rows = data(client_for(user).get(f"/api/v1/location/gps-alerts{query}"))["results"]
        return sorted(row["userName"] for row in rows)

    assert names(world.admin) == ["f", "r"]
    assert names(world.manager) == ["r"]  # Dhaka only
    assert names(world.admin, "?kind=IMPOSSIBLE_JUMP") == ["f"]
    assert names(world.admin, "?date=2001-01-01") == []
    assert client_for(world.rep).get("/api/v1/location/gps-alerts").status_code == 403
    assert client_for(world.admin).get("/api/v1/location/gps-alerts?date=bad").status_code == 400


def test_alert_row_reads_well(world):
    gps.record_alert(world.rep, GpsAlert.Kind.FAKE_GPS, GpsAlert.Source.VISIT, *NEARBY, blocked=True)

    row = data(client_for(world.admin).get("/api/v1/location/gps-alerts"))["results"][0]

    assert row["kindLabel"] == "Fake GPS app" and row["sourceLabel"] == "Visit"
    assert row["blocked"] is True and row["territoryName"] == "Home" and row["divisionName"] == "Dhaka"


def test_roster_counts_todays_alerts(world):
    gps.record_alert(world.rep, GpsAlert.Kind.FAKE_GPS, GpsAlert.Source.LIVE)
    gps.record_alert(world.rep, GpsAlert.Kind.FAKE_GPS, GpsAlert.Source.CHECK_IN)

    rows = data(client_for(world.admin).get("/api/v1/attendance/roster"))["rows"]

    counts = {row["userId"]: row["gpsAlerts"] for row in rows}
    assert counts[world.rep.id] == 2 and counts[world.far_rep.id] == 0


def test_visits_list_shows_the_gps_details(world):
    sync(world.rep, visits=[world.visit(mock=False, accuracy=7)])

    row = data(client_for(world.admin).get("/api/v1/visits"))["results"][0]

    assert row["mock"] is False and row["accuracyM"] == 7
