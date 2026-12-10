"""One person, several companies: one login, a record in each company, and a
switch between them that never mixes the two companies' data."""

import json

import pytest
from rest_framework.test import APIClient

from common.roles import Role
from tenancy.context import all_companies, use_company
from tenancy.models import Company
from trade.models import OutletChannel
from users.accounts import companies_of, set_password_everywhere
from users.models import User

pytestmark = pytest.mark.django_db

PASSWORD = "pass-word-1"


def body(response):
    return json.loads(response.content)


def client_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def sign_in(email, password=PASSWORD):
    return APIClient().post("/api/v1/auth/login", {"email": email, "password": password}, format="json")


def bearer(token):
    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    return client


@pytest.fixture
def two_companies():
    first = Company.objects.get_or_create(slug="main", defaults={"name": "Main company"})[0]
    second = Company.objects.create(name="Second company", slug="second")
    OutletChannel.objects.create(name="First channel")
    owner = User.objects.create_user(email="owner@x.test", password=PASSWORD, role=Role.ADMIN, first_name="Owner")
    with use_company(second):
        OutletChannel.objects.create(name="Second channel")
        boss = User.objects.create_user(email="boss@second.test", password=PASSWORD, role=Role.SUPER_ADMIN, first_name="Boss")
    return first, second, owner, boss


def add_manager(boss, email, password="other-pass-9"):
    return client_for(boss).post(
        "/api/v1/user/create/manager",
        {"firstName": "Owner", "lastName": "Two", "email": email, "password": password, "confirmPassword": password},
        format="json",
    )


def test_adding_someone_from_another_company_keeps_their_login(two_companies):
    first, second, owner, boss = two_companies

    response = add_manager(boss, "owner@x.test")
    assert response.status_code == 200, response.content
    assert "already have a Metaboxsoft SalesTracker login" in body(response)["message"]

    with all_companies():
        records = User.objects.filter(email="owner@x.test").order_by("id")
        assert [(record.company_id, record.role) for record in records] == [(first.id, Role.ADMIN), (second.id, Role.MANAGER)]
    # Their own password still works; the one typed by the other company's admin doesn't.
    assert sign_in("owner@x.test").status_code == 200
    assert sign_in("owner@x.test", "other-pass-9").status_code == 401


def test_sign_in_lists_companies_and_switching_changes_what_you_see(two_companies):
    first, second, owner, boss = two_companies
    add_manager(boss, "owner@x.test")

    signed_in = body(sign_in("owner@x.test"))["data"]
    assert {company["name"] for company in signed_in["companies"]} == {"Main company", "Second company"}
    start = signed_in["company"]["id"]
    other = second.id if start == first.id else first.id
    other_name = "Second channel" if other == second.id else "First channel"

    switched = bearer(signed_in["accessToken"]).post(
        "/api/v1/auth/switch", {"company": other, "refresh": signed_in["refreshToken"]}, format="json"
    )
    assert switched.status_code == 200, switched.content
    data = body(switched)["data"]
    assert data["company"]["id"] == other

    channels = bearer(data["accessToken"]).get("/api/v1/outlet-channels").content.decode()
    assert other_name in channels
    assert ("First channel" if other == second.id else "Second channel") not in channels

    # The old session was retired, and the next sign-in lands in the company used last.
    refreshed = APIClient().post("/api/v1/auth/token/refresh", {"refresh": signed_in["refreshToken"]}, format="json")
    assert refreshed.status_code == 401
    assert body(sign_in("owner@x.test"))["data"]["company"]["id"] == other


def test_cant_switch_to_a_company_you_dont_work_for(two_companies):
    first, second, owner, boss = two_companies
    response = client_for(owner).post("/api/v1/auth/switch", {"company": second.id}, format="json")
    assert response.status_code == 400
    assert companies_of(owner) == [{"id": first.id, "name": "Main company", "role": Role.ADMIN, "current": True}]


def test_field_staff_belong_to_one_company(two_companies):
    first, second, owner, boss = two_companies
    User.objects.create_user(email="rep@x.test", password=PASSWORD, role=Role.EMPLOYEE)

    assert add_manager(boss, "rep@x.test").status_code == 400
    employee = client_for(boss).post(
        "/api/v1/user/create/employee",
        {"firstName": "A", "lastName": "B", "email": "owner@x.test", "password": "other-pass-9", "confirmPassword": "other-pass-9"},
        format="json",
    )
    assert employee.status_code == 400


def test_same_email_twice_in_one_company_is_refused(two_companies):
    first, second, owner, boss = two_companies
    with use_company(second):
        add_manager(boss, "owner@x.test")
    response = add_manager(boss, "owner@x.test")
    assert response.status_code == 400
    assert "belongs to another user" in body(response)["message"]


def test_other_companies_cant_change_a_shared_login(two_companies):
    first, second, owner, boss = two_companies
    add_manager(boss, "owner@x.test")
    with all_companies():
        their_manager = User.objects.get(email="owner@x.test", company=second)

    password = client_for(boss).post(
        f"/api/v1/user/update/password/{their_manager.id}", {"password": "taken-over-1", "confirmPassword": "taken-over-1"},
        format="json",
    )
    assert password.status_code == 400
    email = client_for(boss).patch(
        f"/api/v1/user/update/personal-info/{their_manager.id}", {"email": "mine@second.test"}, format="json"
    )
    assert email.status_code == 400
    assert sign_in("owner@x.test").status_code == 200


def test_a_password_change_applies_in_every_company(two_companies):
    first, second, owner, boss = two_companies
    add_manager(boss, "owner@x.test")

    set_password_everywhere(owner, "brand-new-pass-2")

    with all_companies():
        assert all(record.check_password("brand-new-pass-2") for record in User.objects.filter(email="owner@x.test"))
    assert sign_in("owner@x.test", "brand-new-pass-2").status_code == 200
    assert sign_in("owner@x.test").status_code == 401


def test_someone_elses_session_cant_be_retired_by_switching(two_companies):
    first, second, owner, boss = two_companies
    add_manager(boss, "owner@x.test")
    victim = body(sign_in("boss@second.test"))["data"]["refreshToken"]

    client_for(owner).post("/api/v1/auth/switch", {"company": second.id, "refresh": victim}, format="json")

    assert APIClient().post("/api/v1/auth/token/refresh", {"refresh": victim}, format="json").status_code == 200
