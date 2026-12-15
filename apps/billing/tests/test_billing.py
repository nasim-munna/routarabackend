"""Plans, invoices, payments by transaction ID, renewals, upgrades and
downgrades, module access, and deleting a stopped company's data."""

import io
import json
import zipfile
from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.core import mail
from django.core.management import call_command
from rest_framework.test import APIClient

from billing import services, sslcommerz
from billing.modules import MODULES
from billing.models import Invoice, Payment, PaymentAccount, PaymentSubmission, Plan
from billing.services import add_month, run_billing
from common.dates import business_date
from common.roles import Role
from tenancy.context import all_companies, use_company
from tenancy.models import Company
from users.models import User

pytestmark = pytest.mark.django_db

PASSWORD = "pass-word-1"
D = date(2026, 12, 1)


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


def make_company(slug, reps=3):
    company = Company.objects.create(name=f"{slug.title()} Co", slug=slug, status=Company.Status.TRIAL)
    with use_company(company):
        User.objects.create_user(email=f"admin@{slug}.test", password=PASSWORD, role=Role.SUPER_ADMIN, phone="01711111111")
        for number in range(reps):
            User.objects.create_user(email=f"rep{number}@{slug}.test", password=PASSWORD, role=Role.EMPLOYEE)
    return company


@pytest.fixture
def customer():
    return make_company("paying")


@pytest.fixture
def admin(customer):
    return token_client("admin@paying.test")


def plan(code):
    return Plan.objects.get(code=code)


def invoices(company):
    with all_companies():
        return list(Invoice.all_companies.filter(company=company).order_by("id"))


def fresh(company):
    return Company.objects.select_related("plan", "pending_plan").get(pk=company.pk)


def paid_plan(company, code="growth", cycle="MONTHLY", today=D):
    invoice = services.subscribe(fresh(company), plan(code), cycle, today)
    services.mark_paid(invoice, Invoice.Via.MANUAL, "test", today=today)
    return fresh(company)


# ── Plans ─────────────────────────────────────────────────────────────────


def test_starting_plans_exist_and_owner_manages_them(owner):
    plans = body(owner.get("/api/v1/owner/plans"))["data"]
    assert [p["code"] for p in plans["plans"]] == ["starter", "growth", "enterprise"]
    assert {m["code"] for m in plans["modules"]} >= {"distribution", "reports", "targets"}

    made = owner.post("/api/v1/owner/plans", {"name": "Pharma Special", "pricePerUser": "380", "modules": ["reports", "nonsense"]}, format="json")
    assert made.status_code == 400  # unknown module
    made = owner.post("/api/v1/owner/plans", {"name": "Pharma Special", "pricePerUser": "380", "modules": ["targets", "reports"], "isPublic": False}, format="json")
    assert made.status_code == 201, made.content
    data = body(made)["data"]
    assert data["code"] == "pharma-special" and data["modules"] == ["reports", "targets"]

    changed = owner.patch(f"/api/v1/owner/plans/{data['id']}", {"pricePerUser": "390", "maxFieldUsers": 20}, format="json")
    assert body(changed)["data"]["pricePerUser"] == "390.00"
    assert owner.delete(f"/api/v1/owner/plans/{data['id']}").status_code == 200
    assert not Plan.objects.filter(pk=data["id"]).exists()


def test_a_used_plan_is_turned_off_not_deleted(owner, customer):
    paid_plan(customer, "starter")
    response = owner.delete(f"/api/v1/owner/plans/{plan('starter').id}")
    assert body(response)["data"]["isActive"] is False
    assert fresh(customer).plan.code == "starter"


def test_only_the_owner_manages_plans(admin):
    assert admin.get("/api/v1/owner/plans").status_code == 403
    assert admin.post("/api/v1/owner/plans", {"name": "Free", "pricePerUser": "0"}, format="json").status_code == 403


# ── Subscribing and paying by transaction ID ──────────────────────────────


