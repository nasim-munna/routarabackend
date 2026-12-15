"""Signing up a company, inviting people, and forgotten passwords."""

import json
import re

import pytest
from django.core import mail
from django.core.cache import cache
from rest_framework.test import APIClient

from common.roles import Role
from fieldwork.models import NonProductiveReason
from tenancy.context import all_companies, use_company
from tenancy.models import Company
from tenancy.onboarding import DEFAULT_REASONS
from territory.models import Area, Region, Territory
from users.models import User

pytestmark = pytest.mark.django_db

PASSWORD = "pass-word-1"
SIGNUP = {
    "companyName": "Fresh Foods Ltd", "firstName": "Rina", "lastName": "Das", "email": "rina@fresh.test",
    "phone": "01700000000", "password": PASSWORD, "confirmPassword": PASSWORD,
}


@pytest.fixture(autouse=True)
def clean_limits():
    cache.clear()
    yield
    cache.clear()


def body(response):
    return json.loads(response.content)


def bearer(token):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


def client_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def emailed_code(django_capture_on_commit_callbacks, **changes):
    """Asks for a sign-up code and reads it from the email."""
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        response = APIClient().post("/api/v1/auth/signup/code", {**SIGNUP, **changes}, format="json")
    assert response.status_code == 200, response.content
    return re.search(r"\b(\d{6})\b", mail.outbox[-1].body).group(1)


def sign_up(django_capture_on_commit_callbacks, code=None, **changes):
    if code is None:
        code = emailed_code(django_capture_on_commit_callbacks, **changes) if not changes else "000000"
    mail.outbox.clear()
    with django_capture_on_commit_callbacks(execute=True):
        return APIClient().post("/api/v1/auth/signup", {**SIGNUP, **changes, "code": code}, format="json")


def link_in(message):
    uid, token = re.search(r"/reset-password\?uid=([^&\s]+)&token=(\S+)", message.body).groups()
    return uid, token


def test_sign_up_starts_a_trial_company_with_its_own_admin(django_capture_on_commit_callbacks):
    response = sign_up(django_capture_on_commit_callbacks)
    assert response.status_code == 201, response.content
    data = body(response)["data"]
    assert data["company"]["name"] == "Fresh Foods Ltd" and data["role"] == Role.SUPER_ADMIN

    company = Company.objects.get(pk=data["company"]["id"])
    assert company.status == Company.Status.TRIAL and company.trial_days_left() == 14
    assert (company.email, company.phone) == ("rina@fresh.test", "01700000000")
    with use_company(company):
        assert sorted(NonProductiveReason.objects.values_list("name", flat=True)) == DEFAULT_REASONS
    assert len(mail.outbox) == 1 and "Fresh Foods Ltd" in mail.outbox[0].subject

    # The new company starts empty: none of the first company's data shows.
    Region.objects.create(name="Old region", code="R1")
    admin = bearer(data["accessToken"])
    assert "Old region" not in admin.get("/api/v1/regions").content.decode()
    assert body(admin.get("/api/v1/company"))["data"]["trialDaysLeft"] == 14


@pytest.mark.parametrize(
    "changes",
    [{"confirmPassword": "different-1"}, {"password": "short", "confirmPassword": "short"}, {"companyName": "  "}],
)
def test_sign_up_checks_its_form(django_capture_on_commit_callbacks, changes):
    assert sign_up(django_capture_on_commit_callbacks, **changes).status_code == 400
    assert not Company.objects.filter(name="Fresh Foods Ltd").exists()


def test_an_existing_login_can_start_another_company(django_capture_on_commit_callbacks):
    User.objects.create_user(email="rina@fresh.test", password=PASSWORD, role=Role.ADMIN)

    with django_capture_on_commit_callbacks(execute=True):
        wrong = APIClient().post("/api/v1/auth/signup/code", {**SIGNUP, "password": "not-hers-99", "confirmPassword": "not-hers-99"}, format="json")
    assert wrong.status_code == 400 and "already has a Metaboxsoft SalesTracker login" in body(wrong)["message"]
    assert mail.outbox == []  # no code for a wrong password

    response = sign_up(django_capture_on_commit_callbacks)
    assert response.status_code == 201
    assert len(body(response)["data"]["companies"]) == 2


def test_sign_up_needs_the_emailed_code(django_capture_on_commit_callbacks):
    code = emailed_code(django_capture_on_commit_callbacks)
    assert "SalesTracker code" in mail.outbox[-1].subject and mail.outbox[-1].to == ["rina@fresh.test"]
    wrong = "111111" if code != "111111" else "222222"
    assert sign_up(django_capture_on_commit_callbacks, code=wrong).status_code == 400
    # The code belongs to the email it was sent to.
    assert sign_up(django_capture_on_commit_callbacks, code=code, email="other@fresh.test").status_code == 400
    assert not Company.objects.filter(name="Fresh Foods Ltd").exists()
    assert sign_up(django_capture_on_commit_callbacks, code=code).status_code == 201
    # A code works once.
    cache.clear()
    assert sign_up(django_capture_on_commit_callbacks, code=code, companyName="Second Co").status_code == 400


def test_too_many_wrong_codes_kill_the_code(django_capture_on_commit_callbacks):
    code = emailed_code(django_capture_on_commit_callbacks)
    wrong = "111111" if code != "111111" else "222222"
    for _ in range(5):
        sign_up(django_capture_on_commit_callbacks, code=wrong)
    response = sign_up(django_capture_on_commit_callbacks, code=code)
    assert response.status_code == 400 and "expired" in body(response)["message"]


