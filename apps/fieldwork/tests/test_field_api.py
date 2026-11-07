"""Field work from the phone's point of view: offline sync must be safe to
repeat, and an order must be worth what the price list says."""

import json
import uuid
from datetime import timedelta
from io import BytesIO

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from PIL import Image
from rest_framework.test import APIClient

from catalog.models import Category, Product, ProductPrice
from common.dates import business_date
from common.roles import Role
from company.models import Division
from fieldwork.models import DayEnd, FieldSettings, NonProductiveReason, Order, Visit
from fieldwork.services import distance_m
from planning.models import Beat, BeatOutlet, ItineraryDay, MonthlyTarget
from territory.models import Area, Region, Territory
from trade.models import Distributor, Outlet, OutletChannel
from users.models import User

pytestmark = pytest.mark.django_db

SHOP = (23.8000, 90.4000)
NEARBY = (23.8003, 90.4000)  # about 33 m away
FAR = (23.9000, 90.4000)  # about 11 km away


def client_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def data(response):
    return json.loads(response.content)["data"]


def now():
    return timezone.now().isoformat()


class World:
    def __init__(self):
        self.dhaka = Division.objects.create(name="Dhaka")
        self.khulna = Division.objects.create(name="Khulna")
        area = Area.objects.create(region=Region.objects.create(name="R", code="R"), name="A", code="A")
        self.home = Territory.objects.create(area=area, division=self.dhaka, name="Home", code="T1")
        self.away = Territory.objects.create(area=area, division=self.khulna, name="Away", code="T2")

        def person(email, role, division=None, territory=None):
            return User.objects.create_user(email=email, password="pass-word-1", first_name=email[0], role=role, division=division, territory=territory)

        self.admin = person("admin@x.test", Role.ADMIN)
        self.manager = person("manager@x.test", Role.MANAGER, self.dhaka)
        self.rep = person("rep@x.test", Role.EMPLOYEE, self.dhaka, self.home)
        self.far_rep = person("far@x.test", Role.EMPLOYEE, self.khulna, self.away)

        self.channel = OutletChannel.objects.create(name="Grocery")
        self.distributor = Distributor.objects.create(code="D1", name="Alpha")
        self.distributor.territories.set([self.home])
        self.outlet = Outlet.objects.create(
            code="OL1", name="Shop", channel=self.channel, territory=self.home, distributor=self.distributor,
            latitude=SHOP[0], longitude=SHOP[1], status=Outlet.Status.APPROVED,
        )
        self.reason = NonProductiveReason.objects.get(name="Shop closed")

        today = business_date()
        category = Category.objects.create(name="Snacks")
        self.product = Product.objects.create(sku="S1", name="Crackers", category=category, units_per_case=10)
        ProductPrice.objects.create(product=self.product, trade_price="18.00", mrp="20.00", effective_from=today - timedelta(days=9))
        self.unpriced = Product.objects.create(sku="S2", name="New", category=category)

        self.beat = Beat.objects.create(territory=self.home, name="North", code="B1")
        BeatOutlet.objects.create(beat=self.beat, outlet=self.outlet, sequence=1)
        ItineraryDay.objects.create(employee=self.rep, date=today, beat=self.beat)

    def visit(self, **changes):
        return {
            "clientId": str(uuid.uuid4()), "outletId": self.outlet.id, "capturedAt": now(),
            "latitude": NEARBY[0], "longitude": NEARBY[1], "outcome": "PRODUCTIVE", **changes,
        }

    def order(self, **changes):
        """Orders always follow a visit, so one is made unless the test gives its own."""
        if "visitClientId" not in changes:
            visit = Visit.objects.create(
                client_id=uuid.uuid4(), employee=self.rep, outlet=self.outlet, date=business_date(),
                captured_at=timezone.now(), outcome=Visit.Outcome.PRODUCTIVE,
            )
            changes["visitClientId"] = str(visit.client_id)
        return {
            "clientId": str(uuid.uuid4()), "outletId": self.outlet.id, "capturedAt": now(),
            "lines": [{"productId": self.product.id, "quantity": 5}], **changes,
        }


@pytest.fixture
def world():
    return World()


