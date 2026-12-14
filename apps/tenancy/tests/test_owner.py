"""The platform owner's console, paused companies and plan limits."""

import json
from datetime import timedelta

import pytest
from django.core.management import call_command
from django.utils import timezone
from rest_framework.test import APIClient

from common.roles import Role
from tenancy.context import all_companies, use_company
from tenancy.models import Company, OwnerAction
from trade.models import OutletChannel
from users.models import User

pytestmark = pytest.mark.django_db

PASSWORD = "pass-word-1"


def body(response):
    return json.loads(response.content)


def token_client(email, password=PASSWORD):
    data = body(APIClient().post("/api/v1/auth/login", {"email": email, "password": password}, format="json"))["data"]
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {data['accessToken']}")
    return client


@pytest.fixture
def owner(monkeypatch):
    monkeypatch.setenv("ROUTARA_OWNER_PASSWORD", PASSWORD)
    call_command("create_owner", "me@routara.test")
    with all_companies():
        return User.objects.get(email="me@routara.test")


@pytest.fixture
def client_company():
    company = Company.objects.create(
        name="Client Co", slug="client-co", status=Company.Status.TRIAL,
        trial_ends_at=timezone.now() + timedelta(days=5), field_user_limit=2,
    )
    with use_company(company):
        admin = User.objects.create_user(email="admin@client.test", password=PASSWORD, role=Role.SUPER_ADMIN)
        OutletChannel.objects.create(name="Grocery")
    return company, admin


def test_owner_belongs_to_no_company_and_sees_every_company(owner, client_company):
    assert owner.company_id is None and owner.role == Role.PLATFORM_OWNER
    rows = body(token_client("me@routara.test").get("/api/v1/owner/companies"))["data"]
    client_row = next(row for row in rows if row["name"] == "Client Co")
    assert client_row["trialDaysLeft"] == 5 and client_row["fieldUserLimit"] == 2 and client_row["people"] == 1


def test_owner_console_is_only_for_the_owner(owner, client_company):
    _, admin = client_company
    assert token_client("admin@client.test").get("/api/v1/owner/companies").status_code == 403
    # And the owner can't work inside a company through the company endpoints.
    owner_client = token_client("me@routara.test")
    assert owner_client.get("/api/v1/outlet-channels").status_code == 403
    assert owner_client.post("/api/v1/user/create/admin", {}, format="json").status_code == 403


def test_suspending_stops_the_company_and_activating_lets_it_back(owner, client_company):
    company, _ = client_company
    owner_client = token_client("me@routara.test")
    admin = token_client("admin@client.test")
    assert admin.get("/api/v1/outlet-channels").status_code == 200

    assert owner_client.post(f"/api/v1/owner/companies/{company.id}/suspend", {"note": "Unpaid"}, format="json").status_code == 200
    stopped = admin.get("/api/v1/outlet-channels")
    assert stopped.status_code == 402 and "paused" in body(stopped)["message"]
    # The panel can still say who is signed in and why.
    assert admin.get("/api/v1/user/me").status_code == 200
    assert body(admin.get("/api/v1/company"))["data"]["status"] == "SUSPENDED"

    assert owner_client.post(f"/api/v1/owner/companies/{company.id}/activate", {}, format="json").status_code == 200
    assert admin.get("/api/v1/outlet-channels").status_code == 200
    company.refresh_from_db()
    # Back on its trial, which hadn't ended.
    assert company.status == Company.Status.TRIAL and company.trial_ends_at is not None
    assert list(OwnerAction.objects.filter(company=company).values_list("action", flat=True)) == ["ACTIVATED", "SUSPENDED"]


def test_an_ended_trial_stops_the_company_until_extended(owner, client_company):
    company, _ = client_company
    company.trial_ends_at = timezone.now() - timedelta(minutes=1)
    company.save()
    admin = token_client("admin@client.test")
    assert "trial has ended" in body(admin.get("/api/v1/outlet-channels"))["message"]

    response = token_client("me@routara.test").post(f"/api/v1/owner/companies/{company.id}/extend-trial", {"days": 7}, format="json")
    assert response.status_code == 200 and body(response)["data"]["trialDaysLeft"] == 7
    assert admin.get("/api/v1/outlet-channels").status_code == 200


