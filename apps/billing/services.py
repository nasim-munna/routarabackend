"""Subscriptions: plans, invoices, payments, renewals, and what happens when a
company stops.

The life of a company:

1. It signs up on a free trial with every module.
2. An admin picks a plan and monthly or yearly billing. That issues an invoice.
   They pay by bKash, bank and so on, and send the transaction ID. The platform
   owner checks it and approves; that starts the paid period.
3. A week before the period ends, the renewal invoice is issued, due on the
   first day of the next period. Reminders follow if it isn't paid, and after
   the last one the company is paused until it pays.
4. A bigger plan starts as soon as its upgrade invoice (the difference for
   the days left) is paid. A smaller plan, or another billing cycle, starts at
   the next renewal. Cancelling stops at the end of the paid period.
5. A company that has stopped (trial ended, paused or cancelled) keeps its
   data for DATA_RETENTION_DAYS. Its admins are emailed before the day, can
   download everything, and paying brings it all back. Then it is deleted.
"""

import calendar
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from common import emails
from common.dates import business_date
from common.exceptions import ClientException
from common.roles import Role
from tenancy.context import all_companies, use_company
from tenancy.models import Company

from .models import Cycle, Invoice, Plan, whole_taka


# ── Dates and money ───────────────────────────────────────────────────────


def add_months(day, months):
    month_index = day.month - 1 + months
    year, month = day.year + month_index // 12, month_index % 12 + 1
    return day.replace(year=year, month=month, day=min(day.day, calendar.monthrange(year, month)[1]))


def add_month(day):
    return add_months(day, 1)


def period_end(start, cycle):
    """The last day of a period that starts on `start`."""
    return add_months(start, 12 if cycle == Cycle.YEARLY else 1) - timedelta(days=1)


def money(value):
    return f"৳{value:,.2f}"


# ── Who is told ───────────────────────────────────────────────────────────


def _admin_emails(company):
    from users.models import User

    with all_companies():
        return list(
            User.objects.filter(company=company, is_deleted=False, role__in=(Role.SUPER_ADMIN, Role.ADMIN))
            .values_list("email", flat=True)
        )


def tell_admins(company, subject, text):
    for email in _admin_emails(company):
        emails.send(email, subject, text)


def tell_owners(subject, text):
    from users.models import User

    with all_companies():
        owners = list(User.objects.filter(role=Role.PLATFORM_OWNER, is_deleted=False).values_list("email", flat=True))
    for email in owners:
        emails.send(email, subject, text)


SIGN_OFF = "\nThe Metaboxsoft team\n"


# ── Choosing a plan ───────────────────────────────────────────────────────


def check_fits(company, plan):
    users = company.field_user_count()
    if plan.max_field_users is not None and users > plan.max_field_users:
        raise ClientException(
            f"{plan.name} allows up to {plan.max_field_users} field users, and you have {users}. "
            "Remove some, or choose a bigger plan."
        )
    return max(1, users)


def _void(company, *kinds):
    with use_company(company):
        Invoice.objects.filter(status=Invoice.Status.UNPAID, kind__in=kinds).update(status=Invoice.Status.VOID)


def _issue(company, *, kind, plan, cycle, start, end, users, unit_price, amount, due_on, description, today):
    with use_company(company):
        invoice = Invoice.objects.create(
            kind=kind, plan=plan, plan_name=plan.name, cycle=cycle, description=description,
            period_start=start, period_end=end, field_users=users, unit_price=unit_price, amount=amount,
            issued_on=today, due_on=due_on,
        )
    tell_admins(
        company,
        f"Metaboxsoft SalesTracker invoice {invoice.number} for {company.name}",
        f"""Hello,

Your Metaboxsoft SalesTracker invoice {invoice.number} is ready.

{description}
Period: {start:%d %b %Y} to {end:%d %b %Y}
Field users: {users}
Amount due: {money(amount)}
Due by: {due_on:%d %b %Y}

To pay, open Billing in the web panel, send the money to one of the accounts
shown there, and enter the transaction ID: {emails.panel_link("/billing")}
{SIGN_OFF}""",
    )
    return invoice


