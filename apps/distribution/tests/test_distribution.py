"""Distribution: stock must always add up, money must always balance, and an
operator must only ever reach their own distributor."""

import json
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from catalog.models import Category, Product, ProductPrice
from common.dates import business_date
from common.roles import Role
from company.models import Division
from distribution import services
from distribution.models import StockMovement
from fieldwork.models import Order, OrderLine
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
        dhaka = Division.objects.create(name="Dhaka")
        khulna = Division.objects.create(name="Khulna")
        area = Area.objects.create(region=Region.objects.create(name="R", code="R"), name="A", code="A")
        home = Territory.objects.create(area=area, division=dhaka, name="Home", code="T1")
        away = Territory.objects.create(area=area, division=khulna, name="Away", code="T2")

        self.dist = Distributor.objects.create(code="D1", name="Alpha")
        self.dist.territories.set([home])
        self.other = Distributor.objects.create(code="D2", name="Beta")
        self.other.territories.set([away])

        def person(email, role, **extra):
            return User.objects.create_user(email=email, password="pass-word-1", first_name=email[0], role=role, **extra)

        self.admin = person("admin@x.test", Role.ADMIN)
        self.manager = person("manager@x.test", Role.MANAGER, division=dhaka)
        self.operator = person("op@x.test", Role.DISTRIBUTOR, distributor=self.dist)
        self.other_operator = person("op2@x.test", Role.DISTRIBUTOR, distributor=self.other)
        self.rep = person("rep@x.test", Role.EMPLOYEE, division=dhaka, territory=home)

        channel = OutletChannel.objects.create(name="Grocery")
        self.outlet = Outlet.objects.create(code="OL1", name="Shop", channel=channel, territory=home, distributor=self.dist, status="APPROVED")

        category = Category.objects.create(name="Snacks")
        self.crackers = Product.objects.create(sku="S1", name="Crackers", category=category, units_per_case=10)
        self.biscuit = Product.objects.create(sku="S2", name="Biscuit", category=category, units_per_case=10)
        for product, price in ((self.crackers, "18.00"), (self.biscuit, "27.00")):
            ProductPrice.objects.create(product=product, trade_price=price, mrp="40.00", effective_from=business_date() - timedelta(days=5))

    def stock(self, quantity, product=None):
        StockMovement.objects.create(
            distributor=self.dist, product=product or self.crackers, quantity=quantity,
            kind=StockMovement.Kind.RECEIPT, date=business_date(), created_by=self.admin,
        )

    def order(self, lines=None, percent="0"):
        lines = lines or [(self.crackers, 10)]
        gross = sum(Decimal("18.00") if product == self.crackers else Decimal("27.00") for product, _ in lines)
        order = Order.objects.create(
            client_id=uuid.uuid4(), employee=self.rep, outlet=self.outlet, distributor=self.dist, date=business_date(),
            captured_at=timezone.now(), gross_total=gross, discount_percent=Decimal(percent), total=gross,
        )
        for product, quantity in lines:
            price = Decimal("18.00") if product == self.crackers else Decimal("27.00")
            OrderLine.objects.create(order=order, product=product, quantity=quantity, trade_price=price, mrp="40.00", amount=price * quantity)
        return order

    def deliver(self, order, quantity=None, collected="0", user=None):
        lines = [{"orderLine": line.id, "quantity": line.quantity if quantity is None else quantity} for line in order.lines.all()]
        return client_for(user or self.operator).post("/api/v1/deliveries", {"order": order.id, "lines": lines, "collected": collected}, format="json")

    def level(self, product=None):
        return services.stock_levels(self.dist.id).get((product or self.crackers).id, 0)


@pytest.fixture
def world():
    return World()


def indent_body(world, quantity=100):
    return {"lines": [{"product": world.crackers.id, "quantity": quantity}]}