def sync(user, **batch):
    return data(client_for(user).post("/api/v1/field/sync", batch, format="json"))


def test_distance_is_about_right():
    assert 30 < distance_m(*SHOP, *NEARBY) < 36


def test_admin_cannot_use_field_endpoints(world):
    assert client_for(world.admin).get("/api/v1/field/bootstrap").status_code == 403


def test_bootstrap_gives_the_phone_a_working_day(world):
    body = data(client_for(world.rep).get("/api/v1/field/bootstrap"))

    assert body["todayBeat"] == world.beat.id
    assert body["beats"][0]["outletIds"] == [world.outlet.id]
    assert [row["name"] for row in body["outlets"]] == ["Shop"]
    assert [row["sku"] for row in body["products"]] == ["S1"]  # unpriced product left out
    assert body["products"][0]["tradePrice"] == "18.00"
    assert "Shop closed" in [row["name"] for row in body["reasons"]]
    assert body["visitRadiusM"] == 100


def test_bootstrap_only_shows_own_territory(world):
    assert data(client_for(world.far_rep).get("/api/v1/field/bootstrap"))["outlets"] == []


def test_repeating_a_sync_records_nothing_twice(world):
    visit = world.visit()
    order = world.order(visitClientId=visit["clientId"])

    first = sync(world.rep, visits=[visit], orders=[order])
    second = sync(world.rep, visits=[visit], orders=[order])

    assert first["orders"][0]["ok"] and second["orders"][0]["ok"]
    assert first["orders"][0]["serverId"] == second["orders"][0]["serverId"]
    assert Visit.objects.count() == 1 and Order.objects.count() == 1


def test_one_bad_item_does_not_stop_the_rest(world):
    good, bad = world.order(), world.order(lines=[])

    results = sync(world.rep, orders=[bad, good])["orders"]

    assert [row["ok"] for row in results] == [False, True]
    assert "at least one product" in results[0]["error"]
    assert Order.objects.count() == 1


def test_order_is_priced_by_the_server(world):
    order = world.order(lines=[{"productId": world.product.id, "quantity": 5, "tradePrice": "0.01"}])

    sync(world.rep, orders=[order])

    saved = Order.objects.get()
    assert str(saved.total) == "90.00"
    assert str(saved.lines.get().trade_price) == "18.00"


def allow_discount(percent):
    FieldSettings.objects.update_or_create(pk=1, defaults={"max_discount_percent": percent})


def test_discount_comes_off_the_whole_order(world):
    allow_discount(10)

    sync(world.rep, orders=[world.order(discountPercent=7.5)])

    saved = Order.objects.get()
    assert (str(saved.gross_total), str(saved.discount_percent)) == ("90.00", "7.50")
    assert (str(saved.discount_amount), str(saved.total)) == ("6.75", "83.25")


def test_discount_rounds_to_the_nearest_paisa(world):
    allow_discount(10)
    order = world.order(lines=[{"productId": world.product.id, "quantity": 1}], discountPercent=3.33)

    sync(world.rep, orders=[order])

    saved = Order.objects.get()
    assert (str(saved.discount_amount), str(saved.total)) == ("0.60", "17.40")


def test_no_discount_keeps_the_full_price(world):
    sync(world.rep, orders=[world.order()])

    saved = Order.objects.get()
    assert (str(saved.gross_total), str(saved.discount_amount), str(saved.total)) == ("90.00", "0.00", "90.00")


def test_discount_above_the_limit_is_refused(world):
    allow_discount(10)

    result = sync(world.rep, orders=[world.order(discountPercent=10.5)])["orders"][0]

    assert result["ok"] is False and "more than 10%" in result["error"]
    assert Order.objects.count() == 0


def test_discount_is_off_until_an_admin_allows_it(world):
    result = sync(world.rep, orders=[world.order(discountPercent=1)])["orders"][0]

    assert result["ok"] is False and "turned off" in result["error"]


@pytest.mark.parametrize("bad", [-5, "lots", "NaN", "Infinity"])
def test_bad_discount_is_refused(world, bad):
    allow_discount(10)

    assert sync(world.rep, orders=[world.order(discountPercent=bad)])["orders"][0]["ok"] is False