def subscribe(company, plan, cycle, today=None, by_owner=False):
    """Starts a plan for a company that isn't in a paid period: on its trial,
    or after it stopped. The period starts when the payment is approved."""
    today = today or business_date()
    if company.status == Company.Status.ACTIVE and company.paid_until and company.paid_until >= today:
        raise ClientException("You already have a plan. Change it instead.")
    if not plan.is_active or not (plan.is_public or by_owner):
        raise ClientException("This plan isn't available.")
    users = check_fits(company, plan)
    unit = company.monthly_price(plan)
    _void(company, Invoice.Kind.SUBSCRIBE, Invoice.Kind.UPGRADE)
    return _issue(
        company, kind=Invoice.Kind.SUBSCRIBE, plan=plan, cycle=cycle, start=today, end=period_end(today, cycle),
        users=users, unit_price=unit, amount=whole_taka(unit * plan.months_charged(cycle) * users),
        due_on=today + timedelta(days=settings.INVOICE_DUE_DAYS),
        description=f"{plan.name}, {Cycle(cycle).label.lower()}", today=today,
    )


def _current_period_start(company):
    with use_company(company):
        paid = (
            Invoice.objects.filter(status=Invoice.Status.PAID, kind__in=(Invoice.Kind.SUBSCRIBE, Invoice.Kind.RENEWAL))
            .filter(period_end=company.paid_until)
            .order_by("-period_start")
            .first()
        )
    if paid:
        return paid.period_start
    return add_months(company.paid_until + timedelta(days=1), -12 if company.billing_cycle == Cycle.YEARLY else -1)


def change_plan(company, plan, cycle, today=None):
    """A bigger plan on the same billing cycle is an upgrade: an invoice for
    the difference over the days left, and the plan switches when it's paid.
    Anything else waits for the next renewal. Returns the upgrade invoice, or
    None when the change was only scheduled."""
    today = today or business_date()
    if company.status != Company.Status.ACTIVE or not company.paid_until or company.paid_until < today:
        raise ClientException("Choose a plan under Billing first.")
    if not plan.is_active or not (plan.is_public or plan.pk == company.plan_id):
        raise ClientException("This plan isn't available.")

    current = company.plan
    if plan.pk == company.plan_id and cycle == company.billing_cycle:
        # Back to what they have: forget any planned change.
        _void(company, Invoice.Kind.UPGRADE)
        _schedule(company, None, "", today)
        return None

    users = check_fits(company, plan)
    upgrade = current is not None and cycle == company.billing_cycle and plan.price_per_user > current.price_per_user
    if not upgrade:
        _void(company, Invoice.Kind.UPGRADE)
        _schedule(company, plan, cycle, today)
        return None

    start = _current_period_start(company)
    period_days = (company.paid_until - start).days + 1
    days_left = (company.paid_until - today).days + 1
    difference = (company.monthly_price(plan) - company.monthly_price(current)) * plan.months_charged(cycle) * users
    amount = whole_taka(difference * days_left / period_days)
    _void(company, Invoice.Kind.UPGRADE)
    if amount <= 0:
        # The company pays its own fixed price, so the bigger plan costs nothing more.
        company.plan = plan
        company.pending_plan, company.pending_cycle = None, ""
        company.save(update_fields=["plan", "pending_plan", "pending_cycle", "updated_at"])
        _reissue_renewal(company, today)
        return None
    return _issue(
        company, kind=Invoice.Kind.UPGRADE, plan=plan, cycle=cycle, start=today, end=company.paid_until,
        users=users, unit_price=company.monthly_price(plan) - company.monthly_price(current), amount=amount,
        due_on=today + timedelta(days=settings.INVOICE_DUE_DAYS),
        description=f"Upgrade from {current.name} to {plan.name} for the {days_left} days left", today=today,
    )