def test_choose_plan_pay_and_get_approved(owner, customer, admin, django_capture_on_commit_callbacks):
    account = PaymentAccount.objects.create(method="BKASH", label="bKash merchant", details="01700000000")
    page = body(admin.get("/api/v1/billing"))["data"]
    assert page["subscription"]["plan"] is None and page["subscription"]["status"] == "TRIAL"
    assert [a["label"] for a in page["accounts"]] == ["bKash merchant"]
    assert len(page["subscription"]["modules"]) == 6  # the trial has everything

    with django_capture_on_commit_callbacks(execute=True):
        chosen = admin.post("/api/v1/billing/plan", {"plan": plan("growth").id, "cycle": "YEARLY"}, format="json")
    assert chosen.status_code == 200, chosen.content
    invoice = body(chosen)["data"]["invoice"]
    assert invoice["amount"] == "12000.00"  # 400 × 3 reps × 10 months for a year
    assert "INV-" in mail.outbox[-1].subject
    assert fresh(customer).status == "TRIAL"  # nothing changes until it's paid

    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        sent = admin.post(f"/api/v1/billing/invoices/{invoice['id']}/payments", {
            "method": "BKASH", "account": account.id, "transactionId": "8N7A6D5C4B", "amount": "12000", "paidOn": str(business_date()),
        }, format="json")
    assert sent.status_code == 201, sent.content
    assert mail.outbox[0].to == ["me@routara.test"] and "8N7A6D5C4B" in mail.outbox[0].body

    again = admin.post(f"/api/v1/billing/invoices/{invoice['id']}/payments", {
        "method": "BKASH", "transactionId": "OTHER1234", "amount": "12000", "paidOn": str(business_date()),
    }, format="json")
    assert again.status_code == 400  # one waiting payment per invoice

    waiting = body(owner.get("/api/v1/owner/payments?status=PENDING"))["data"]
    assert len(waiting) == 1 and waiting[0]["company"]["name"] == "Paying Co"
    approved = owner.post(f"/api/v1/owner/payments/{waiting[0]['id']}/approve", {}, format="json")
    assert approved.status_code == 200, approved.content

    company = fresh(customer)
    today = business_date()
    assert (company.status, company.plan.code, company.billing_cycle) == ("ACTIVE", "growth", "YEARLY")
    assert company.paid_until == services.period_end(today, "YEARLY")
    assert company.trial_ends_at is None
    assert company.modules() == ["reports", "targets", "offers", "team", "gps_alerts"]
    paid = invoices(customer)[0]
    assert (paid.status, paid.paid_via, paid.payment_reference) == ("PAID", "TRANSFER", "bKash 8N7A6D5C4B")


def test_a_rejected_payment_says_why_and_can_be_sent_again(owner, customer, admin, django_capture_on_commit_callbacks):
    invoice = services.subscribe(fresh(customer), plan("starter"), "MONTHLY")
    payload = {"method": "NAGAD", "transactionId": "NG12345", "amount": "900", "paidOn": str(business_date())}
    admin.post(f"/api/v1/billing/invoices/{invoice.id}/payments", payload, format="json")
    with all_companies():
        submission = PaymentSubmission.all_companies.get()

    assert owner.post(f"/api/v1/owner/payments/{submission.id}/reject", {}, format="json").status_code == 400  # needs a reason
    with django_capture_on_commit_callbacks(execute=True):
        owner.post(f"/api/v1/owner/payments/{submission.id}/reject", {"note": "No such transaction"}, format="json")
    assert "No such transaction" in mail.outbox[-1].body and mail.outbox[-1].to == ["admin@paying.test"]
    assert invoices(customer)[0].status == "UNPAID"

    # The same transaction ID may be sent again once rejected.
    assert admin.post(f"/api/v1/billing/invoices/{invoice.id}/payments", payload, format="json").status_code == 201


def test_one_transaction_cant_pay_twice_even_across_companies(customer, admin):
    make_company("other")
    other_invoice = services.subscribe(fresh(Company.objects.get(slug="other")), plan("starter"), "MONTHLY")
    other = token_client("admin@other.test")
    payload = {"method": "BKASH", "transactionId": "SAMEID99", "amount": "900", "paidOn": str(business_date())}
    assert other.post(f"/api/v1/billing/invoices/{other_invoice.id}/payments", payload, format="json").status_code == 201

    invoice = services.subscribe(fresh(customer), plan("starter"), "MONTHLY")
    response = admin.post(f"/api/v1/billing/invoices/{invoice.id}/payments", payload, format="json")
    assert response.status_code == 400 and "already been used" in body(response)["message"]


