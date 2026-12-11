"""Push notifications: phones are registered per person, and reps and their
managers hear about the things that matter to them."""

import json
from datetime import date, datetime
from types import SimpleNamespace
from unittest import mock

import pytest

from attendance.models import Attendance
from common.dates import business_tz
from expenses.models import Expense
from fieldwork.models import FieldSettings
from fieldwork.tests.test_field_api import NEARBY, World, client_for
from leave.models import Decision, LeaveRequest
from notification import services, tasks
from notification.models import DeviceToken

pytestmark = pytest.mark.django_db


@pytest.fixture
def world():
    return World()


@pytest.fixture
def sent(settings):
    """Every push queued, as (user_id, data). Tests run inside one transaction
    that never commits, so the commit hook runs straight away here."""
    settings.FIREBASE_CREDENTIALS_PATH = "test-credentials.json"
    queued = []
    with mock.patch.object(tasks.send_push_notification, "delay", side_effect=lambda user_id, data: queued.append((user_id, data))), \
            mock.patch.object(services.transaction, "on_commit", side_effect=lambda hook: hook()):
        yield queued


def test_a_phone_is_registered_moved_and_removed(world):
    response = client_for(world.rep).post("/api/v1/notifications/devices", {"token": "phone-1"}, format="json")
    assert response.status_code == 201
    assert DeviceToken.objects.get(token="phone-1").user == world.rep

    # Someone else signs in on the same phone: it is theirs now.
    client_for(world.far_rep).post("/api/v1/notifications/devices", {"token": "phone-1"}, format="json")
    assert DeviceToken.objects.get(token="phone-1").user == world.far_rep

    # The first rep can't remove a phone that isn't theirs any more.
    client_for(world.rep).delete("/api/v1/notifications/devices", {"token": "phone-1"}, format="json")
    assert DeviceToken.objects.filter(token="phone-1").exists()

    client_for(world.far_rep).delete("/api/v1/notifications/devices", {"token": "phone-1"}, format="json")
    assert not DeviceToken.objects.exists()


def test_signing_in_is_needed_to_register(world):
    from rest_framework.test import APIClient

    assert APIClient().post("/api/v1/notifications/devices", {"token": "x"}, format="json").status_code == 401


def test_approved_leave_tells_the_rep(world, sent):
    leave = LeaveRequest.objects.create(employee=world.rep, kind="SICK", start_date=date(2026, 12, 14), end_date=date(2026, 12, 15))
    assert client_for(world.manager).post(f"/api/v1/leave-requests/{leave.id}/approve").status_code == 200

    [(user_id, data)] = sent
    assert user_id == world.rep.id
    assert data["title"] == "Leave approved"
    assert data["body"] == "Your Sick leave, 2026-12-14 to 2026-12-15, is approved."
    assert data["bodyKey"] == "Your {0} leave, {1} to {2}, is approved."
    assert json.loads(data["args"]) == ["Sick", "2026-12-14", "2026-12-15"]
    assert data["open"] == "leave"


def test_rejected_expense_gives_the_reason(world, sent):
    claim = Expense.objects.create(employee=world.rep, date=date(2026, 12, 10), category="FOOD", amount="1250.00")
    response = client_for(world.manager).post(f"/api/v1/expenses/{claim.id}/reject", {"reason": "No receipt"}, format="json")
    assert response.status_code == 200

    [(user_id, data)] = sent
    assert user_id == world.rep.id
    assert data["body"] == "Your Food claim of ৳ 1,250 was not approved: No receipt"
    assert data["open"] == "expenses"


def test_fake_gps_tells_the_reps_own_managers(world, sent):
    from users.models import User
    from common.roles import Role

    other_manager = User.objects.create_user(email="khulna@x.test", password="pass-word-1", role=Role.MANAGER, division=world.khulna)
    world.home.zone_latitude, world.home.zone_longitude, world.home.zone_radius_m = NEARBY[0], NEARBY[1], 1000
    world.home.save()

    point = {"lat": NEARBY[0], "lng": NEARBY[1], "mock": True, "accuracy": 5}
    assert client_for(world.rep).post("/api/v1/attendance/check-in", point, format="json").status_code == 400

    told = {user_id for user_id, _ in sent}
    assert told == {world.admin.id, world.manager.id}
    assert other_manager.id not in told and world.rep.id not in told
    data = sent[0][1]
    assert data["titleKey"] == "Fake GPS: {0}"
    assert data["bodyKey"] == "{0} used a fake location app during {1}."
    assert json.loads(data["args"])[1] == "Check-in"