def _schedule(company, plan, cycle, today):
    company.pending_plan = plan
    company.pending_cycle = cycle or ""
    company.save(update_fields=["pending_plan", "pending_cycle", "updated_at"])
    _reissue_renewal(company, today)


def _reissue_renewal(company, today):
    """An unpaid renewal invoice issued on the old terms is replaced."""
    with use_company(company):
        waiting = Invoice.objects.filter(status=Invoice.Status.UNPAID, kind=Invoice.Kind.RENEWAL).exists()
    if waiting:
        _void(company, Invoice.Kind.RENEWAL)
        issue_renewal(company, today)


def cancel(company, today=None):
    """Stops at the end of the paid period. Nothing is lost until then."""
    today = today or business_date()
    if company.status != Company.Status.ACTIVE or not company.paid_until:
        raise ClientException("There's no paid plan to cancel.")
    company.cancel_at_period_end = True
    company.pending_plan, company.pending_cycle = None, ""
    company.save(update_fields=["cancel_at_period_end", "pending_plan", "pending_cycle", "updated_at"])
    _void(company, Invoice.Kind.RENEWAL, Invoice.Kind.UPGRADE)
    tell_admins(
        company,
        f"Your Metaboxsoft SalesTracker plan ends on {company.paid_until:%d %b %Y}",
        f"""Hello,

{company.name}'s plan has been cancelled. Everything keeps working until
{company.paid_until:%d %b %Y}, and you can undo this under Billing until then.

After that your data is kept for {settings.DATA_RETENTION_DAYS} days, and then deleted for good.
{SIGN_OFF}""",
    )


def resume(company, today=None):
    today = today or business_date()
    if not company.cancel_at_period_end:
        return
    company.cancel_at_period_end = False
    company.save(update_fields=["cancel_at_period_end", "updated_at"])
    issue_renewal(company, today)


# ── Renewals ──────────────────────────────────────────────────────────────


def issue_renewal(company, today=None):
    """The invoice for the next period, from RENEW_DAYS_BEFORE days before
    the paid period ends. Issuing twice gives the first one."""
    today = today or business_date()
    if (
        company.status not in (Company.Status.ACTIVE, Company.Status.SUSPENDED)
        or not company.paid_until
        or company.cancel_at_period_end
        or today < company.paid_until - timedelta(days=settings.RENEW_DAYS_BEFORE)
    ):
        return None
    start = company.paid_until + timedelta(days=1)
    with use_company(company):
        existing = Invoice.objects.filter(kind=Invoice.Kind.RENEWAL, period_start=start).exclude(status=Invoice.Status.VOID).first()
    if existing:
        return existing
    plan = company.pending_plan or company.plan
    if plan is None:
        return None
    cycle = company.pending_cycle or company.billing_cycle
    users = max(1, company.field_user_count())
    unit = company.monthly_price(plan)
    return _issue(
        company, kind=Invoice.Kind.RENEWAL, plan=plan, cycle=cycle, start=start, end=period_end(start, cycle),
        users=users, unit_price=unit, amount=whole_taka(unit * plan.months_charged(cycle) * users),
        due_on=start, description=f"{plan.name}, {Cycle(cycle).label.lower()}", today=today,
    )


def issue_due_renewals(today=None):
    today = today or business_date()
    soon = today + timedelta(days=settings.RENEW_DAYS_BEFORE)
    companies = Company.objects.filter(status=Company.Status.ACTIVE, paid_until__lte=soon, cancel_at_period_end=False)
    return [invoice for company in companies if (invoice := issue_renewal(company, today))]


# ── Payments ──────────────────────────────────────────────────────────────


def reactivated(company):
    """Coming back clears any planned deletion."""
    company.ended_at = None
    company.delete_data_on = None
    company.deletion_notices_sent = 0