def test_a_plan_too_small_for_the_team_is_refused(customer, admin):
    small = Plan.objects.create(code="tiny", name="Tiny", price_per_user="100", max_field_users=2)
    response = admin.post("/api/v1/billing/plan", {"plan": small.id}, format="json")
    assert response.status_code == 400 and "up to 2" in body(response)["message"]


def test_plan_limit_stops_extra_field_users(customer, admin):
    paid_plan(customer, "starter")
    with use_company(customer):
        for number in range(3, 10):
            User.objects.create_user(email=f"rep{number}@paying.test", password=PASSWORD, role=Role.EMPLOYEE)
    response = admin.post("/api/v1/user/create/employee", {
        "email": "rep10@paying.test", "password": PASSWORD, "confirmPassword": PASSWORD, "firstName": "Ten", "phone": "01700000010",
    }, format="json")
    assert response.status_code == 400 and "allows 10" in body(response)["message"]


# ── Upgrades, downgrades, renewals ────────────────────────────────────────


def test_upgrade_charges_the_difference_for_the_days_left_and_switches_once_paid(customer):
    company = paid_plan(customer, "starter")  # 1 Dec to 31 Dec
    assert company.paid_until == date(2026, 12, 31)

    upgrade = services.change_plan(company, plan("growth"), "MONTHLY", today=date(2026, 12, 17))
    # (400 − 300) × 3 reps × 15 of 31 days
    assert upgrade.kind == "UPGRADE" and upgrade.amount == Decimal("145")
    assert fresh(customer).plan.code == "starter"

    services.mark_paid(upgrade, Invoice.Via.MANUAL, today=date(2026, 12, 17))
    company = fresh(customer)
    assert company.plan.code == "growth" and company.paid_until == date(2026, 12, 31)


def test_downgrade_waits_for_the_renewal(customer):
    company = paid_plan(customer, "growth")
    assert services.change_plan(company, plan("starter"), "MONTHLY", today=date(2026, 12, 10)) is None
    company = fresh(customer)
    assert company.plan.code == "growth" and company.pending_plan.code == "starter"

    renewal = services.issue_renewal(company, today=date(2026, 12, 24))
    assert (renewal.plan.code, renewal.amount, renewal.period_start, renewal.due_on) == ("starter", Decimal("900"), date(2027, 1, 1), date(2027, 1, 1))
    services.mark_paid(renewal, Invoice.Via.MANUAL, today=date(2026, 12, 28))
    company = fresh(customer)
    assert (company.plan.code, company.pending_plan, company.paid_until) == ("starter", None, date(2027, 1, 31))


def test_changing_back_cancels_the_planned_change(customer):
    company = paid_plan(customer, "growth")
    services.change_plan(company, plan("starter"), "MONTHLY", today=D)
    services.change_plan(fresh(customer), plan("growth"), "MONTHLY", today=D)
    assert fresh(customer).pending_plan is None


def test_renewal_reminders_then_pause_then_payment_reopens(customer, django_capture_on_commit_callbacks):
    company = paid_plan(customer, "growth")
    assert run_billing(date(2026, 12, 23)) is None and invoices(customer)[-1].kind == "SUBSCRIBE"  # too early
    run_billing(date(2026, 12, 24))
    renewal = invoices(customer)[-1]
    assert (renewal.kind, renewal.due_on) == ("RENEWAL", date(2027, 1, 1))
    run_billing(date(2026, 12, 25))
    assert len(invoices(customer)) == 2  # never twice

    with django_capture_on_commit_callbacks(execute=True):
        run_billing(date(2027, 1, 2))
    assert "overdue" in mail.outbox[-1].subject
    run_billing(date(2027, 1, 11))  # the last reminder
    assert fresh(customer).status == "ACTIVE"
    run_billing(date(2027, 1, 12))
    company = fresh(customer)
    assert (company.status, company.blocked_reason()) == ("SUSPENDED", "UNPAID")

    services.mark_paid(renewal, Invoice.Via.MANUAL, today=date(2027, 1, 14))
    company = fresh(customer)
    assert company.status == "ACTIVE" and company.paid_until == date(2027, 1, 31) and company.delete_data_on is None


