"""Monthly invoices, payments and overdue reminders.

A company is billed once it is marked as paying: an invoice straight away,
then one every month from that date, for its field users at its price. An
unpaid invoice gets reminders after the due date and, after the last one, the
company is paused until it pays."""

import calendar
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from common import emails
from common.dates import business_date
from common.roles import Role
from tenancy.context import all_companies, use_company
from tenancy.models import Company

from .models import Invoice


def add_month(day):
    month = day.month % 12 + 1
    year = day.year + (day.month == 12)
    return day.replace(year=year, month=month, day=min(day.day, calendar.monthrange(year, month)[1]))


def _admin_emails(company):
    from users.models import User

    with all_companies():
        return list(
            User.objects.filter(company=company, is_deleted=False, role__in=(Role.SUPER_ADMIN, Role.ADMIN))
            .values_list("email", flat=True)
        )


def _tell_admins(company, subject, text):
    for email in _admin_emails(company):
        emails.send(email, subject, text)


def money(value):
    return f"৳{value:,.2f}"


def issue_invoice(company, period_start, today=None):
    """The invoice for the month starting `period_start`. Issuing twice for the
    same month returns the first one."""
    today = today or business_date()
    with use_company(company):
        existing = Invoice.objects.filter(period_start=period_start).first()
        if existing:
            return existing
        users = max(1, company.field_user_count())
        price = company.monthly_price()
        invoice = Invoice.objects.create(
            period_start=period_start,
            period_end=add_month(period_start) - timedelta(days=1),
            field_users=users,
            unit_price=price,
            amount=price * users,
            issued_on=today,
            due_on=today + timedelta(days=settings.INVOICE_DUE_DAYS),
        )
    _tell_admins(
        company,
        f"Metaboxsoft SalesTracker invoice {invoice.number} for {company.name}",
        f"""Hello,

Your Metaboxsoft SalesTracker invoice {invoice.number} is ready.

Period: {invoice.period_start:%d %b %Y} to {invoice.period_end:%d %b %Y}
Field users: {invoice.field_users} at {money(invoice.unit_price)} each
Amount due: {money(invoice.amount)}
Due by: {invoice.due_on:%d %b %Y}

View and pay it under Billing in the web panel: {emails.panel_link("/billing")}

The Metaboxsoft team
""",
    )
    return invoice


def start_billing(company, today=None):
    """Called when a company becomes paying: bill from today, once."""
    today = today or business_date()
    if company.next_invoice_on is None:
        company.next_invoice_on = today
        company.save(update_fields=["next_invoice_on", "updated_at"])
    issue_due_invoices(today, companies=[company])


def issue_due_invoices(today=None, companies=None):
    today = today or business_date()
    if companies is None:
        companies = Company.objects.filter(status=Company.Status.ACTIVE, next_invoice_on__lte=today)
    issued = []
    for company in companies:
        while company.next_invoice_on and company.next_invoice_on <= today:
            issued.append(issue_invoice(company, company.next_invoice_on, today))
            company.next_invoice_on = add_month(company.next_invoice_on)
        company.save(update_fields=["next_invoice_on", "updated_at"])
    return issued


def mark_paid(invoice, via, reference=""):
    """Records the payment and, if the company was paused for not paying and
    owes nothing else overdue, opens it again."""
    with transaction.atomic(), all_companies():
        invoice = Invoice.all_companies.select_for_update().get(pk=invoice.pk)
        if invoice.status == Invoice.Status.PAID:
            return invoice
        invoice.status = Invoice.Status.PAID
        invoice.paid_at = timezone.now()
        invoice.paid_via = via
        invoice.payment_reference = reference[:120]
        invoice.save(update_fields=["status", "paid_at", "paid_via", "payment_reference"])

        company = Company.objects.select_for_update().get(pk=invoice.company_id)
        still_overdue = Invoice.all_companies.filter(
            company=company, status=Invoice.Status.UNPAID, due_on__lt=business_date()
        ).exists()
        if company.suspension_reason == "UNPAID" and not still_overdue:
            company.status = Company.Status.ACTIVE
            company.suspension_reason = ""
            company.save(update_fields=["status", "suspension_reason", "updated_at"])

    _tell_admins(
        company,
        f"Payment received for {invoice.number}",
        f"""Hello,

Thank you. We've received {money(invoice.amount)} for invoice {invoice.number} ({invoice.period_start:%d %b %Y} to {invoice.period_end:%d %b %Y}).

The Metaboxsoft team
""",
    )
    return invoice


def chase_overdue(today=None):
    """Reminds companies about overdue invoices, and pauses those still unpaid
    after the last reminder."""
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
        due_reminders = sum(1 for day in reminder_days if late >= day)
        if due_reminders > invoice.reminders_sent:
            invoice.reminders_sent = due_reminders
            Invoice.all_companies.filter(pk=invoice.pk).update(reminders_sent=due_reminders)
            last = due_reminders == len(reminder_days)
            _tell_admins(
                company,
                f"Reminder: Metaboxsoft SalesTracker invoice {invoice.number} is overdue",
                f"""Hello,

Invoice {invoice.number} for {money(invoice.amount)} was due on {invoice.due_on:%d %b %Y} and is still unpaid.

{"Please pay it today. If it stays unpaid, your company's Metaboxsoft SalesTracker account will be paused tomorrow." if last else "Please pay it soon to keep your team working without interruption."}

Pay under Billing in the web panel: {emails.panel_link("/billing")}

The Metaboxsoft team
""",
            )
        if late > reminder_days[-1] and company.status != Company.Status.SUSPENDED:
            company.status = Company.Status.SUSPENDED
            company.suspension_reason = "UNPAID"
            company.save(update_fields=["status", "suspension_reason", "updated_at"])
            paused.append(company)
    return paused


def run_billing(today=None):
    today = today or business_date()
    issue_due_invoices(today)
    chase_overdue(today)
