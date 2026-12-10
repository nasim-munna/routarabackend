"""Monthly invoices, overdue reminders and pausing, and paying online through
SSLCommerz without ever trusting what is posted to us."""

import json
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.core import mail
from django.core.management import call_command
from rest_framework.test import APIClient

from billing import sslcommerz
from billing.models import Invoice, Payment
from billing.services import add_month, run_billing
from common.dates import business_date
from common.roles import Role
from tenancy.context import all_companies, use_company
from tenancy.models import Company
from users.models import User

pytestmark = pytest.mark.django_db

PASSWORD = "pass-word-1"


def body(response):
    return json.loads(response.content)


def token_client(email):
    data = body(APIClient().post("/api/v1/auth/login", {"email": email, "password": PASSWORD}, format="json"))["data"]
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {data['accessToken']}")
    return client


@pytest.fixture
def owner(monkeypatch):
    monkeypatch.setenv("ROUTARA_OWNER_PASSWORD", PASSWORD)
    call_command("create_owner", "me@routara.test")
    return token_client("me@routara.test")


@pytest.fixture
def customer():
    company = Company.objects.create(name="Paying Co", slug="paying", status=Company.Status.TRIAL, plan=Company.Plan.STARTER)
    with use_company(company):
        User.objects.create_user(email="admin@paying.test", password=PASSWORD, role=Role.SUPER_ADMIN, phone="01711111111")
        for number in range(3):
            User.objects.create_user(email=f"rep{number}@paying.test", password=PASSWORD, role=Role.EMPLOYEE)
    return company


def invoices(company):
    with all_companies():
        return list(Invoice.all_companies.filter(company=company).order_by("period_start"))