def _apply(invoice, company, today):
    if invoice.kind == Invoice.Kind.SUBSCRIBE:
        if invoice.period_start < today:
            # The period starts when it's paid, not when it was asked for.
            invoice.period_start, invoice.period_end = today, period_end(today, invoice.cycle)
        was_trial = company.status == Company.Status.TRIAL
        company.status = Company.Status.ACTIVE
        company.trial_ends_at = None
        company.suspension_reason = ""
        company.plan_id, company.billing_cycle = invoice.plan_id, invoice.cycle
        company.paid_until = invoice.period_end
        company.pending_plan, company.pending_cycle = None, ""
        company.cancel_at_period_end = False
        if was_trial:
            company.field_user_limit = None  # the trial's limit gives way to the plan's
        reactivated(company)
    elif invoice.kind == Invoice.Kind.RENEWAL:
        company.paid_until = max(company.paid_until or invoice.period_end, invoice.period_end)
        if invoice.plan_id:  # invoices from before plans were a table have none
            company.plan_id, company.billing_cycle = invoice.plan_id, invoice.cycle
            company.pending_plan, company.pending_cycle = None, ""
        if company.status == Company.Status.SUSPENDED and company.suspension_reason == "UNPAID":
            still_overdue = Invoice.all_companies.filter(
                company=company, status=Invoice.Status.UNPAID, kind=Invoice.Kind.RENEWAL, due_on__lt=today
            ).exclude(pk=invoice.pk).exists()
            if not still_overdue:
                company.status = Company.Status.ACTIVE
                company.suspension_reason = ""
                reactivated(company)
    elif invoice.kind == Invoice.Kind.UPGRADE:
        company.plan_id = invoice.plan_id
        company.pending_plan, company.pending_cycle = None, ""


def mark_paid(invoice, via, reference="", today=None):
    """Records the payment and does what it paid for: starts the plan,
    renews it, or switches to the bigger plan."""
    today = today or business_date()
    with transaction.atomic(), all_companies():
        invoice = Invoice.all_companies.select_for_update().get(pk=invoice.pk)
        if invoice.status == Invoice.Status.PAID:
            return invoice
        if invoice.status == Invoice.Status.VOID:
            raise ClientException("This invoice was cancelled.")
        company = Company.objects.select_for_update().get(pk=invoice.company_id)
        _apply(invoice, company, today)
        invoice.status = Invoice.Status.PAID
        invoice.paid_at = timezone.now()
        invoice.paid_via = via
        invoice.payment_reference = reference[:120]
        invoice.save(update_fields=["status", "paid_at", "paid_via", "payment_reference", "period_start", "period_end"])
        company.save()
        if invoice.kind == Invoice.Kind.UPGRADE:
            _reissue_renewal(company, today)

    tell_admins(
        company,
        f"Payment received for {invoice.number}",
        f"""Hello,

Thank you. We've received {money(invoice.amount)} for invoice {invoice.number}.

{company.name} is on {company.plan.name if company.plan else "its plan"}, paid until {company.paid_until:%d %b %Y}.
{SIGN_OFF}""",
    )
    return invoice


# ── "We paid": transaction IDs checked by the owner ───────────────────────


def submit_payment(invoice, user, *, method, transaction_id, amount, paid_on, account=None, note=""):
    from django.db import IntegrityError

    from .models import PaymentSubmission

    transaction_id = transaction_id.strip()
    if invoice.status != Invoice.Status.UNPAID:
        raise ClientException("This invoice isn't waiting for payment.")
    if invoice.submissions.filter(status=PaymentSubmission.Status.PENDING).exists():
        raise ClientException("A payment for this invoice is already waiting for approval.")
    try:
        with transaction.atomic():
            submission = PaymentSubmission.objects.create(
                invoice=invoice, method=method, account=account, transaction_id=transaction_id, amount=amount,
                paid_on=paid_on, payer_note=note[:300], submitted_by=user,
            )
    except IntegrityError:
        raise ClientException("This transaction ID has already been used for a payment.")
    company = Company.objects.get(pk=invoice.company_id)
    tell_owners(
        f"Payment to check: {company.name}, {money(amount)}",
        f"""{company.name} says it paid invoice {invoice.number} ({money(invoice.amount)}).

Method: {submission.get_method_display()}{f" ({account.label})" if account else ""}
Transaction ID: {transaction_id}
Amount: {money(amount)}
Paid on: {paid_on:%d %b %Y}
{f"Note: {note}" if note else ""}

Check it and approve or reject it in the owner console: {emails.panel_link("/owner")}
""",
    )
    return submission


