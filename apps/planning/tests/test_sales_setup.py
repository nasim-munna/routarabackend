"""The sales-setup API: who can do what, and the rules that keep the data sound."""

import json
from datetime import timedelta

import pytest
from rest_framework.test import APIClient

from catalog.models import Category, Product, ProductPrice
from common.dates import business_date
from common.roles import Role
from company.models import Division
from planning.models import Beat, ItineraryDay
from territory.models import Area, Region, Territory
from trade.models import Distributor, Outlet, OutletChannel
from users.models import User

pytestmark = pytest.mark.django_db


def client_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def data(response):
    return json.loads(response.content)["data"]


def message(response):
    return json.loads(response.content)["message"]


class World:
    def __init__(self):
        self.dhaka = Division.objects.create(name="Dhaka")
        self.khulna = Division.objects.create(name="Khulna")
        region = Region.objects.create(name="Central", code="R1")
        area = Area.objects.create(region=region, name="Metro", code="A1")
        self.area = area
        self.home = Territory.objects.create(area=area, division=self.dhaka, name="Gulshan", code="T1")
        self.away = Territory.objects.create(area=area, division=self.khulna, name="Sonadanga", code="T2")

        def person(email, role, division=None, territory=None):
            return User.objects.create_user(email=email, password="pass-word-1", first_name=email[0], role=role, division=division, territory=territory)

        self.admin = person("admin@x.test", Role.ADMIN)
        self.manager = person("manager@x.test", Role.MANAGER, self.dhaka)
        self.rep = person("rep@x.test", Role.EMPLOYEE, self.dhaka, self.home)
        self.far_rep = person("far@x.test", Role.EMPLOYEE, self.khulna, self.away)

        self.channel = OutletChannel.objects.create(name="Grocery")
        self.distributor = Distributor.objects.create(code="D1", name="Alpha Traders")
        self.distributor.territories.set([self.home])
        self.far_distributor = Distributor.objects.create(code="D2", name="Far Traders")
        self.far_distributor.territories.set([self.away])

    def outlet(self, name="Shop", status=Outlet.Status.APPROVED, territory=None, distributor=None):
        return Outlet.objects.create(
            name=name, channel=self.channel, territory=territory or self.home,
            distributor=distributor or self.distributor, status=status,
        )

    def outlet_body(self, **changes):
        return {"name": "New Shop", "channel": self.channel.id, "territory": self.home.id, "distributor": self.distributor.id, **changes}


@pytest.fixture
def world():
    return World()


def test_lists_use_the_envelope_and_camel_case(world):
    body = json.loads(client_for(world.admin).get("/api/v1/territories").content)

    assert body["success"] is True
    assert {row["divisionName"] for row in body["data"]} == {"Dhaka", "Khulna"}


def test_employee_is_kept_out_of_setup(world):
    client = client_for(world.rep)
    for url in ("/api/v1/regions", "/api/v1/outlets", "/api/v1/products", "/api/v1/beats", "/api/v1/targets?month=2026-11"):
        assert client.get(url).status_code == 403


def test_manager_reads_but_cannot_change_master_data(world):
    client = client_for(world.manager)

    assert client.get("/api/v1/regions").status_code == 200
    assert client.post("/api/v1/regions", {"name": "X", "code": "X"}, format="json").status_code == 403


def test_delete_deactivates_and_keeps_the_row(world):
    response = client_for(world.admin).delete(f"/api/v1/territories/{world.home.id}")

    assert response.status_code == 200
    world.home.refresh_from_db()
    assert world.home.is_active is False


def test_manager_only_sees_own_division(world):
    world.outlet("Mine")
    world.outlet("Theirs", territory=world.away, distributor=world.far_distributor)
    client = client_for(world.manager)

    assert [row["name"] for row in data(client.get("/api/v1/outlets"))["results"]] == ["Mine"]
    assert [row["name"] for row in data(client.get("/api/v1/territories"))] == ["Gulshan"]
    assert [row["name"] for row in data(client.get("/api/v1/distributors"))["results"]] == ["Alpha Traders"]