def test_owner_changes_the_user_limit(owner, client_company):
    company, _ = client_company
    owner_client = token_client("me@routara.test")
    response = owner_client.patch(f"/api/v1/owner/companies/{company.id}", {"fieldUserLimit": 50}, format="json")
    assert response.status_code == 200
    company.refresh_from_db()
    assert (company.field_user_limit, company.user_limit()) == (50, 50)
    assert owner_client.patch(f"/api/v1/owner/companies/{company.id}", {"fieldUserLimit": 0}, format="json").status_code == 400


def test_plan_limit_stops_extra_field_users(client_company):
    company, admin = client_company
    client = APIClient()
    client.force_authenticate(admin)

    def add(role, email):
        return client.post(
            f"/api/v1/user/create/{role}",
            {"firstName": "A", "lastName": "B", "email": email, "password": PASSWORD, "confirmPassword": PASSWORD},
            format="json",
        )

    with use_company(company):
        assert add("employee", "r1@client.test").status_code == 200
        assert add("manager", "m1@client.test").status_code == 200
        refused = add("employee", "r2@client.test")
        assert refused.status_code == 400 and "plan allows 2 field users" in body(refused)["message"]
        # Office roles don't count.
        assert add("admin", "a2@client.test").status_code == 200


def test_support_sign_in_opens_the_company_as_its_admin(owner, client_company):
    company, admin = client_company
    response = token_client("me@routara.test").post(f"/api/v1/owner/companies/{company.id}/support-sign-in", {}, format="json")
    assert response.status_code == 200
    data = body(response)["data"]
    assert data["company"]["name"] == "Client Co" and data["role"] == Role.SUPER_ADMIN

    support = APIClient()
    support.credentials(HTTP_AUTHORIZATION=f"Bearer {data['accessToken']}")
    assert "Grocery" in support.get("/api/v1/outlet-channels").content.decode()
    assert OwnerAction.objects.get(company=company).detail == "as admin@client.test"


def test_owner_is_never_put_into_the_only_company(monkeypatch):
    assert Company.objects.count() == 1
    monkeypatch.setenv("ROUTARA_OWNER_PASSWORD", PASSWORD)
    call_command("create_owner", "solo@routara.test")
    with all_companies():
        assert User.objects.get(email="solo@routara.test").company_id is None


def test_owner_sees_the_company_email_and_phone(owner, client_company):
    company, admin = client_company
    company.phone = "01711111111"
    company.save()
    data = body(token_client("me@routara.test").get(f"/api/v1/owner/companies/{company.id}"))["data"]
    # Older companies show their first owner admin's email.
    assert (data["email"], data["phone"]) == ("admin@client.test", "01711111111")


def test_support_contacts_are_set_by_the_owner_and_seen_by_every_company(owner, client_company):
    company, _ = client_company
    owner_client = token_client("me@routara.test")
    admin = token_client("admin@client.test")
    assert admin.post("/api/v1/owner/support-contacts", {"label": "Hack", "phone": "1"}, format="json").status_code == 403

    empty = owner_client.post("/api/v1/owner/support-contacts", {"label": "Emergency"}, format="json")
    assert empty.status_code == 400  # needs a way to reach someone
    made = owner_client.post("/api/v1/owner/support-contacts", {
        "label": "Emergency support", "name": "Nasim", "phone": "01700000001", "whatsapp": "01700000001", "hours": "24/7",
    }, format="json")
    assert made.status_code == 201, made.content
    contact = body(made)["data"]
    owner_client.post("/api/v1/owner/support-contacts", {"label": "Hidden", "email": "x@metaboxsoft.test", "isActive": False}, format="json")

    seen = body(admin.get("/api/v1/support-contacts"))["data"]
    assert [row["label"] for row in seen] == ["Emergency support"] and seen[0]["phone"] == "01700000001"

    # Still there while the company is paused, when it's needed most.
    company.status = Company.Status.SUSPENDED
    company.save()
    assert admin.get("/api/v1/support-contacts").status_code == 200

    owner_client.patch(f"/api/v1/owner/support-contacts/{contact['id']}", {"hours": "9am to 9pm"}, format="json")
    assert body(admin.get("/api/v1/support-contacts"))["data"][0]["hours"] == "9am to 9pm"
    assert owner_client.delete(f"/api/v1/owner/support-contacts/{contact['id']}").status_code == 200
    assert body(admin.get("/api/v1/support-contacts"))["data"] == []