def test_asking_for_codes_again_has_to_wait(django_capture_on_commit_callbacks):
    emailed_code(django_capture_on_commit_callbacks)
    again = APIClient().post("/api/v1/auth/signup/code", SIGNUP, format="json")
    assert again.status_code == 400 and "wait a minute" in body(again)["message"]


@pytest.mark.parametrize("phone", ["", "123", "call me"])
def test_sign_up_needs_a_real_phone(phone):
    response = APIClient().post("/api/v1/auth/signup/code", {**SIGNUP, "phone": phone}, format="json")
    assert response.status_code == 400
    assert mail.outbox == []


def test_forgotten_password_link_works_once(django_capture_on_commit_callbacks):
    User.objects.create_user(email="sam@x.test", password=PASSWORD, role=Role.ADMIN, first_name="Sam")
    with django_capture_on_commit_callbacks(execute=True):
        unknown = APIClient().post("/api/v1/auth/password/forgot", {"email": "nobody@x.test"}, format="json")
        known = APIClient().post("/api/v1/auth/password/forgot", {"email": "sam@x.test"}, format="json")
    assert body(unknown)["message"] == body(known)["message"]
    assert len(mail.outbox) == 1

    uid, token = link_in(mail.outbox[0])
    reset = {"uid": uid, "token": token, "password": "new-pass-word-2", "confirmPassword": "new-pass-word-2"}
    assert APIClient().post("/api/v1/auth/password/reset", reset, format="json").status_code == 200
    assert APIClient().post("/api/v1/auth/password/reset", reset, format="json").status_code == 400
    login = APIClient().post("/api/v1/auth/login", {"email": "sam@x.test", "password": "new-pass-word-2"}, format="json")
    assert login.status_code == 200


def test_reset_link_cant_be_guessed():
    User.objects.create_user(email="sam@x.test", password=PASSWORD, role=Role.ADMIN)
    response = APIClient().post(
        "/api/v1/auth/password/reset",
        {"uid": "MQ", "token": "made-up", "password": "new-pass-word-2", "confirmPassword": "new-pass-word-2"},
        format="json",
    )
    assert response.status_code == 400


def test_one_inbox_cant_be_flooded(django_capture_on_commit_callbacks):
    User.objects.create_user(email="sam@x.test", password=PASSWORD, role=Role.ADMIN)
    with django_capture_on_commit_callbacks(execute=True):
        codes = [
            APIClient().post("/api/v1/auth/password/forgot", {"email": "sam@x.test"}, format="json").status_code
            for _ in range(7)
        ]
    assert codes[:5] == [200] * 5 and codes[5:] == [429, 429]
    assert len(mail.outbox) == 5


def test_new_people_get_an_invitation_to_set_their_password(django_capture_on_commit_callbacks):
    admin = User.objects.create_user(email="boss@x.test", password=PASSWORD, role=Role.SUPER_ADMIN)
    with django_capture_on_commit_callbacks(execute=True):
        created = client_for(admin).post(
            "/api/v1/user/create/employee",
            {"firstName": "Rafi", "lastName": "H", "email": "rafi@x.test", "password": PASSWORD, "confirmPassword": PASSWORD},
            format="json",
        )
    assert created.status_code == 200
    assert len(mail.outbox) == 1 and "rafi@x.test" in mail.outbox[0].body

    uid, token = link_in(mail.outbox[0])
    reset = {"uid": uid, "token": token, "password": "rafis-own-pass-3", "confirmPassword": "rafis-own-pass-3"}
    assert APIClient().post("/api/v1/auth/password/reset", reset, format="json").status_code == 200


def test_admins_rename_their_company_and_only_theirs():
    admin = User.objects.create_user(email="boss@x.test", password=PASSWORD, role=Role.ADMIN)
    manager = User.objects.create_user(email="m@x.test", password=PASSWORD, role=Role.MANAGER)
    other = Company.objects.create(name="Other company", slug="other")

    assert client_for(manager).patch("/api/v1/company", {"name": "Mine"}, format="json").status_code == 403
    response = client_for(admin).patch("/api/v1/company", {"name": "Renamed Ltd", "status": "ACTIVE"}, format="json")
    assert response.status_code == 200
    assert body(response)["data"]["name"] == "Renamed Ltd"
    assert Company.objects.get(pk=admin.company_id).status == Company.Status.ACTIVE
    other.refresh_from_db()
    assert other.name == "Other company"


def test_setup_progress_follows_what_has_been_added():
    admin = User.objects.create_user(email="boss@x.test", password=PASSWORD, role=Role.ADMIN)
    progress = body(client_for(admin).get("/api/v1/company/setup-progress"))["data"]
    territories = next(step for step in progress["steps"] if step["key"] == "territories")
    assert territories["done"] is False and progress["done"] is False

    from company.models import Division

    area = Area.objects.create(region=Region.objects.create(name="R", code="R"), name="A", code="A")
    Territory.objects.create(area=area, division=Division.objects.create(name="Dhaka"), name="T", code="T")
    steps = body(client_for(admin).get("/api/v1/company/setup-progress"))["data"]["steps"]
    assert next(step for step in steps if step["key"] == "territories")["done"] is True


def test_trial_status_cant_be_changed_by_the_company():
    with all_companies():
        company = Company.objects.create(name="Trial Co", slug="trial-co", status=Company.Status.TRIAL)
    with use_company(company):
        admin = User.objects.create_user(email="t@x.test", password=PASSWORD, role=Role.SUPER_ADMIN)
    client_for(admin).patch("/api/v1/company", {"status": "ACTIVE", "trialEndsAt": None}, format="json")
    company.refresh_from_db()
    assert company.status == Company.Status.TRIAL