def test_outlet_needs_verify_then_approve(world):
    manager, admin = client_for(world.manager), client_for(world.admin)

    created = data(manager.post("/api/v1/outlets", world.outlet_body(), format="json"))
    url = f"/api/v1/outlets/{created['id']}"
    assert created["status"] == "PENDING"
    assert created["code"].startswith("OL")

    assert admin.post(f"{url}/approve").status_code == 400  # not verified yet
    assert manager.post(f"{url}/verify").status_code == 200
    assert manager.post(f"{url}/approve").status_code == 403  # admins only
    assert data(admin.post(f"{url}/approve"))["status"] == "APPROVED"
    assert admin.post(f"{url}/reject", {"reason": "x"}, format="json").status_code == 400  # too late


def test_admin_created_outlet_is_approved_straight_away(world):
    created = data(client_for(world.admin).post("/api/v1/outlets", world.outlet_body(), format="json"))

    assert Outlet.objects.get(pk=created["id"]).status == "APPROVED"


def test_client_cannot_set_status(world):
    created = data(client_for(world.manager).post("/api/v1/outlets", world.outlet_body(status="APPROVED"), format="json"))

    assert Outlet.objects.get(pk=created["id"]).status == "PENDING"


def test_reject_needs_a_reason(world):
    outlet = world.outlet(status=Outlet.Status.PENDING)
    client = client_for(world.manager)

    assert client.post(f"/api/v1/outlets/{outlet.id}/reject", {}, format="json").status_code == 400
    rejected = data(client.post(f"/api/v1/outlets/{outlet.id}/reject", {"reason": "Closed down"}, format="json"))
    assert (rejected["status"], rejected["rejectionReason"]) == ("REJECTED", "Closed down")


def test_outlet_rules(world):
    manager = client_for(world.manager)

    wrong_distributor = world.outlet_body(distributor=world.far_distributor.id)
    assert "doesn't serve" in message(manager.post("/api/v1/outlets", wrong_distributor, format="json"))

    other_division = world.outlet_body(territory=world.away.id, distributor=world.far_distributor.id)
    assert manager.post("/api/v1/outlets", other_division, format="json").status_code == 400

    half_location = world.outlet_body(latitude=23.8)
    assert manager.post("/api/v1/outlets", half_location, format="json").status_code == 400


def test_outlet_location_builds_a_point(world):
    created = data(client_for(world.admin).post("/api/v1/outlets", world.outlet_body(latitude=23.8, longitude=90.4), format="json"))

    point = Outlet.objects.get(pk=created["id"]).location
    assert (point.x, point.y) == (90.4, 23.8)


def test_product_shows_the_price_in_force_today(world):
    product = Product.objects.create(sku="S1", name="Cake", category=Category.objects.create(name="Cakes"))
    today = business_date()
    ProductPrice.objects.create(product=product, trade_price=8, mrp=10, effective_from=today - timedelta(days=30))
    ProductPrice.objects.create(product=product, trade_price=9, mrp=11, effective_from=today)
    ProductPrice.objects.create(product=product, trade_price=99, mrp=110, effective_from=today + timedelta(days=5))

    row = data(client_for(world.admin).get(f"/api/v1/products/{product.id}"))

    assert (row["tradePrice"], row["mrp"]) == ("9.00", "11.00")


def test_price_rules(world):
    product = Product.objects.create(sku="S1", name="Cake", category=Category.objects.create(name="Cakes"))
    client = client_for(world.admin)
    url = f"/api/v1/products/{product.id}/prices"
    good = {"tradePrice": "8.00", "mrp": "10.00", "effectiveFrom": "2026-11-01"}

    assert client.post(url, good, format="json").status_code == 201
    assert client.post(url, good, format="json").status_code == 400  # same date twice
    assert client.post(url, {**good, "tradePrice": "12.00", "effectiveFrom": "2026-12-01"}, format="json").status_code == 400
    assert [row["mrp"] for row in data(client.get(url))] == ["10.00"]


