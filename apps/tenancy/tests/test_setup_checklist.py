"""The first-steps checklist on the panel's overview."""

import json
import uuid
from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from catalog.models import Category, Product, ProductPrice
from common.dates import business_date
from common.roles import Role
from company.models import Division
from fieldwork.models import FieldSettings, Order
from planning.models import Beat
from tenancy.context import all_companies, use_company
from tenancy.models import Company
from territory.models import Area, Region, Territory
from trade.models import Distributor, Outlet, OutletChannel
from users.models import User

pytestmark = pytest.mark.django_db

URL = "/api/v1/company/setup-progress"
ALL_STEPS = ["territories", "products", "distributors", "outlets", "team", "beats", "field_rules", "first_order"]


def body(response):
    return json.loads(response.content)


def client_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def steps(user):
    response = client_for(user).get(URL)
    assert response.status_code == 200, response.content
    return {step["key"]: step for step in body(response)["data"]["steps"]}


def new_company(slug):
    with all_companies():
        company = Company.objects.create(name=f"{slug} Ltd", slug=slug, status=Company.Status.TRIAL)
    with use_company(company):
        division = Division.objects.create(name="Dhaka")
        people = {
            role: User.objects.create_user(email=f"{role.lower()}@{slug}.test", password="pass-word-1", role=role, division=division)
            for role in (Role.SUPER_ADMIN, Role.ADMIN, Role.MANAGER, Role.DISTRIBUTOR)
        }
    return company, division, people


def fill(company, division):
    """One of everything the checklist looks for."""
    with use_company(company):
        area = Area.objects.create(region=Region.objects.create(name="R", code="R"), name="A", code="A")
        territory = Territory.objects.create(area=area, division=division, name="T", code="T")
        product = Product.objects.create(sku="P9", name="Soap", category=Category.objects.get_or_create(name="Home")[0])
        ProductPrice.objects.create(product=product, trade_price="10.00", mrp="12.00", effective_from=business_date())
        distributor = Distributor.objects.create(code="D1", name="Dist")
        outlet = Outlet.objects.create(
            code="O1", name="Shop", channel=OutletChannel.objects.create(name="Grocery"), territory=territory,
            distributor=distributor, status="APPROVED", latitude=23.8, longitude=90.4,
        )
        rep = User.objects.create_user(email=f"rep@{company.slug}.test", password="pass-word-1", role=Role.EMPLOYEE)
        Beat.objects.create(territory=territory, name="Beat", code="B1")
        rules = FieldSettings.load()
        FieldSettings.objects.filter(pk=rules.pk).update(created_at=timezone.now() - timedelta(hours=1))
        Order.objects.create(
            client_id=uuid.uuid4(), visit=None, employee=rep, outlet=outlet, distributor=distributor, date=business_date(),
            captured_at=timezone.now(), gross_total="10.00", total="10.00",
        )


def test_steps_tick_themselves_as_the_work_is_done():
    company, division, people = new_company("fresh")
    admin = people[Role.ADMIN]
    start = steps(admin)
    assert list(start) == ALL_STEPS
    assert not any(step["done"] for step in start.values())

    with use_company(company):
        product = Product.objects.create(sku="P1", name="Soap", category=Category.objects.create(name="Home"))
    assert steps(admin)["products"]["done"] is False  # no price yet, so reps can't order it
    with use_company(company):
        ProductPrice.objects.create(product=product, trade_price="10.00", mrp="12.00", effective_from=business_date())
        hour_ago = timezone.now() - timedelta(hours=1)
        FieldSettings.objects.filter(pk=FieldSettings.load().pk).update(created_at=hour_ago, updated_at=hour_ago)
    assert steps(admin)["products"] == {"key": "products", "done": True, "count": 1}

    # The field rules made at sign-up only count once an admin saves them.
    assert steps(admin)["field_rules"]["done"] is False
    assert client_for(admin).patch("/api/v1/field-settings", {"orderRadiusM": 150}, format="json").status_code == 200
    assert steps(admin)["field_rules"]["done"] is True

    fill(company, division)
    data = body(client_for(admin).get(URL))["data"]
    assert data["done"] is True and all(step["done"] for step in data["steps"])
    # Only yes/no and counts go out, never the records.
    assert set(data["steps"][0]) == {"key", "done", "count"}
    assert "Soap" not in json.dumps(data) and "Shop" not in json.dumps(data)


def test_each_person_sees_only_the_steps_they_may_do():
    _, _, people = new_company("roles")
    assert list(steps(people[Role.SUPER_ADMIN])) == ALL_STEPS
    # Managers add outlets, reps and beat plans, but not territories, products or rules.
    assert list(steps(people[Role.MANAGER])) == ["outlets", "team", "beats", "first_order"]
    assert body(client_for(people[Role.MANAGER]).get(URL))["data"]["canHide"] is False
    assert client_for(people[Role.DISTRIBUTOR]).get(URL).status_code == 403


def test_only_admins_can_hide_the_checklist_and_bring_it_back():
    company, _, people = new_company("hiding")
    admin, manager = people[Role.ADMIN], people[Role.MANAGER]
    assert body(client_for(admin).get(URL))["data"]["hidden"] is False

    assert client_for(manager).patch(URL, {"hidden": True}, format="json").status_code == 403
    assert client_for(admin).patch(URL, {"hidden": "yes"}, format="json").status_code == 400
    assert client_for(admin).patch(URL, {"hidden": True}, format="json").status_code == 200
    assert body(client_for(manager).get(URL))["data"]["hidden"] is True  # hidden for the whole company

    assert client_for(people[Role.SUPER_ADMIN]).patch(URL, {"hidden": False}, format="json").status_code == 200
    with all_companies():
        assert Company.objects.get(pk=company.pk).setup_checklist_hidden is False


def test_another_companys_data_doesnt_count():
    busy, busy_division, busy_people = new_company("busy")
    fill(busy, busy_division)
    _, _, people = new_company("empty")
    client_for(busy_people[Role.ADMIN]).patch(URL, {"hidden": True}, format="json")

    data = body(client_for(people[Role.ADMIN]).get(URL))["data"]
    assert data["hidden"] is False
    assert all(step["count"] == 0 for step in data["steps"])
    assert steps(busy_people[Role.ADMIN])["outlets"]["count"] == 1