def test_stock_flows_from_indent_to_invoice_to_receipt(world):
    operator, admin = client_for(world.operator), client_for(world.admin)

    indent = data(operator.post("/api/v1/indents", indent_body(world), format="json"))
    assert indent["status"] == "REQUESTED" and indent["number"].startswith("IN")
    assert world.level() == 0

    assert operator.post(f"/api/v1/indents/{indent['id']}/approve").status_code == 403
    invoice = data(admin.post(f"/api/v1/indents/{indent['id']}/approve"))
    assert invoice["status"] == "ISSUED" and invoice["total"] == "1800.00"
    assert world.level() == 0  # billed, but not here yet

    url = f"/api/v1/primary-invoices/{invoice['id']}/receive"
    assert data(operator.post(url))["status"] == "RECEIVED"
    assert world.level() == 100

    assert operator.post(url).status_code == 400  # can't be received twice
    assert world.level() == 100


def test_indent_cannot_be_approved_twice(world):
    indent = data(client_for(world.operator).post("/api/v1/indents", indent_body(world), format="json"))
    admin = client_for(world.admin)

    admin.post(f"/api/v1/indents/{indent['id']}/approve")

    assert admin.post(f"/api/v1/indents/{indent['id']}/approve").status_code == 400


def test_full_delivery_reduces_stock_and_makes_an_invoice(world):
    world.stock(50)

    delivery = data(world.deliver(world.order(), collected="100.00"))

    assert delivery["number"].startswith("SI") and delivery["total"] == "180.00"
    assert world.level() == 40
    assert services.outlet_due(world.dist.id, world.outlet.id) == Decimal("80.00")


def test_short_delivery_bills_only_what_went_out(world):
    world.stock(50)

    delivery = data(world.deliver(world.order(), quantity=4))

    assert delivery["total"] == "72.00"
    assert world.level() == 46


def test_cannot_deliver_more_than_stock(world):
    world.stock(3)

    response = world.deliver(world.order())

    assert response.status_code == 400 and "Only 3 of Crackers" in message(response)
    assert world.level() == 3


def test_cannot_deliver_more_than_ordered(world):
    world.stock(50)

    assert world.deliver(world.order(), quantity=11).status_code == 400


def test_delivery_applies_the_order_discount_to_what_went_out(world):
    world.stock(50)

    delivery = data(world.deliver(world.order(percent="10"), quantity=5))

    assert (delivery["grossTotal"], delivery["discountAmount"], delivery["total"]) == ("90.00", "9.00", "81.00")


def test_order_can_only_be_delivered_once(world):
    world.stock(50)
    order = world.order()
    world.deliver(order)

    assert world.deliver(order).status_code == 400
    assert world.level() == 40


def test_cancelled_order_cannot_be_delivered(world):
    world.stock(50)
    order = world.order()
    Order.objects.filter(pk=order.pk).update(status=Order.Status.CANCELLED)

    assert world.deliver(order).status_code == 400


def test_delivered_order_cannot_be_cancelled(world):
    world.stock(50)
    order = world.order()
    world.deliver(order)

    assert "can't be cancelled" in message(client_for(world.admin).post(f"/api/v1/orders/{order.id}/cancel"))


def test_collected_cannot_exceed_the_invoice(world):
    world.stock(50)

    assert world.deliver(world.order(), collected="181.00").status_code == 400
    assert world.level() == 50  # nothing half-done


def test_delivering_nothing_is_refused(world):
    world.stock(50)

    assert world.deliver(world.order(), quantity=0).status_code == 400


def test_pending_list_drops_delivered_orders(world):
    world.stock(50)
    waiting, done = world.order(), world.order()
    world.deliver(done)

    rows = data(client_for(world.operator).get("/api/v1/deliveries/pending"))["results"]

    assert [row["id"] for row in rows] == [waiting.id]


def test_outlet_dues_and_payment(world):
    world.stock(50)
    world.deliver(world.order(), collected="30.00")
    operator = client_for(world.operator)

    row = data(operator.get("/api/v1/outlet-dues"))[0]
    assert (row["billed"], row["paid"], row["due"]) == ("180.00", "30.00", "150.00")

    too_much = {"outlet": world.outlet.id, "amount": "151.00"}
    assert "only owes 150.00" in message(operator.post("/api/v1/outlet-payments", too_much, format="json"))

    paid = data(operator.post("/api/v1/outlet-payments", {"outlet": world.outlet.id, "amount": "150.00"}, format="json"))
    assert paid[0]["due"] == "0.00"