def test_discounted_value_counts_towards_sales_and_target(world):
    allow_discount(10)
    MonthlyTarget.objects.create(employee=world.rep, month=business_date().replace(day=1), amount="810.00")

    sync(world.rep, orders=[world.order(discountPercent=10)])

    body = data(client_for(world.rep).get("/api/v1/field/summary"))
    assert body["today"]["value"] == "81.00"
    assert body["month"]["percent"] == 10.0


def test_panel_shows_the_discount(world):
    allow_discount(10)
    sync(world.rep, orders=[world.order(discountPercent=10)])

    row = data(client_for(world.admin).get("/api/v1/orders"))["results"][0]

    assert float(row["grossTotal"]) == 90 and float(row["discountPercent"]) == 10
    assert float(row["discountAmount"]) == 9 and float(row["total"]) == 81


def test_phone_gets_the_rules(world):
    FieldSettings.objects.update_or_create(pk=1, defaults={"photo_required": True, "max_discount_percent": 12.5})

    body = data(client_for(world.rep).get("/api/v1/field/bootstrap"))

    assert body["photoRequired"] is True and body["maxDiscountPercent"] == 12.5


def test_admin_sets_photo_and_discount_rules(world):
    client = client_for(world.admin)
    body = {"photoRequired": True, "maxDiscountPercent": "15.00"}

    saved = data(client.patch("/api/v1/field-settings", body, format="json"))

    assert saved["photoRequired"] is True and float(saved["maxDiscountPercent"]) == 15
    assert client.patch("/api/v1/field-settings", {"maxDiscountPercent": "101"}, format="json").status_code == 400


def test_order_uses_the_price_on_the_day_it_was_taken(world):
    ProductPrice.objects.create(product=world.product, trade_price="25.00", mrp="30.00", effective_from=business_date())
    yesterday = (timezone.now() - timedelta(days=1)).isoformat()

    sync(world.rep, orders=[world.order(capturedAt=yesterday)])

    assert str(Order.objects.get().total) == "90.00"


@pytest.mark.parametrize(
    "change, message",
    [
        ({"lines": [{"productId": 999999, "quantity": 1}]}, "available at a price"),
        ({"lines": [{"productId": 0, "quantity": 0}]}, "whole numbers"),
    ],
)
def test_order_line_rules(world, change, message):
    assert message in sync(world.rep, orders=[world.order(**change)])["orders"][0]["error"]


def test_unpriced_product_and_duplicate_lines_are_refused(world):
    unpriced = world.order(lines=[{"productId": world.unpriced.id, "quantity": 1}])
    twice = world.order(lines=[{"productId": world.product.id, "quantity": 1}] * 2)

    results = sync(world.rep, orders=[unpriced, twice])["orders"]

    assert [row["ok"] for row in results] == [False, False]


def test_rep_cannot_order_outside_their_territory(world):
    result = sync(world.far_rep, orders=[world.order()])["orders"][0]

    assert result["ok"] is False and "territory" in result["error"]


def test_pending_outlet_cannot_take_orders(world):
    world.outlet.status = Outlet.Status.PENDING
    world.outlet.save()

    assert sync(world.rep, orders=[world.order()])["orders"][0]["ok"] is False


def test_future_time_is_refused(world):
    later = (timezone.now() + timedelta(hours=2)).isoformat()

    assert "future" in sync(world.rep, orders=[world.order(capturedAt=later)])["orders"][0]["error"]


def test_far_visit_is_refused_and_says_how_far(world):
    result = sync(world.rep, visits=[world.visit(latitude=FAR[0], longitude=FAR[1])])["visits"][0]

    assert result["ok"] is False
    assert result["error"].startswith("You are 11") and result["error"].endswith("m from the store.")
    assert Visit.objects.count() == 0


def test_admin_can_widen_the_distance(world):
    FieldSettings.objects.update_or_create(pk=1, defaults={"order_radius_m": 20})
    assert sync(world.rep, visits=[world.visit()])["visits"][0]["ok"] is False

    FieldSettings.objects.update_or_create(pk=1, defaults={"order_radius_m": 200})
    assert sync(world.rep, visits=[world.visit()])["visits"][0]["ok"] is True
    assert data(client_for(world.rep).get("/api/v1/field/bootstrap"))["visitRadiusM"] == 200


