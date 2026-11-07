"""Days follow Asia/Dhaka while timestamps stay UTC. Each case sits on the
gap between the two: 18:00 UTC is midnight in Dhaka."""

import json
from datetime import date, datetime, timezone as dt_timezone
from unittest.mock import patch

import pytest
from rest_framework.test import APIClient

from attendance import services
from attendance.models import Attendance
from common.dates import business_date, business_day_bounds
from common.roles import Role
from location.models import LocationSnapshot
from users.models import User

pytestmark = pytest.mark.django_db

NOV_6 = date(2026, 11, 6)
NOV_7 = date(2026, 11, 7)


def utc(day, hour, minute=0):
    return datetime(2026, 11, day, hour, minute, tzinfo=dt_timezone.utc)


@pytest.fixture
def employee():
    return User.objects.create_user(email="e@x.test", password="pass-word-1", role=Role.EMPLOYEE)


@pytest.fixture
def admin_client():
    client = APIClient()
    client.force_authenticate(User.objects.create_user(email="a@x.test", password="pass-word-1", role=Role.ADMIN))
    return client


def record_at(user, kind, moment):
    with patch("attendance.services.check_in_zone"), patch(
        "attendance.services.timezone.now", return_value=moment
    ):
        return services.record_attendance(user, kind, 23.8, 90.4)


def test_day_changes_at_dhaka_midnight():
    assert business_date(utc(6, 17, 59)) == NOV_6
    assert business_date(utc(6, 18, 0)) == NOV_7


def test_day_bounds_cover_dhaka_midnight_to_midnight():
    start, end = business_day_bounds(NOV_7)
    assert start == utc(6, 18) and end == utc(7, 18)


def test_early_morning_check_in_belongs_to_the_new_day(employee):
    # 2am in Dhaka on the 7th, still the 6th in UTC.
    assert record_at(employee, Attendance.Type.CHECK_IN, utc(6, 20)).date == NOV_7


def test_check_out_after_midnight_stays_with_its_check_in(employee):
    record_at(employee, Attendance.Type.CHECK_IN, utc(6, 15))  # 9pm on the 6th
    checkout = record_at(employee, Attendance.Type.CHECK_OUT, utc(6, 19))  # 1am on the 7th

    assert checkout.date == NOV_6
    assert services.get_user_daily(employee, NOV_6)["blocks"] == [
        {"check_in_time": utc(6, 15), "check_out_time": utc(6, 19)}
    ]
    assert services.get_user_daily(employee, NOV_7)["blocks"] == []


def test_route_and_distance_use_the_dhaka_day(employee, admin_client):
    def snapshot(moment, lat):
        row = LocationSnapshot.objects.create(user=employee, latitude=lat, longitude=90.4)
        LocationSnapshot.objects.filter(pk=row.pk).update(created_at=moment)

    snapshot(utc(6, 17, 30), 23.0)  # 11:30pm on the 6th
    snapshot(utc(6, 18, 30), 23.1)  # 12:30am on the 7th
    snapshot(utc(7, 3), 23.2)  # 9am on the 7th

    def day(value):
        response = admin_client.get(f"/api/v1/location/snapshots/{employee.id}?date={value}")
        return json.loads(response.content)["data"]

    assert [row["latitude"] for row in day("2026-11-06")["results"]] == [23.0]
    assert [row["latitude"] for row in day("2026-11-07")["results"]] == [23.1, 23.2]
    assert day("2026-11-06")["distanceKm"] == 0
    assert 10 < day("2026-11-07")["distanceKm"] < 12


def test_timestamps_stay_utc_on_the_wire(employee, admin_client):
    # The Kotlin app reads the first 19 characters as UTC.
    Attendance.objects.create(user=employee, date=NOV_7, timestamp=utc(6, 20), type=Attendance.Type.CHECK_IN)

    response = admin_client.get(f"/api/v1/attendance/user/daily/{employee.id}?date=2026-11-07")

    assert json.loads(response.content)["data"]["blocks"][0]["checkInTime"].startswith("2026-11-06T20:00:00")