def test_an_unpaid_new_plan_is_dropped_not_a_reason_to_pause(customer):
    customer.trial_ends_at = None
    customer.save()
    services.subscribe(fresh(customer), plan("growth"), "MONTHLY", today=D)
    run_billing(D + timedelta(days=30))
    assert invoices(customer)[0].status == "VOID"
    assert fresh(customer).status == "TRIAL"


def test_owner_price_applies_to_later_invoices(owner, customer):
    company = paid_plan(customer, "growth")
    owner.patch(f"/api/v1/owner/companies/{customer.id}", {"pricePerFieldUser": "250"}, format="json")
    renewal = services.issue_renewal(fresh(customer), today=date(2026, 12, 25))
    assert renewal.unit_price == Decimal("250") and renewal.amount == Decimal("750")
    assert invoices(customer)[0].unit_price == Decimal("400")


def test_owner_sets_a_plan_and_marks_it_paid(owner, customer):
    response = owner.post(f"/api/v1/owner/companies/{customer.id}/plan",
                          {"plan": plan("enterprise").id, "cycle": "MONTHLY", "markPaid": True, "reference": "cash"}, format="json")
    assert response.status_code == 200, response.content
    data = body(response)["data"]
    assert data["status"] == "ACTIVE" and data["plan"]["name"] == "Enterprise"
    assert invoices(customer)[0].payment_reference == "cash"


# ── Module access ─────────────────────────────────────────────────────────


def test_modules_outside_the_plan_are_closed(customer, admin):
    assert admin.get("/api/v1/offers").status_code == 200  # trial: everything
    paid_plan(customer, "starter")
    closed = admin.get("/api/v1/targets")
    assert closed.status_code == 403 and "Targets isn't in your plan" in body(closed)["message"]
    assert admin.get("/api/v1/offers").status_code == 403
    assert admin.get("/api/v1/stock").status_code == 403
    assert admin.get("/api/v1/reports/sales").status_code == 403
    assert admin.get("/api/v1/leave-requests").status_code == 200  # in Starter
    assert admin.get("/api/v1/outlets").status_code == 200  # every plan
    assert admin.get("/api/v1/billing").status_code == 200


def test_module_paths():
    from billing.modules import module_for_path

    assert module_for_path("/api/v1/stock") == "distribution"
    assert module_for_path("/api/v1/stock/daily") == "distribution"
    assert module_for_path("/api/v1/reports/stock-summary") == "distribution"
    assert module_for_path("/api/v1/reports/sales") == "reports"
    assert module_for_path("/api/v1/reports/ranking") == "reports"
    assert module_for_path("/api/v1/field/reports/kpi") == "reports"
    assert module_for_path("/api/v1/field/dues") == "distribution"
    assert module_for_path("/api/v1/field/orders") is None
    assert module_for_path("/api/v1/dashboard/overview") is None
    assert module_for_path("/api/v1/stockists") is None


# ── Cancelling, keeping and deleting data ─────────────────────────────────


def test_cancel_runs_to_the_end_of_the_period_and_can_be_undone(customer, admin):
    paid_plan(customer, "growth", today=business_date())
    assert admin.post("/api/v1/billing/cancel", {}, format="json").status_code == 200
    assert fresh(customer).cancel_at_period_end is True
    assert admin.delete("/api/v1/billing/cancel").status_code == 200
    assert fresh(customer).cancel_at_period_end is False