def test_store_without_a_location_cannot_be_visited(world):
    Outlet.objects.filter(pk=world.outlet.pk).update(latitude=None, longitude=None, location=None)

    assert "no location" in sync(world.rep, visits=[world.visit()])["visits"][0]["error"]


def test_visit_needs_the_reps_location(world):
    result = sync(world.rep, visits=[world.visit(latitude=None, longitude=None)])["visits"][0]

    assert "location is needed" in result["error"]


def test_order_needs_a_visit_to_that_store(world):
    other = Outlet.objects.create(
        code="OL2", name="Other", channel=world.channel, territory=world.home, distributor=world.distributor,
        latitude=SHOP[0], longitude=SHOP[1], status=Outlet.Status.APPROVED,
    )
    visit = world.visit(outletId=other.id)
    sync(world.rep, visits=[visit])

    no_visit = world.order(visitClientId=None)
    wrong_shop = world.order(visitClientId=visit["clientId"])

    results = sync(world.rep, orders=[no_visit, wrong_shop])["orders"]
    assert [row["ok"] for row in results] == [False, False]
    assert "visit to this store" in results[0]["error"]


def test_near_visit_is_in_range(world):
    sync(world.rep, visits=[world.visit()])

    assert Visit.objects.get().within_range is True


def test_no_order_visit_needs_a_reason(world):
    missing = world.visit(outcome="NON_PRODUCTIVE")
    given = world.visit(outcome="NON_PRODUCTIVE", reasonId=world.reason.id)

    results = sync(world.rep, visits=[missing, given])["visits"]

    assert [row["ok"] for row in results] == [False, True]


def test_new_outlet_waits_for_checks_and_is_not_duplicated(world):
    item = {"clientId": str(uuid.uuid4()), "name": "Fresh Mart", "nameBn": "ফ্রেশ মার্ট", "channelId": world.channel.id, "latitude": 23.81, "longitude": 90.41}

    first = sync(world.rep, newOutlets=[item])["newOutlets"][0]
    sync(world.rep, newOutlets=[item])

    outlet = Outlet.objects.get(pk=first["serverId"])
    assert outlet.status == "PENDING" and outlet.territory == world.home and outlet.distributor == world.distributor
    assert outlet.name_bn == "ফ্রেশ মার্ট" and outlet.code.startswith("OL")
    assert Outlet.objects.filter(name="Fresh Mart").count() == 1


def test_rep_can_fix_details_but_not_move_a_located_shop(world):
    sync(world.rep, outletUpdates=[{"outletId": world.outlet.id, "phone": "017", "latitude": 1.0, "longitude": 2.0}])

    world.outlet.refresh_from_db()
    assert world.outlet.phone == "017"
    assert (world.outlet.latitude, world.outlet.longitude) == SHOP


def test_rep_can_fill_in_a_missing_location(world):
    Outlet.objects.filter(pk=world.outlet.pk).update(latitude=None, longitude=None, location=None)

    sync(world.rep, outletUpdates=[{"outletId": world.outlet.id, "latitude": 23.9, "longitude": 90.5}])

    world.outlet.refresh_from_db()
    assert world.outlet.latitude == 23.9 and world.outlet.location is not None


def test_day_end_blocks_later_work_but_accepts_earlier_offline_work(world):
    before = (timezone.now() - timedelta(minutes=30)).isoformat()
    client_for(world.rep).post("/api/v1/field/day-end")
    client_for(world.rep).post("/api/v1/field/day-end")  # safe to repeat

    after = (timezone.now() + timedelta(seconds=1)).isoformat()  # clear of the clock's tick on Windows

    results = sync(world.rep, orders=[world.order(capturedAt=before), world.order(capturedAt=after)])["orders"]

    assert DayEnd.objects.count() == 1
    assert [row["ok"] for row in results] == [True, False]


