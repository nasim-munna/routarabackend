"""Covers the endpoints the web admin panel depends on, including who is
allowed to see whom."""

import json
import time
from datetime import timedelta

import fakeredis
import pytest
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from attendance.models import Attendance
from common.dates import business_date, business_tz
from common.roles import Role
from company.models import Division
from location import redis_client
from location.models import LocationSnapshot
from presence.utils import _key, record_heartbeat
from users.models import User

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def fake_redis(monkeypatch):
    cache.clear()
    fake = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(redis_client, "_client", fake)
    return fake


@pytest.fixture
def world():
    dhaka = Division.objects.create(name="Dhaka")
    khulna = Division.objects.create(name="Khulna")

    def person(email, role, division=None):
        return User.objects.create_user(
            email=email, password="pass-word-1", first_name=email.split("@")[0], role=role, division=division
        )

    return {
        "admin": person("admin@x.test", Role.ADMIN),
        "manager": person("manager@x.test", Role.MANAGER, dhaka),
        "rahim": person("rahim@x.test", Role.EMPLOYEE, dhaka),
        "karim": person("karim@x.test", Role.EMPLOYEE, dhaka),
        "salma": person("salma@x.test", Role.EMPLOYEE, khulna),
        "dhaka": dhaka,
    }


def client_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def check(user, kind, at):
    return Attendance.objects.create(user=user, date=business_date(at), timestamp=at, type=kind)


def midday():
    """Noon today in business time, so "hours ago" offsets never cross into
    yesterday whatever time the tests run."""
    return timezone.now().astimezone(business_tz()).replace(hour=12, minute=0, second=0, microsecond=0)


def body(response):
    return json.loads(response.content)["data"]


def test_employee_cannot_use_panel_endpoints(world):
    client = client_for(world["rahim"])
    for url in ("/api/v1/location/live", "/api/v1/attendance/roster", "/api/v1/dashboard/overview"):
        assert client.get(url).status_code == 403


def test_live_prefers_redis_and_marks_stored_points_stale(world, fake_redis):
    rahim, karim = world["rahim"], world["karim"]
    fake_redis.set(
        redis_client.live_location_key(rahim.id),
        json.dumps({"lat": 23.8, "lng": 90.4, "synced_at": time.time()}),
    )
    LocationSnapshot.objects.create(user=karim, latitude=22.0, longitude=91.0)
    record_heartbeat(rahim.id)

    rows = {row["userId"]: row for row in body(client_for(world["admin"]).get("/api/v1/location/live"))}

    assert rows[rahim.id]["isLive"] is True and rows[rahim.id]["status"] == "ONLINE"
    assert rows[rahim.id]["latitude"] == 23.8
    assert rows[karim.id]["isLive"] is False and rows[karim.id]["status"] == "OFFLINE"
    assert world["salma"].id not in rows  # no location at all


def test_live_uses_latest_snapshot(world):
    rahim = world["rahim"]
    LocationSnapshot.objects.create(user=rahim, latitude=1.0, longitude=1.0)
    LocationSnapshot.objects.create(user=rahim, latitude=2.0, longitude=2.0)

    rows = body(client_for(world["admin"]).get("/api/v1/location/live"))

    assert [row["latitude"] for row in rows] == [2.0]


def test_manager_only_sees_own_division(world):
    for name in ("rahim", "salma"):
        LocationSnapshot.objects.create(user=world[name], latitude=23.0, longitude=90.0)

    client = client_for(world["manager"])

    assert [row["userId"] for row in body(client.get("/api/v1/location/live"))] == [world["rahim"].id]
    roster_ids = {row["userId"] for row in body(client.get("/api/v1/attendance/roster"))["rows"]}
    assert roster_ids == {world["rahim"].id, world["karim"].id}
    assert body(client.get("/api/v1/dashboard/overview"))["fieldStaff"] == 2


def test_roster_statuses_and_absentees(world):
    noon = midday()
    check(world["rahim"], Attendance.Type.CHECK_IN, noon - timedelta(hours=2))
    check(world["salma"], Attendance.Type.CHECK_IN, noon - timedelta(hours=3))
    check(world["salma"], Attendance.Type.CHECK_OUT, noon - timedelta(hours=1))

    data = body(client_for(world["admin"]).get("/api/v1/attendance/roster"))
    rows = {row["userId"]: row for row in data["rows"]}

    assert rows[world["rahim"].id]["status"] == "WORKING"
    assert rows[world["salma"].id]["status"] == "COMPLETED"
    assert rows[world["salma"].id]["totalHours"] == 2
    assert rows[world["karim"].id]["status"] == "ABSENT"
    assert rows[world["manager"].id]["status"] == "ABSENT"
    assert world["admin"].id not in rows


def test_roster_rejects_bad_date(world):
    assert client_for(world["admin"]).get("/api/v1/attendance/roster?date=nope").status_code == 400


def test_overview_counts(world):
    noon = midday()
    check(world["rahim"], Attendance.Type.CHECK_IN, noon - timedelta(hours=1))
    check(world["salma"], Attendance.Type.CHECK_IN, noon - timedelta(hours=3))
    check(world["salma"], Attendance.Type.CHECK_OUT, noon - timedelta(hours=2))
    check(world["karim"], Attendance.Type.CHECK_IN, noon - timedelta(days=1))
    record_heartbeat(world["rahim"].id)
    cache.set(_key(world["karim"].id), time.time() - 1200)

    data = body(client_for(world["admin"]).get("/api/v1/dashboard/overview"))

    assert data["fieldStaff"] == 4
    assert data["present"] == 2
    assert data["working"] == 1
    assert data["absent"] == 2
    assert data["attendanceRate"] == 50.0
    assert data["presence"] == {"online": 1, "idle": 1, "offline": 2}
    assert sum(row["count"] for row in data["checkInsByHour"]) == 2
    assert len(data["trend"]) == 7
    assert data["trend"][-1]["present"] == 2
    assert data["trend"][-2]["present"] == 1

    dhaka = next(row for row in data["divisions"] if row["name"] == "Dhaka")
    assert (dhaka["total"], dhaka["present"], dhaka["online"]) == (3, 1, 1)


def test_people_list_filters(world):
    client = client_for(world["admin"])

    by_role = body(client.get("/api/v1/user/others?role=MANAGER"))["results"]
    by_division = body(client.get(f"/api/v1/user/others?division={world['dhaka'].id}&role=EMPLOYEE"))["results"]

    assert [row["id"] for row in by_role] == [world["manager"].id]
    assert {row["id"] for row in by_division} == {world["rahim"].id, world["karim"].id}
    assert client.get("/api/v1/user/others?division=abc").status_code == 400


def test_person_detail_follows_visibility_rules(world):
    url = f"/api/v1/user/{world['salma'].id}"

    assert body(client_for(world["admin"]).get(url))["email"] == "salma@x.test"
    assert client_for(world["manager"]).get(url).status_code == 403  # other division
    assert client_for(world["rahim"]).get(url).status_code == 403


def test_logout_revokes_refresh_token(world):
    client = APIClient()
    tokens = body(client.post("/api/v1/auth/login", {"email": "admin@x.test", "password": "pass-word-1"}, format="json"))

    assert client.post("/api/v1/auth/logout", {"refresh": tokens["refreshToken"]}, format="json").status_code == 200
    assert client.post("/api/v1/auth/token/refresh", {"refresh": tokens["refreshToken"]}, format="json").status_code == 401
