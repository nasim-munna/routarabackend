"""What the app is told, and when.

Every push carries its text in English plus a key and values, so the app can
show it in the rep's own language (Bangla or English) with the same strings
it uses on screen. `open` says which screen a tap opens.
"""

import json
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone

from common.dates import business_date, business_tz
from common.roles import Role

# A push about the same thing is sent at most once a day.
ONCE_A_DAY = 26 * 3600

# The check-in reminder goes out from the set time until this long after.
REMINDER_WINDOW = timedelta(hours=3)


def _dispatch(user_ids, data):
    """Queues one push per person once the current transaction commits, so a
    rolled-back action never notifies anyone."""
    if not settings.FIREBASE_CREDENTIALS_PATH:
        return
    from .tasks import send_push_notification

    ids = sorted({user_id for user_id in user_ids if user_id})
    transaction.on_commit(lambda: [send_push_notification.delay(user_id, data) for user_id in ids])


def push(user_ids, kind, title, body, args=(), open="home", **extra):
    """Sends `title` and `body`, English templates with {0}, {1} … filled from `args`."""
    values = [str(value) for value in args]
    data = {
        "kind": kind,
        "title": _fill(title, values),
        "body": _fill(body, values),
        "titleKey": title,
        "bodyKey": body,
        "args": json.dumps(values, ensure_ascii=False),
        "open": open,
        **{key: str(value) for key, value in extra.items()},
    }
    _dispatch(user_ids, data)
    return data


def _fill(template, values):
    for index, value in enumerate(values):
        template = template.replace("{%d}" % index, value)
    return template


# ── Messages ──────────────────────────────────────────────────────────────


def notify_new_message(message_data, recipient_ids):
    """A chat message, to everyone in the conversation but its sender. The
    name and text are the people's own words, so they are not translated."""
    sender_id = message_data.get("sender")
    _dispatch(
        [user_id for user_id in recipient_ids if user_id != sender_id],
        {
            "kind": "message",
            "title": message_data.get("sender_name") or "New message",
            "body": (message_data.get("message") or "")[:300],
            "titleKey": "",
            "bodyKey": "",
            "args": "[]",
            "open": "chat",
            "conversationId": str(message_data.get("conversation_id") or ""),
            "name": message_data.get("sender_name") or "",
        },
    )


# ── Leave and expenses ────────────────────────────────────────────────────


def notify_decision(record):
    """Tells a rep their leave or expense claim was approved or turned down."""
    from expenses.models import Expense
    from leave.models import Decision, LeaveRequest

    approved = record.status == Decision.APPROVED
    if isinstance(record, LeaveRequest):
        args = [record.get_kind_display(), record.start_date.isoformat(), record.end_date.isoformat()]
        if approved:
            return push([record.employee_id], "leave", "Leave approved", "Your {0} leave, {1} to {2}, is approved.", args, open="leave")
        return push(
            [record.employee_id], "leave", "Leave not approved", "Your {0} leave, {1} to {2}, was not approved: {3}",
            [*args, record.rejection_reason], open="leave",
        )
    if isinstance(record, Expense):
        args = [record.get_category_display(), f"৳ {record.amount:,.0f}"]
        if approved:
            return push([record.employee_id], "expense", "Expense approved", "Your {0} claim of {1} is approved.", args, open="expenses")
        return push(
            [record.employee_id], "expense", "Expense not approved", "Your {0} claim of {1} was not approved: {2}",
            [*args, record.rejection_reason], open="expenses",
        )
    return None


# ── Fake GPS ──────────────────────────────────────────────────────────────


def supervisors_of(user):
    """Who manages `user`: the company's admins, and for a rep, the managers
    of their division. Runs inside the rep's company."""
    from users.models import User

    people = User.objects.filter(is_deleted=False, is_active=True)
    admins = people.filter(role__in=(Role.SUPER_ADMIN, Role.ADMIN))
    if user.role == Role.EMPLOYEE and user.division_id:
        managers = people.filter(role=Role.MANAGER, division_id=user.division_id)
        return list(admins.values_list("id", flat=True)) + list(managers.values_list("id", flat=True))
    return list(admins.values_list("id", flat=True))


def notify_gps_alert(alert):
    from location.models import GpsAlert

    name = alert.user.get_full_name() or alert.user.email
    recipients = [person for person in supervisors_of(alert.user) if person != alert.user_id]
    if alert.kind == GpsAlert.Kind.FAKE_GPS:
        return push(
            recipients, "gps", "Fake GPS: {0}", "{0} used a fake location app during {1}.",
            [name, alert.get_source_display()], open="home",
        )
    return push(
        recipients, "gps", "Location jump: {0}", "{0}'s location jumped too fast to be real. It may be faked.",
        [name], open="home",
    )


# ── Check-in reminder ─────────────────────────────────────────────────────


def send_checkin_reminders(now=None):
    """Reminds reps who haven't checked in, once a day, from the company's
    reminder time. Skips weekly off days and anyone on approved leave."""
    from attendance.models import Attendance
    from fieldwork.models import FieldSettings
    from leave.models import Decision, LeaveRequest
    from tenancy.context import use_company
    from tenancy.models import Company
    from users.models import User

    now = (now or timezone.now()).astimezone(business_tz())
    today = business_date(now)
    sent = 0
    companies = Company.objects.filter(status__in=(Company.Status.TRIAL, Company.Status.ACTIVE)).values_list("id", flat=True)
    for company_id in list(companies):
        with use_company(company_id):
            rules = FieldSettings.load()
            if rules.checkin_reminder_at is None or now.isoweekday() in rules.off_day_numbers():
                continue
            start = now.replace(hour=rules.checkin_reminder_at.hour, minute=rules.checkin_reminder_at.minute, second=0, microsecond=0)
            if not start <= now < start + REMINDER_WINDOW:
                continue
            checked_in = Attendance.objects.filter(date=today).values_list("user_id", flat=True)
            on_leave = LeaveRequest.objects.filter(
                status=Decision.APPROVED, start_date__lte=today, end_date__gte=today
            ).values_list("employee_id", flat=True)
            reps = (
                User.objects.filter(role__in=(Role.EMPLOYEE, Role.MANAGER), is_deleted=False, is_active=True, device_tokens__isnull=False)
                .exclude(id__in=checked_in)
                .exclude(id__in=on_leave)
                .distinct()
                .values_list("id", flat=True)
            )
            for rep_id in reps:
                if cache.add(f"push:checkin:{rep_id}:{today.isoformat()}", 1, ONCE_A_DAY):
                    push([rep_id], "checkin", "Time to check in", "You haven't checked in today. Check in to start your route.", open="home")
                    sent += 1
    return sent