def test_marking_as_paying_issues_the_first_invoice(owner, customer, django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        assert owner.post(f"/api/v1/owner/companies/{customer.id}/activate", {}, format="json").status_code == 200

    [invoice] = invoices(customer)
    assert (invoice.field_users, invoice.unit_price, invoice.amount) == (3, Decimal("450.00"), Decimal("1350.00"))
    assert invoice.due_on == business_date() + timedelta(days=7)
    customer.refresh_from_db()
    assert customer.next_invoice_on == add_month(business_date())
    assert any(invoice.number in message.subject and message.to == ["admin@paying.test"] for message in mail.outbox)


def test_one_invoice_a_month_and_never_twice(owner, customer):
    owner.post(f"/api/v1/owner/companies/{customer.id}/activate", {}, format="json")
    next_month = add_month(business_date())

    run_billing(today=next_month)
    run_billing(today=next_month)
    assert [invoice.period_start for invoice in invoices(customer)] == [business_date(), next_month]


def test_owner_price_applies_to_later_invoices(owner, customer):
    owner.patch(f"/api/v1/owner/companies/{customer.id}", {"pricePerFieldUser": "300.00"}, format="json")
    owner.post(f"/api/v1/owner/companies/{customer.id}/activate", {}, format="json")
    assert invoices(customer)[0].amount == Decimal("900.00")


def test_overdue_invoice_reminds_then_pauses_then_payment_reopens(owner, customer, django_capture_on_commit_callbacks):
    owner.post(f"/api/v1/owner/companies/{customer.id}/activate", {}, format="json")
    invoice = invoices(customer)[0]
    admin = token_client("admin@paying.test")

    reminders = []
    for late in (1, 2, 5, 10):
        mail.outbox.clear()
        with django_capture_on_commit_callbacks(execute=True):
            run_billing(today=invoice.due_on + timedelta(days=late))
        reminders.append(sum("Reminder" in message.subject for message in mail.outbox))
    assert reminders == [1, 0, 1, 1]
    assert admin.get("/api/v1/outlet-channels").status_code == 200

    run_billing(today=invoice.due_on + timedelta(days=11))
    stopped = admin.get("/api/v1/outlet-channels")
    assert stopped.status_code == 402 and "overdue" in body(stopped)["message"]
    # Billing stays open so the invoice can still be paid.
    assert body(admin.get("/api/v1/billing"))["data"]["invoices"][0]["status"] == "UNPAID"

    paid = owner.post(f"/api/v1/owner/invoices/{invoice.id}/mark-paid", {"reference": "Bank TT 4471"}, format="json")
    assert paid.status_code == 200 and body(paid)["data"]["paidVia"] == "Recorded by Metaboxsoft"
    assert admin.get("/api/v1/outlet-channels").status_code == 200


def test_payment_doesnt_lift_a_suspension_the_owner_chose(owner, customer):
    owner.post(f"/api/v1/owner/companies/{customer.id}/activate", {}, format="json")
    owner.post(f"/api/v1/owner/companies/{customer.id}/suspend", {}, format="json")
    owner.post(f"/api/v1/owner/invoices/{invoices(customer)[0].id}/mark-paid", {}, format="json")
    customer.refresh_from_db()
    assert customer.status == Company.Status.SUSPENDED


def test_companies_only_see_their_own_invoices(owner, customer):
    owner.post(f"/api/v1/owner/companies/{customer.id}/activate", {}, format="json")
    other_admin = User.objects.create_user(email="admin@main.test", password=PASSWORD, role=Role.SUPER_ADMIN)
    client = APIClient()
    client.force_authenticate(other_admin)

    assert body(client.get("/api/v1/billing"))["data"]["invoices"] == []
    assert client.get(f"/api/v1/billing/invoices/{invoices(customer)[0].id}").status_code == 404
    rep = APIClient()
    with all_companies():
        rep.force_authenticate(User.objects.get(email="rep0@paying.test"))
    assert rep.get("/api/v1/billing").status_code == 403


@pytest.fixture
def gateway(settings, monkeypatch):
    settings.SSLCOMMERZ_STORE_ID = "test-store"
    settings.SSLCOMMERZ_STORE_PASSWORD = "test-store-key"
    calls = {"session": [], "validation": {}}

    def fake_post(url, fields):
        calls["session"].append(fields)
        return {"status": "SUCCESS", "GatewayPageURL": "https://sandbox.sslcommerz.com/pay/abc", "sessionkey": "S1"}

    def fake_get(url):
        return calls["validation"]

    monkeypatch.setattr(sslcommerz, "_post", fake_post)
    monkeypatch.setattr(sslcommerz, "_get", fake_get)
    return calls


def start_payment(owner, customer):
    owner.post(f"/api/v1/owner/companies/{customer.id}/activate", {}, format="json")
    invoice = invoices(customer)[0]
    response = token_client("admin@paying.test").post(f"/api/v1/billing/invoices/{invoice.id}/pay", {}, format="json")
    assert response.status_code == 200, response.content
    assert body(response)["data"]["url"] == "https://sandbox.sslcommerz.com/pay/abc"
    with all_companies():
        return invoice, Payment.all_companies.get(invoice=invoice)


def test_online_payment_is_checked_with_sslcommerz_before_counting(owner, customer, gateway):
    invoice, payment = start_payment(owner, customer)
    assert gateway["session"][0]["total_amount"] == "1350.00" and gateway["session"][0]["currency"] == "BDT"

    gateway["validation"] = {"status": "VALID", "tran_id": payment.tran_id, "amount": "1350.00", "currency": "BDT", "bank_tran_id": "B123"}
    back = APIClient().post("/api/v1/billing/sslcommerz/return/success", {"tran_id": payment.tran_id, "val_id": "V1"})
    assert back.status_code == 302 and back["Location"].endswith("/billing?payment=success")

    invoice.refresh_from_db()
    assert (invoice.status, invoice.paid_via, invoice.payment_reference) == ("PAID", "SSLCOMMERZ", "B123")
    # SSLCommerz's own notice arriving afterwards changes nothing.
    assert APIClient().post("/api/v1/billing/sslcommerz/ipn", {"tran_id": payment.tran_id, "val_id": "V1"}).status_code == 200
    invoice.refresh_from_db()
    assert invoice.status == "PAID"


@pytest.mark.parametrize(
    "validation",
    [
        {"status": "INVALID_TRANSACTION"},
        {"status": "VALID", "amount": "1.00", "currency": "BDT"},
        {"status": "VALID", "amount": "1350.00", "currency": "USD"},
    ],
)
def test_a_forged_or_wrong_payment_is_not_counted(owner, customer, gateway, validation):
    invoice, payment = start_payment(owner, customer)
    gateway["validation"] = {"tran_id": payment.tran_id, **validation}

    back = APIClient().post("/api/v1/billing/sslcommerz/return/success", {"tran_id": payment.tran_id, "val_id": "V1", "status": "VALID"})
    assert back["Location"].endswith("/billing?payment=pending")
    invoice.refresh_from_db()
    assert invoice.status == "UNPAID"


def test_online_payment_is_off_without_a_store():
    company_admin = User.objects.create_user(email="a@main.test", password=PASSWORD, role=Role.SUPER_ADMIN)
    invoice = Invoice.objects.create(
        period_start=date(2026, 11, 1), period_end=date(2026, 11, 30), field_users=1, unit_price="450", amount="450",
        issued_on=date(2026, 11, 1), due_on=date(2026, 11, 8),
    )
    client = APIClient()
    client.force_authenticate(company_admin)
    assert body(client.get("/api/v1/billing"))["data"]["onlinePayment"] is False
    assert client.post(f"/api/v1/billing/invoices/{invoice.id}/pay", {}, format="json").status_code == 400


def test_add_month_keeps_to_real_dates():
    assert add_month(date(2026, 1, 31)) == date(2026, 2, 28)
    assert add_month(date(2026, 12, 15)) == date(2027, 1, 15)