def test_deposit_counts_only_once_confirmed(world):
    world.stock(0 + 1)
    operator, admin = client_for(world.operator), client_for(world.admin)
    indent = data(operator.post("/api/v1/indents", indent_body(world, 10), format="json"))
    invoice = data(admin.post(f"/api/v1/indents/{indent['id']}/approve"))
    operator.post(f"/api/v1/primary-invoices/{invoice['id']}/receive")

    body = {"date": str(business_date()), "amount": "100.00", "method": "BANK", "reference": "TX1"}
    deposit = data(operator.post("/api/v1/deposits", body, format="json"))
    assert data(operator.get("/api/v1/distribution/balance"))["balance"] == "180.00"

    assert operator.post(f"/api/v1/deposits/{deposit['id']}/confirm").status_code == 403
    admin.post(f"/api/v1/deposits/{deposit['id']}/confirm")

    balance = data(operator.get("/api/v1/distribution/balance"))
    assert (balance["received"], balance["deposits"], balance["balance"]) == ("180.00", "100.00", "80.00")
    assert admin.post(f"/api/v1/deposits/{deposit['id']}/reject").status_code == 400


def claim_body(world, kind="WAREHOUSE", quantity=5, **changes):
    return {"kind": kind, "lines": [{"product": world.crackers.id, "quantity": quantity}], **changes}


def test_warehouse_damage_needs_two_steps_and_removes_stock(world):
    world.stock(10)
    operator, manager, admin = client_for(world.operator), client_for(world.manager), client_for(world.admin)

    claim = data(operator.post("/api/v1/damage-claims", claim_body(world), format="json"))
    url = f"/api/v1/damage-claims/{claim['id']}"
    assert claim["total"] == "90.00"

    assert admin.post(f"{url}/approve").status_code == 400  # not verified
    assert operator.post(f"{url}/verify").status_code == 403
    assert manager.post(f"{url}/verify").status_code == 200
    assert manager.post(f"{url}/approve").status_code == 403
    assert world.level() == 10

    assert data(admin.post(f"{url}/approve"))["status"] == "APPROVED"
    assert world.level() == 5
    assert data(admin.get(f"/api/v1/distribution/balance?distributor={world.dist.id}"))["claims"] == "90.00"


def test_trade_damage_needs_an_outlet_and_leaves_stock_alone(world):
    world.stock(10)
    operator, manager, admin = client_for(world.operator), client_for(world.manager), client_for(world.admin)

    assert operator.post("/api/v1/damage-claims", claim_body(world, "TRADE"), format="json").status_code == 400

    claim = data(operator.post("/api/v1/damage-claims", claim_body(world, "TRADE", outlet=world.outlet.id), format="json"))
    manager.post(f"/api/v1/damage-claims/{claim['id']}/verify")
    admin.post(f"/api/v1/damage-claims/{claim['id']}/approve")

    assert world.level() == 10


def test_warehouse_claim_cannot_exceed_stock(world):
    world.stock(2)
    claim = data(client_for(world.operator).post("/api/v1/damage-claims", claim_body(world), format="json"))
    client_for(world.manager).post(f"/api/v1/damage-claims/{claim['id']}/verify")

    response = client_for(world.admin).post(f"/api/v1/damage-claims/{claim['id']}/approve")

    assert response.status_code == 400 and world.level() == 2


def test_claim_rejection_needs_a_reason(world):
    claim = data(client_for(world.operator).post("/api/v1/damage-claims", claim_body(world), format="json"))
    manager = client_for(world.manager)
    url = f"/api/v1/damage-claims/{claim['id']}/reject"

    assert manager.post(url, {}, format="json").status_code == 400
    assert data(manager.post(url, {"reason": "No proof"}, format="json"))["status"] == "REJECTED"