def approve_payment(submission, owner, note=""):
    from .models import PaymentSubmission

    with transaction.atomic(), all_companies():
        submission = PaymentSubmission.all_companies.select_for_update().get(pk=submission.pk)
        if submission.status != PaymentSubmission.Status.PENDING:
            raise ClientException("This payment has already been checked.")
        submission.status = PaymentSubmission.Status.APPROVED
        submission.reviewed_by, submission.reviewed_at, submission.review_note = owner, timezone.now(), note[:300]
        submission.save(update_fields=["status", "reviewed_by", "reviewed_at", "review_note"])
        reference = f"{submission.get_method_display()} {submission.transaction_id}"
        mark_paid(submission.invoice, Invoice.Via.TRANSFER, reference)
    return submission


def reject_payment(submission, owner, note):
    from .models import PaymentSubmission

    note = (note or "").strip()
    if not note:
        raise ClientException("Say why, so the customer can fix it.")
    with transaction.atomic(), all_companies():
        submission = PaymentSubmission.all_companies.select_for_update().select_related("invoice").get(pk=submission.pk)
        if submission.status != PaymentSubmission.Status.PENDING:
            raise ClientException("This payment has already been checked.")
        submission.status = PaymentSubmission.Status.REJECTED
        submission.reviewed_by, submission.reviewed_at, submission.review_note = owner, timezone.now(), note[:300]
        submission.save(update_fields=["status", "reviewed_by", "reviewed_at", "review_note"])
        company = Company.objects.get(pk=submission.company_id)
    tell_admins(
        company,
        f"We couldn't confirm your payment for {submission.invoice.number}",
        f"""Hello,

We couldn't confirm the payment you sent for invoice {submission.invoice.number}
(transaction ID {submission.transaction_id}, {money(submission.amount)}).

Reason: {note}

Please check it and send the details again under Billing: {emails.panel_link("/billing")}
{SIGN_OFF}""",
    )
    return submission


# ── Overdue invoices ──────────────────────────────────────────────────────


def chase_overdue(today=None):
    """Reminds companies about overdue invoices. After the last reminder an
    unpaid renewal pauses the company; an unpaid new plan or upgrade is just
    cancelled, since nothing was lost by not paying it."""
    today = today or business_date()
    reminder_days = settings.INVOICE_REMINDER_DAYS
    paused = []
    with all_companies():
        overdue = list(
            Invoice.all_companies.filter(status=Invoice.Status.UNPAID, due_on__lt=today).select_related("company")
        )
    for invoice in overdue:
        company = invoice.company
        late = (today - invoice.due_on).days
        if late > reminder_days[-1]:
            if invoice.kind == Invoice.Kind.RENEWAL:
                if company.status == Company.Status.ACTIVE:
                    company.status = Company.Status.SUSPENDED
                    company.suspension_reason = "UNPAID"
                    company.ended_at = timezone.now()
                    company.save(update_fields=["status", "suspension_reason", "ended_at", "updated_at"])
                    paused.append(company)
            else:
                Invoice.all_companies.filter(pk=invoice.pk).update(status=Invoice.Status.VOID)
            continue
        due_reminders = sum(1 for day in reminder_days if late >= day)
        if due_reminders <= invoice.reminders_sent:
            continue
        Invoice.all_companies.filter(pk=invoice.pk).update(reminders_sent=due_reminders)
        last = due_reminders == len(reminder_days)
        if invoice.kind == Invoice.Kind.RENEWAL:
            warning = (
                "Please pay it today. If it stays unpaid, your company's account will be paused tomorrow."
                if last else "Please pay it soon to keep your team working without interruption."
            )
        else:
            warning = "If it stays unpaid it will be cancelled, and you can ask for a new one under Billing."
        tell_admins(
            company,
            f"Reminder: Metaboxsoft SalesTracker invoice {invoice.number} is overdue",
            f"""Hello,

Invoice {invoice.number} for {money(invoice.amount)} was due on {invoice.due_on:%d %b %Y} and is still unpaid.

{warning}

Pay under Billing in the web panel: {emails.panel_link("/billing")}
{SIGN_OFF}""",
        )
    return paused