def test_beat_keeps_outlet_order_and_rejects_bad_stops(world):
    first, second = world.outlet("First"), world.outlet("Second")
    pending = world.outlet("Pending", status=Outlet.Status.PENDING)
    foreign = world.outlet("Foreign", territory=world.away, distributor=world.far_distributor)
    beat = Beat.objects.create(territory=world.home, name="Sunday", code="B1")
    client = client_for(world.manager)
    url = f"/api/v1/beats/{beat.id}/outlets"

    saved = data(client.put(url, {"outletIds": [second.id, first.id]}, format="json"))
    assert [row["name"] for row in saved] == ["Second", "First"]
    assert data(client.get(f"/api/v1/beats/{beat.id}"))["outletCount"] == 2

    for bad in ([pending.id], [foreign.id], [first.id, first.id]):
        assert client.put(url, {"outletIds": bad}, format="json").status_code == 400
    assert [row["name"] for row in data(client.get(url))] == ["Second", "First"]


def test_itinerary_replaces_the_future_and_keeps_the_past(world):
    beat = Beat.objects.create(territory=world.home, name="Sunday", code="B1")
    other = Beat.objects.create(territory=world.away, name="Far", code="B2")
    today = business_date()
    month = today.strftime("%Y-%m")
    past = today.replace(day=1) - timedelta(days=1)
    worked = ItineraryDay.objects.create(employee=world.rep, date=past, beat=beat)
    client = client_for(world.manager)

    body = {"employee": world.rep.id, "month": month, "days": [{"date": today.isoformat(), "beat": beat.id}]}
    assert len(data(client.put("/api/v1/itinerary", body, format="json"))) == 1

    body["days"] = []
    assert data(client.put("/api/v1/itinerary", body, format="json")) == []
    assert ItineraryDay.objects.filter(pk=worked.pk).exists()

    body["days"] = [{"date": today.isoformat(), "beat": other.id}]
    assert client.put("/api/v1/itinerary", body, format="json").status_code == 400


def test_itinerary_needs_supervision_and_a_territory(world):
    beat = Beat.objects.create(territory=world.home, name="Sunday", code="B1")
    month = business_date().strftime("%Y-%m")
    body = {"month": month, "days": [{"date": business_date().isoformat(), "beat": beat.id}]}

    outside = client_for(world.manager).put("/api/v1/itinerary", {**body, "employee": world.far_rep.id}, format="json")
    assert outside.status_code == 403

    world.rep.territory = None
    world.rep.save()
    assert "territory" in message(client_for(world.admin).put("/api/v1/itinerary", {**body, "employee": world.rep.id}, format="json"))


def test_targets_upsert_and_stay_in_scope(world):
    client = client_for(world.manager)
    body = {"month": "2026-11", "rows": [{"employee": world.rep.id, "amount": "50000.00"}]}

    client.put("/api/v1/targets", body, format="json")
    body["rows"][0]["amount"] = "60000.00"
    rows = data(client.put("/api/v1/targets", body, format="json"))
    assert [(row["employee"], row["amount"]) for row in rows] == [(world.rep.id, "60000.00")]

    body["rows"][0]["employee"] = world.far_rep.id
    assert client.put("/api/v1/targets", body, format="json").status_code == 400
    assert client.get("/api/v1/targets?month=nope").status_code == 400


def test_person_can_be_given_a_territory(world):
    url = f"/api/v1/user/update/personal-info/{world.far_rep.id}"

    client_for(world.admin).patch(url, {"territory": world.home.id}, format="json")

    assert data(client_for(world.admin).get(f"/api/v1/user/{world.far_rep.id}"))["territoryName"] == "Gulshan"