def test_adjustment_is_admin_only_needs_a_reason_and_stays_in_the_ledger(world):
    world.stock(10)
    body = {"distributor": world.dist.id, "product": world.crackers.id, "counted": 8, "note": "Count"}

    assert client_for(world.operator).post("/api/v1/stock/adjust", body, format="json").status_code == 403
    admin = client_for(world.admin)
    assert admin.post("/api/v1/stock/adjust", {**body, "note": ""}, format="json").status_code == 400
    assert admin.post("/api/v1/stock/adjust", body, format="json").status_code == 200

    assert world.level() == 8
    assert StockMovement.objects.filter(kind="ADJUSTMENT").get().quantity == -2
    assert admin.post("/api/v1/stock/adjust", body, format="json").status_code == 400  # already matches


def test_daily_stock_adds_up(world):
    yesterday = business_date() - timedelta(days=1)
    StockMovement.objects.create(distributor=world.dist, product=world.crackers, quantity=100, kind="RECEIPT", date=yesterday, created_by=world.admin)
    world.stock(20)
    world.deliver(world.order())

    body = data(client_for(world.operator).get("/api/v1/stock/daily"))
    row = body["rows"][0]

    assert (row["opening"], row["stockIn"], row["stockOut"], row["closing"]) == (100, 20, 10, 110)
    assert world.level() == 110


def test_stock_report(world):
    world.stock(25)

    row = data(client_for(world.operator).get("/api/v1/stock"))[0]

    assert (row["name"], row["quantity"], row["cases"]) == ("Crackers", 25, 2.5)


def test_order_vs_delivery(world):
    world.stock(50)
    world.deliver(world.order(), quantity=6)
    world.order([(world.biscuit, 4)])

    rows = {row["name"]: row for row in data(client_for(world.admin).get("/api/v1/reports/order-vs-delivery"))}

    assert (rows["Crackers"]["ordered"], rows["Crackers"]["delivered"], rows["Crackers"]["fillPercent"]) == (10, 6, 60.0)
    assert (rows["Biscuit"]["delivered"], rows["Biscuit"]["fillPercent"]) == (0, 0)


def test_operator_never_reaches_another_distributor(world):
    world.stock(10)
    order = world.order()
    body = data(client_for(world.operator).post("/api/v1/indents", indent_body(world), format="json"))
    other = client_for(world.other_operator)

    assert data(other.get("/api/v1/indents"))["count"] == 0
    assert other.get(f"/api/v1/indents/{body['id']}").status_code == 404
    assert data(other.get("/api/v1/deliveries/pending"))["count"] == 0
    assert world.deliver(order, user=world.other_operator).status_code == 404
    assert data(other.get(f"/api/v1/stock?distributor={world.dist.id}")) == []  # stays on their own


def test_operator_cannot_act_for_another_distributor(world):
    body = {**indent_body(world), "distributor": world.dist.id}

    created = data(client_for(world.other_operator).post("/api/v1/indents", body, format="json"))

    assert created["distributor"] == world.other.id


def test_manager_sees_only_their_division(world):
    data(client_for(world.other_operator).post("/api/v1/indents", indent_body(world), format="json"))

    assert data(client_for(world.manager).get("/api/v1/indents"))["count"] == 0
    assert client_for(world.manager).get(f"/api/v1/stock?distributor={world.other.id}").status_code == 404


def test_rep_is_kept_out(world):
    client = client_for(world.rep)

    for url in ("/api/v1/stock", "/api/v1/indents", "/api/v1/deliveries", "/api/v1/deposits", "/api/v1/damage-claims"):
        assert client.get(url).status_code == 403


def test_operator_sees_products_and_only_their_outlets(world):
    client = client_for(world.operator)

    assert data(client.get("/api/v1/products"))["count"] == 2
    assert data(client.get("/api/v1/outlets"))["count"] == 1
    assert data(client_for(world.other_operator).get("/api/v1/outlets"))["count"] == 0
    assert client.post("/api/v1/products", {}, format="json").status_code == 403