def test_stopped_company_is_warned_then_deleted_but_invoices_stay(customer, settings, django_capture_on_commit_callbacks):
    settings.DATA_RETENTION_DAYS = 90
    company = paid_plan(customer, "starter")
    services.cancel(company, today=date(2026, 12, 10))
    run_billing(date(2027, 1, 1))
    company = fresh(customer)
    assert company.status == "CANCELLED" and company.blocked_reason() == "CANCELLED"
    deletion_day = company.delete_data_on
    assert deletion_day == business_date() + timedelta(days=90) or deletion_day >= date(2027, 4, 1)

    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        run_billing(deletion_day - timedelta(days=30))
        run_billing(deletion_day - timedelta(days=29))
        run_billing(deletion_day - timedelta(days=7))
        run_billing(deletion_day - timedelta(days=1))
    subjects = [m.subject for m in mail.outbox]
    assert subjects == [
        "Paying Co's SalesTracker data will be deleted in 30 days",
        "Paying Co's SalesTracker data will be deleted in 7 days",
        "Paying Co's SalesTracker data will be deleted tomorrow",
    ]

    run_billing(deletion_day)
    company = fresh(customer)
    assert company.data_deleted_at is not None and company.delete_data_on is None
    with all_companies():
        assert not User.objects.filter(company=customer).exists()
    assert len(invoices(customer)) == 1  # Metaboxsoft's books are kept


def test_paying_again_cancels_the_deletion(customer):
    company = paid_plan(customer, "starter")
    company.status, company.suspension_reason = Company.Status.SUSPENDED, ""
    company.save()
    services.schedule_deletions(date(2027, 1, 5))
    assert fresh(customer).delete_data_on is not None

    services.mark_paid(services.subscribe(fresh(customer), plan("starter"), "MONTHLY", date(2027, 1, 6)), Invoice.Via.MANUAL, today=date(2027, 1, 6))
    company = fresh(customer)
    assert company.status == "ACTIVE" and company.delete_data_on is None


def test_ended_trial_is_scheduled_for_deletion(customer, settings):
    from django.utils import timezone

    customer.trial_ends_at = timezone.now() - timedelta(days=2)
    customer.save()
    services.schedule_deletions(business_date())
    assert fresh(customer).delete_data_on == business_date() - timedelta(days=2) + timedelta(days=settings.DATA_RETENTION_DAYS) or \
        fresh(customer).delete_data_on >= business_date() + timedelta(days=settings.DATA_RETENTION_DAYS - 3)


def test_a_working_company_is_never_deleted(customer):
    customer.delete_data_on = date(2020, 1, 1)
    customer.save()
    assert services.delete_due(business_date()) == []
    assert fresh(customer).data_deleted_at is None


def test_purge_removes_a_full_company_and_leaves_others(owner, customer):
    """The showcase company has data in nearly every table."""
    call_command("seed_divisions_districts")
    showcase = make_company("showcase", reps=0)
    call_command("seed_showcase_company", "--company", "showcase", "--confirm-showcase")
    from tenancy.purge import company_models, purge_company

    def rows(company):
        with all_companies():
            return sum(model._base_manager.filter(company=company).count() for model in company_models())

    before_customer = rows(customer)
    assert rows(showcase) > 100
    purge_company(fresh(showcase), reason="test")
    assert rows(showcase) == 0
    assert rows(customer) == before_customer


def test_owner_keeps_data_longer_or_deletes_it_now(owner, customer):
    customer.status = Company.Status.SUSPENDED
    customer.save()
    services.schedule_deletions(business_date())
    day = fresh(customer).delete_data_on
    kept = owner.post(f"/api/v1/owner/companies/{customer.id}/data", {"action": "keep", "days": 30}, format="json")
    assert body(kept)["data"]["deleteDataOn"] == str(day + timedelta(days=30))

    wrong = owner.post(f"/api/v1/owner/companies/{customer.id}/data", {"action": "delete", "confirm": "nope"}, format="json")
    assert wrong.status_code == 400
    done = owner.post(f"/api/v1/owner/companies/{customer.id}/data", {"action": "delete", "confirm": "Paying Co"}, format="json")
    assert done.status_code == 200 and body(done)["data"]["dataDeletedAt"]


def test_admin_downloads_everything(customer, admin):
    response = admin.get("/api/v1/billing/export")
    assert response.status_code == 200
    archive = zipfile.ZipFile(io.BytesIO(b"".join(response.streaming_content)))
    users = archive.read("users/user.csv").decode("utf-8-sig")
    assert "admin@paying.test" in users and "password" not in users.splitlines()[0]
    rep = token_client("rep0@paying.test")
    assert rep.get("/api/v1/billing/export").status_code == 403


# ── Isolation, online payment, dates ──────────────────────────────────────