# ── Stopping, and deleting what is left ───────────────────────────────────


def end_cancelled(today=None):
    """Companies that cancelled stop the day after their paid period."""
    today = today or business_date()
    ended = []
    for company in Company.objects.filter(status=Company.Status.ACTIVE, cancel_at_period_end=True, paid_until__lt=today):
        company.status = Company.Status.CANCELLED
        company.ended_at = timezone.now()
        company.save(update_fields=["status", "ended_at", "updated_at"])
        ended.append(company)
    return ended


def _ended_on(company, today):
    if company.status == Company.Status.TRIAL and company.trial_ends_at:
        return company.trial_ends_at.astimezone(timezone.get_current_timezone()).date()
    return company.ended_at.date() if company.ended_at else today


def schedule_deletions(today=None):
    """Every company that has stopped gets a deletion date, once."""
    today = today or business_date()
    scheduled = []
    for company in Company.objects.filter(delete_data_on__isnull=True).exclude(status=Company.Status.ACTIVE):
        if company.blocked_reason() is None:
            continue
        if company.ended_at is None:
            company.ended_at = timezone.now()
        company.delete_data_on = max(today, _ended_on(company, today)) + timedelta(days=settings.DATA_RETENTION_DAYS)
        company.deletion_notices_sent = 0
        company.save(update_fields=["ended_at", "delete_data_on", "deletion_notices_sent", "updated_at"])
        scheduled.append(company)
    return scheduled


def send_deletion_notices(today=None):
    today = today or business_date()
    notice_days = sorted(settings.DELETION_NOTICE_DAYS, reverse=True)
    told = []
    for company in Company.objects.filter(delete_data_on__isnull=False):
        days_left = (company.delete_data_on - today).days
        due = sum(1 for day in notice_days if days_left <= day)
        if due <= company.deletion_notices_sent or days_left < 0:
            continue
        company.deletion_notices_sent = due
        company.save(update_fields=["deletion_notices_sent", "updated_at"])
        when = "tomorrow" if days_left <= 1 else f"in {days_left} days"
        tell_admins(
            company,
            f"{company.name}'s SalesTracker data will be deleted {when}",
            f"""Hello,

{company.name}'s Metaboxsoft SalesTracker account has stopped, and all of its
data (people, outlets, orders, visits, attendance, photos) will be deleted for
good on {company.delete_data_on:%d %b %Y}.

To keep it, choose a plan and pay under Billing: {emails.panel_link("/billing")}

To keep a copy instead, an admin can download everything from the same page.
{SIGN_OFF}""",
        )
        told.append(company)
    return told


def delete_due(today=None):
    from tenancy.purge import purge_company

    today = today or business_date()
    deleted = []
    for company in list(Company.objects.filter(delete_data_on__lte=today)):
        if company.blocked_reason() is None:
            # It came back without the date being cleared; never delete a working company.
            company.delete_data_on = None
            company.save(update_fields=["delete_data_on", "updated_at"])
            continue
        deleted.append(purge_company(company, reason="Retention period ended"))
    return deleted


def run_billing(today=None):
    today = today or business_date()
    issue_due_renewals(today)
    chase_overdue(today)
    end_cancelled(today)
    schedule_deletions(today)
    send_deletion_notices(today)
    delete_due(today)