def test_a_chat_message_tells_everyone_but_the_sender(world, sent):
    start = client_for(world.rep).post(f"/api/v1/conversation/start/{world.manager.id}")
    conversation_id = start.json()["data"]["id"]
    sent.clear()

    response = client_for(world.rep).post(f"/api/v1/conversation/{conversation_id}/messages", {"message": "Shop is closed"}, format="json")
    assert response.status_code == 201

    told = {user_id: data for user_id, data in sent}
    assert world.rep.id not in told
    data = told[world.manager.id]
    assert data["kind"] == "message" and data["body"] == "Shop is closed" and data["open"] == "chat"
    assert data["conversationId"] == str(conversation_id)


def test_nothing_is_queued_without_firebase(world, settings):
    settings.FIREBASE_CREDENTIALS_PATH = ""
    leave = LeaveRequest.objects.create(employee=world.rep, kind="SICK", start_date=date(2026, 12, 14), end_date=date(2026, 12, 14))
    with mock.patch.object(services.transaction, "on_commit") as on_commit:
        client_for(world.manager).post(f"/api/v1/leave-requests/{leave.id}/approve")
    on_commit.assert_not_called()


# ── Check-in reminder ─────────────────────────────────────────────────────

THURSDAY = date(2026, 12, 10)
FRIDAY = date(2026, 12, 11)


def at(day, hour, minute=0):
    return datetime(day.year, day.month, day.day, hour, minute, tzinfo=business_tz())


@pytest.fixture
def phones(world):
    for person in (world.rep, world.far_rep, world.admin):
        DeviceToken.objects.create(user=person, token=f"token-{person.id}")


def reminded(sent):
    return {user_id for user_id, data in sent if data["kind"] == "checkin"}


def test_reps_who_havent_checked_in_are_reminded_once(world, phones, sent):
    Attendance.objects.create(user=world.far_rep, date=THURSDAY, timestamp=at(THURSDAY, 9), type=Attendance.Type.CHECK_IN)

    assert services.send_checkin_reminders(at(THURSDAY, 9, 55)) == 0  # not time yet
    assert services.send_checkin_reminders(at(THURSDAY, 10, 5)) == 1
    # The admin doesn't check in, and the far rep already has.
    assert reminded(sent) == {world.rep.id}
    assert sent[0][1]["title"] == "Time to check in"

    assert services.send_checkin_reminders(at(THURSDAY, 10, 10)) == 0  # once a day
    assert services.send_checkin_reminders(at(THURSDAY, 14)) == 0


def test_no_reminder_on_a_day_off_on_leave_or_when_turned_off(world, phones, sent):
    assert services.send_checkin_reminders(at(FRIDAY, 10, 5)) == 0  # Friday is off by default

    LeaveRequest.objects.create(employee=world.rep, kind="SICK", start_date=THURSDAY, end_date=THURSDAY, status=Decision.APPROVED)
    assert services.send_checkin_reminders(at(THURSDAY, 10, 5)) == 1
    assert reminded(sent) == {world.far_rep.id}

    rules = FieldSettings.load()
    rules.checkin_reminder_at = None
    rules.save()
    assert services.send_checkin_reminders(at(date(2026, 12, 9), 10, 5)) == 0


def test_the_admin_sets_the_reminder_time_and_days_off(world):
    response = client_for(world.admin).patch(
        "/api/v1/field-settings", {"checkin_reminder_at": "09:30", "off_days": "6, 5,5"}, format="json"
    )
    assert response.status_code == 200, response.content
    rules = FieldSettings.load()
    assert rules.checkin_reminder_at.hour == 9 and rules.checkin_reminder_at.minute == 30
    assert rules.off_days == "5,6"

    bad = client_for(world.admin).patch("/api/v1/field-settings", {"off_days": "8"}, format="json")
    assert bad.status_code == 400


# ── Sending ───────────────────────────────────────────────────────────────


def test_dead_phones_are_forgotten(world, settings):
    settings.FIREBASE_CREDENTIALS_PATH = "test-credentials.json"
    DeviceToken.objects.create(user=world.rep, token="alive")
    DeviceToken.objects.create(user=world.rep, token="gone")

    class UnregisteredError(Exception):
        pass

    answer = SimpleNamespace(
        success_count=1,
        responses=[SimpleNamespace(success=True, exception=None), SimpleNamespace(success=False, exception=UnregisteredError())],
    )
    with mock.patch("notification.firebase.ensure_initialized"), \
            mock.patch("firebase_admin.messaging.send_each_for_multicast", return_value=answer) as send:
        assert tasks.send_push_notification.run(world.rep.id, {"kind": "test", "title": "Hi"}) == 1

    message = send.call_args.args[0]
    assert sorted(message.tokens) == ["alive", "gone"]
    assert message.notification is None  # data only: the app writes the text
    assert list(DeviceToken.objects.values_list("token", flat=True)) == ["alive"]