def test_companies_only_see_their_own_invoices(customer):
    services.subscribe(fresh(customer), plan("starter"), "MONTHLY")
    make_company("other")
    other = token_client("admin@other.test")
    assert body(other.get("/api/v1/billing"))["data"]["invoices"] == []
    assert other.get(f"/api/v1/billing/invoices/{invoices(customer)[0].id}").status_code == 404
    rep = token_client("rep0@paying.test")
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


def start_payment(customer, admin):
    invoice = services.subscribe(fresh(customer), plan("starter"), "MONTHLY")
    response = admin.post(f"/api/v1/billing/invoices/{invoice.id}/pay", {}, format="json")
    assert response.status_code == 200, response.content
    with all_companies():
        return invoice, Payment.all_companies.get(invoice=invoice)


def test_online_payment_is_checked_with_sslcommerz_before_counting(customer, admin, gateway):
    invoice, payment = start_payment(customer, admin)
    assert gateway["session"][0]["total_amount"] == "900.00"
    gateway["validation"] = {"status": "VALID", "tran_id": payment.tran_id, "amount": "900.00", "currency": "BDT", "bank_tran_id": "B123"}
    back = APIClient().post("/api/v1/billing/sslcommerz/return/success", {"tran_id": payment.tran_id, "val_id": "V1"})
    assert back["Location"].endswith("/billing?payment=success")
    invoice.refresh_from_db()
    assert (invoice.status, invoice.paid_via) == ("PAID", "SSLCOMMERZ")
    assert fresh(customer).status == "ACTIVE"


@pytest.mark.parametrize("validation", [{"status": "INVALID_TRANSACTION"}, {"status": "VALID", "amount": "1.00", "currency": "BDT"}])
def test_a_forged_online_payment_is_not_counted(customer, admin, gateway, validation):
    invoice, payment = start_payment(customer, admin)
    gateway["validation"] = {"tran_id": payment.tran_id, **validation}
    back = APIClient().post("/api/v1/billing/sslcommerz/return/success", {"tran_id": payment.tran_id, "val_id": "V1"})
    assert back["Location"].endswith("/billing?payment=pending")
    invoice.refresh_from_db()
    assert invoice.status == "UNPAID"


def test_add_month_keeps_to_real_dates():
    assert add_month(date(2026, 1, 31)) == date(2026, 2, 28)
    assert add_month(date(2026, 12, 15)) == date(2027, 1, 15)
    assert services.period_end(date(2026, 3, 1), "YEARLY") == date(2027, 2, 28)


def test_plan_changes_and_owner_trials_reach_the_company_at_once(owner, customer, admin):
    starter = paid_plan(customer, "starter")
    rep = token_client("rep0@paying.test")
    assert admin.get("/api/v1/offers").status_code == 403
    assert "offers" not in body(rep.get("/api/v1/field/bootstrap"))["data"]["modules"]

    # The owner adds Offers to Starter, and raises its user limit and price.
    starter_plan = plan("starter")
    changed = owner.patch(f"/api/v1/owner/plans/{starter_plan.id}", {
        "modules": [*starter_plan.modules, "offers"], "maxFieldUsers": 2, "pricePerUser": "350",
    }, format="json")
    assert changed.status_code == 200, changed.content
    assert admin.get("/api/v1/offers").status_code == 200
    assert "offers" in body(rep.get("/api/v1/field/bootstrap"))["data"]["modules"]
    assert fresh(starter).user_limit() == 2
    # Taking it away closes it again, for the web panel and the app alike.
    owner.patch(f"/api/v1/owner/plans/{starter_plan.id}", {"modules": starter_plan.modules}, format="json")
    assert rep.get("/api/v1/offers").status_code == 403

    # A two-month trial from the owner opens everything, with no user limit.
    assert owner.post(f"/api/v1/owner/companies/{customer.id}/extend-trial", {"days": 60}, format="json").status_code == 200
    company = fresh(customer)
    assert company.status == Company.Status.TRIAL and company.trial_days_left() >= 59
    assert company.user_limit() is None
    assert admin.get("/api/v1/offers").status_code == 200 and admin.get("/api/v1/stock").status_code != 403
    assert set(body(rep.get("/api/v1/field/bootstrap"))["data"]["modules"]) == set(MODULES)