def test_summary_and_month_progress(world):
    first = business_date().replace(day=1)
    MonthlyTarget.objects.create(employee=world.rep, month=first, amount="360.00")
    visit = world.visit()
    sync(world.rep, visits=[visit], orders=[world.order(visitClientId=visit["clientId"])])

    body = data(client_for(world.rep).get("/api/v1/field/summary"))

    assert body["today"]["visited"] == 1 and body["today"]["memos"] == 1
    assert body["today"]["value"] == "90.00" and body["today"]["planned"] == 1
    assert body["month"]["achieved"] == "90.00" and body["month"]["remaining"] == "270.00"
    assert body["month"]["percent"] == 25.0


def test_reports(world):
    visit = world.visit()
    closed = world.visit(outcome="NON_PRODUCTIVE", reasonId=world.reason.id)
    sync(world.rep, visits=[visit, closed], orders=[world.order(visitClientId=visit["clientId"])])
    client = client_for(world.rep)

    sku = data(client.get("/api/v1/field/reports/skus"))[0]
    assert (sku["quantity"], sku["cases"], sku["value"]) == (5, 0.5, "90.00")

    assert data(client.get("/api/v1/field/reports/outlets"))[0]["memos"] == 1

    kpi = data(client.get("/api/v1/field/reports/kpi"))
    assert (kpi["calls"], kpi["productive"], kpi["productivePercent"]) == (2, 1, 50.0)
    assert kpi["days"][0]["value"] == "90.00"

    events = data(client.get("/api/v1/field/reports/timeline"))
    assert {row["value"] for row in events} == {"90.00", None}


def test_photo_upload(world):
    item = world.visit()
    sync(world.rep, visits=[item])
    buffer = BytesIO()
    Image.new("RGB", (4, 4)).save(buffer, "JPEG")
    client = client_for(world.rep)
    url = f"/api/v1/field/visits/{item['clientId']}/photo"

    good = SimpleUploadedFile("shop.jpg", buffer.getvalue(), content_type="image/jpeg")
    assert client.post(url, {"photo": good}, format="multipart").status_code == 200

    wrong = SimpleUploadedFile("note.txt", b"hello", content_type="text/plain")
    assert client.post(url, {"photo": wrong}, format="multipart").status_code == 400

    other = SimpleUploadedFile("shop.jpg", buffer.getvalue(), content_type="image/jpeg")
    assert client_for(world.far_rep).post(url, {"photo": other}, format="multipart").status_code == 404


def test_panel_sees_orders_in_scope_and_can_cancel(world):
    sync(world.rep, orders=[world.order()])
    order = Order.objects.get()

    assert data(client_for(world.manager).get("/api/v1/orders"))["count"] == 1
    assert data(client_for(world.admin).get("/api/v1/orders"))["results"][0]["lines"][0]["sku"] == "S1"

    other_manager = User.objects.create_user(email="m2@x.test", password="pass-word-1", role=Role.MANAGER, division=world.khulna)
    assert data(client_for(other_manager).get("/api/v1/orders"))["count"] == 0

    client = client_for(world.manager)
    assert data(client.post(f"/api/v1/orders/{order.id}/cancel"))["status"] == "CANCELLED"
    assert client.post(f"/api/v1/orders/{order.id}/cancel").status_code == 400
    assert data(client_for(world.rep).get("/api/v1/field/summary"))["today"]["value"] == "0.00"


def test_panel_cannot_create_field_records(world):
    client = client_for(world.admin)

    assert client.post("/api/v1/orders", {}, format="json").status_code == 400
    assert client.post("/api/v1/visits", {}, format="json").status_code == 405


def test_overview_shows_sales(world):
    MonthlyTarget.objects.create(employee=world.rep, month=business_date().replace(day=1), amount="180.00")
    visit = world.visit()
    sync(world.rep, visits=[visit], orders=[world.order(visitClientId=visit["clientId"])])

    sales = data(client_for(world.admin).get("/api/v1/dashboard/overview"))["sales"]

    assert (sales["scheduled"], sales["calls"], sales["productive"]) == (1, 1, 1)
    assert sales["netOrder"] == "90.00" and sales["monthPercent"] == 50.0
