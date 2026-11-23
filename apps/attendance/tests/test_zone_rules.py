"""Zones, snapshot timing and the admin's field rules."""

import json
import time

import fakeredis
import pytest
from rest_framework.test import APIClient

from common.roles import Role
from company.models import Division
from fieldwork.models import FieldSettings
from location import redis_client
from location.models import LocationSnapshot
from location.tasks import flush_location_snapshots, last_flush_key
from territory.models import Area, Region, Territory
from users.models import User

pytestmark = pytest.mark.django_db

CENTRE = {"lat": 23.8000, "lng": 90.4000}
INSIDE = {"lat": 23.8050, "lng": 90.4000}  # about 556 m from the centre
OUTSIDE = {"lat": 23.8500, "lng": 90.4000}  # about 5.6 km from the centre


def client_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


@pytest.fixture
def territory():
    area = Area.objects.create(region=Region.objects.create(name="R", code="R"), name="A", code="A")
    return Territory.objects.create(
        area=area, division=Division.objects.create(name="Dhaka"), name="Gulshan", code="T1",
        zone_latitude=CENTRE["lat"], zone_longitude=CENTRE["lng"], zone_radius_m=1000,
    )


def person(role, territory=None, email="rep@x.test"):
    return User.objects.create_user(email=email, password="pass-word-1", role=role, territory=territory)


def check_in(user, point):
    return client_for(user).post("/api/v1/attendance/check-in", point, format="json")


def message(response):
    return json.loads(response.content)["message"]


def test_check_in_inside_the_zone(territory):
    assert check_in(person(Role.EMPLOYEE, territory), INSIDE).status_code == 200


def test_check_in_outside_says_how_far(territory):
    response = check_in(person(Role.EMPLOYEE, territory), OUTSIDE)

    assert response.status_code == 400
    assert "You are 4" in message(response) and "from your zone" in message(response)


def test_no_zone_means_no_check_in(territory):
    Territory.objects.filter(pk=territory.pk).update(zone_latitude=None, zone_longitude=None, zone_radius_m=None)
    territory.refresh_from_db()

    assert "isn't set up" in message(check_in(person(Role.EMPLOYEE, territory), INSIDE))
    assert "territory" in message(check_in(person(Role.EMPLOYEE, email="b@x.test"), INSIDE))


def test_manager_without_a_territory_can_check_in_anywhere():
    assert check_in(person(Role.MANAGER), OUTSIDE).status_code == 200


def test_check_out_works_anywhere_and_keeps_the_location(territory):
    user = person(Role.EMPLOYEE, territory)
    check_in(user, INSIDE)

    response = client_for(user).post("/api/v1/attendance/check-out", OUTSIDE, format="json")

    assert response.status_code == 200
    assert user.attendance_records.get(type="CHECK_OUT").latitude == OUTSIDE["lat"]


def zone_body(**changes):
    return {"zoneLatitude": 23.8, "zoneLongitude": 90.4, "zoneRadiusM": 2000, **changes}


def test_admin_sets_a_zone(territory):
    admin = person(Role.ADMIN, email="admin@x.test")

    response = client_for(admin).patch(f"/api/v1/territories/{territory.id}", zone_body(), format="json")

    assert response.status_code == 200
    territory.refresh_from_db()
    assert territory.zone_radius_m == 2000


@pytest.mark.parametrize("body", [zone_body(zoneRadiusM=None), zone_body(zoneRadiusM=10), zone_body(zoneLatitude=None)])
def test_zone_must_be_complete_and_sensible(territory, body):
    admin = person(Role.ADMIN, email="admin@x.test")

    assert client_for(admin).patch(f"/api/v1/territories/{territory.id}", body, format="json").status_code == 400


def test_only_admins_change_field_rules():
    admin, manager = person(Role.ADMIN, email="a@x.test"), person(Role.MANAGER, email="m@x.test")
    body = {"snapshotMinutes": 5, "orderRadiusM": 200}

    assert client_for(manager).patch("/api/v1/field-settings", body, format="json").status_code == 403
    assert client_for(admin).patch("/api/v1/field-settings", body, format="json").status_code == 200

    saved = json.loads(client_for(manager).get("/api/v1/field-settings").content)["data"]
    assert (saved["snapshotMinutes"], saved["orderRadiusM"]) == (5, 200)


@pytest.mark.parametrize("body", [{"snapshotMinutes": 0}, {"orderRadiusM": 5}])
def test_field_rules_have_limits(body):
    admin = person(Role.ADMIN, email="a@x.test")

    assert client_for(admin).patch("/api/v1/field-settings", body, format="json").status_code == 400


@pytest.fixture
def live_rep(monkeypatch):
    fake = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(redis_client, "_client", fake)
    user = person(Role.EMPLOYEE)

    def ping(age=0):
        fake.set(redis_client.live_location_key(user.id), json.dumps({"lat": 23.8, "lng": 90.4, "synced_at": time.time() - age}))
        fake.sadd(redis_client.LIVE_INDEX_KEY, user.id)

    return fake, ping


def test_snapshots_follow_the_chosen_interval(live_rep):
    fake, ping = live_rep
    FieldSettings.objects.update_or_create(defaults={"snapshot_minutes": 5})
    ping()

    assert flush_location_snapshots() == 1
    assert flush_location_snapshots() == 0  # too soon

    fake.set(last_flush_key(FieldSettings.load().company_id), time.time() - 4 * 60)
    assert flush_location_snapshots() == 0

    fake.set(last_flush_key(FieldSettings.load().company_id), time.time() - 5 * 60)
    assert flush_location_snapshots() == 1
    assert LocationSnapshot.objects.count() == 2


def test_silent_phone_is_not_saved_as_a_fresh_point(live_rep):
    _, ping = live_rep
    FieldSettings.objects.update_or_create(defaults={"snapshot_minutes": 5})
    ping(age=6 * 60)

    assert flush_location_snapshots() == 0