def test_admin_creates_an_operator(world):
    body = {
        "firstName": "New", "lastName": "Operator", "email": "new@x.test", "password": "Fresh-pass-77",
        "confirmPassword": "Fresh-pass-77", "distributor": world.dist.id,
    }
    admin = client_for(world.admin)

    assert client_for(world.manager).post("/api/v1/user/create/operator", body, format="json").status_code == 403
    assert admin.post("/api/v1/user/create/operator", {**body, "distributor": None}, format="json").status_code == 400
    assert admin.post("/api/v1/user/create/operator", body, format="json").status_code in (200, 201)

    created = User.objects.get(email="new@x.test")
    assert created.role == Role.DISTRIBUTOR and created.distributor == world.dist and created.is_account_completed


def test_operator_cannot_see_staff_or_their_data(world):
    client = client_for(world.operator)

    assert data(client.get("/api/v1/user/others"))["count"] == 0
    assert client.get(f"/api/v1/user/{world.rep.id}").status_code == 403
    assert client.get(f"/api/v1/location/snapshots/{world.rep.id}").status_code == 403
    for url in ("/api/v1/dashboard/overview", "/api/v1/orders", "/api/v1/distributors", "/api/v1/location/live", "/api/v1/attendance/roster"):
        assert client.get(url).status_code == 403


def sales(client, **params):
    return data(client.get("/api/v1/reports/sales", params))["rows"]


def test_sales_report_by_rep_counts_live_orders_and_delivered_value(world):
    world.stock(50)
    world.deliver(world.order(), quantity=5)
    world.order()
    Order.objects.filter(pk=world.order().pk).update(status=Order.Status.CANCELLED)

    row = sales(client_for(world.admin), group="rep")[0]

    assert (row["name"], row["orders"], row["delivered"]) == ("r", 2, "90.00")


def test_sales_report_groups(world):
    world.stock(50)
    world.deliver(world.order())
    admin = client_for(world.admin)

    assert sales(admin, group="outlet")[0]["name"] == "Shop"
    assert sales(admin, group="territory")[0]["name"] == "Home"
    assert sales(admin, group="distributor")[0]["name"] == "Alpha"

    product = sales(admin, group="product")[0]
    assert (product["name"], product["units"], product["deliveredUnits"], product["ordered"], product["delivered"]) == ("Crackers", 10, 10, "180.00", "180.00")


def test_sales_report_date_range_and_bad_input(world):
    world.order()
    admin = client_for(world.admin)
    earlier = str(business_date() - timedelta(days=40))
    before = str(business_date() - timedelta(days=39))

    assert sales(admin, **{"from": earlier, "to": before}) == []
    assert admin.get("/api/v1/reports/sales", {"from": str(business_date()), "to": earlier}).status_code == 400
    assert admin.get("/api/v1/reports/sales", {"group": "nonsense"}).status_code == 400


def test_sales_report_stays_in_scope(world):
    world.order()

    assert sales(client_for(world.other_operator)) == []
    assert sales(client_for(world.other_operator), distributor=world.dist.id) == []
    assert len(sales(client_for(world.operator))) == 1
    assert len(sales(client_for(world.manager))) == 1
    assert client_for(world.rep).get("/api/v1/reports/sales").status_code == 403


def test_manager_sales_exclude_other_divisions_of_a_shared_distributor(world):
    world.dist.territories.add(world.outlet.territory, Territory.objects.get(code="T2"))
    Outlet.objects.filter(pk=world.outlet.pk).update(territory=Territory.objects.get(code="T2"))
    world.order()

    assert sales(client_for(world.manager)) == []


def test_stock_and_money_summaries(world):
    world.stock(10)
    world.deliver(world.order(), quantity=5, collected="50.00")
    admin = client_for(world.admin)

    stock = next(row for row in data(admin.get("/api/v1/reports/stock-summary")) if row["name"] == "Alpha")
    assert (stock["units"], stock["value"]) == (5, "90.00")

    row = next(row for row in data(admin.get("/api/v1/reports/money-summary")) if row["name"] == "Alpha")
    assert (row["sold"], row["collected"], row["outletDue"]) == ("90.00", "50.00", "40.00")

    assert [row["name"] for row in data(client_for(world.manager).get("/api/v1/reports/stock-summary"))] == ["Alpha"]
    assert client_for(world.operator).get("/api/v1/reports/stock-summary").status_code == 403
    assert client_for(world.operator).get("/api/v1/reports/money-summary").status_code == 403
