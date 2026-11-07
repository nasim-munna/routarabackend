"""Leave, expenses, offers, chat over the API, and a rep's own orders and dues."""

import json
import uuid
from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from attendance.services import get_roster
from catalog.models import Category, Offer, Product
from common.dates import business_date
from common.roles import Role
from company.models import Division
from conversation.services import create_conversation
from distribution import services as distribution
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


@pytest.fixture
def team():
    class Team:
        pass

    t = Team()
    dhaka = Division.objects.create(name="Dhaka")
    khulna = Division.objects.create(name="Khulna")
    area = Area.objects.create(region=Region.objects.create(name="R", code="R"), name="A", code="A")
    t.home = Territory.objects.create(area=area, division=dhaka, name="Home", code="T1")

    def person(email, role, **extra):
        return User.objects.create_user(email=email, password="pass-word-1", first_name=email[0].upper(), role=role, is_account_completed=True, **extra)

    t.admin = person("admin@x.test", Role.ADMIN)
    t.manager = person("manager@x.test", Role.MANAGER, division=dhaka)
    t.far_manager = person("far@x.test", Role.MANAGER, division=khulna)
    t.rep = person("rep@x.test", Role.EMPLOYEE, division=dhaka, territory=t.home)
    t.other_rep = person("other@x.test", Role.EMPLOYEE, division=dhaka, territory=t.home)
    t.today = business_date()
    return t


def leave_body(team, start=0, end=1, kind="SICK"):
    return {"kind": kind, "startDate": str(team.today + timedelta(days=start)), "endDate": str(team.today + timedelta(days=end)), "reason": "Fever"}


def ask_leave(team, **changes):
    return data(client_for(team.rep).post("/api/v1/leave-requests", leave_body(team, **changes), format="json"))


def test_rep_asks_and_manager_approves_leave(team):
    created = ask_leave(team)
    assert (created["status"], created["days"]) == ("PENDING", 2)

    url = f"/api/v1/leave-requests/{created['id']}"
    assert client_for(team.rep).post(f"{url}/approve").status_code == 403
    assert client_for(team.far_manager).post(f"{url}/approve").status_code == 404
    assert data(client_for(team.manager).post(f"{url}/approve"))["status"] == "APPROVED"
    assert client_for(team.admin).post(f"{url}/reject", {"reason": "No"}, format="json").status_code == 400


def test_leave_dates_are_checked(team):
    client = client_for(team.rep)

    assert client.post("/api/v1/leave-requests", leave_body(team, start=3, end=1), format="json").status_code == 400
    ask_leave(team, start=0, end=4)
    clash = client.post("/api/v1/leave-requests", leave_body(team, start=4, end=6), format="json")
    assert clash.status_code == 400 and "already have leave" in message(clash)


def test_cancelled_leave_frees_the_dates_and_only_the_owner_cancels(team):
    created = ask_leave(team)
    url = f"/api/v1/leave-requests/{created['id']}/cancel"

    assert client_for(team.manager).post(url).status_code == 403
    assert data(client_for(team.rep).post(url))["status"] == "CANCELLED"
    assert client_for(team.rep).post("/api/v1/leave-requests", leave_body(team), format="json").status_code == 201


def test_rejection_needs_a_reason_and_is_shown(team):
    created = ask_leave(team)
    url = f"/api/v1/leave-requests/{created['id']}/reject"
    manager = client_for(team.manager)

    assert manager.post(url, {}, format="json").status_code == 400
    assert data(manager.post(url, {"reason": "Busy week"}, format="json"))["rejectionReason"] == "Busy week"


def test_people_only_see_what_they_should(team):
    ask_leave(team)

    assert data(client_for(team.other_rep).get("/api/v1/leave-requests"))["count"] == 0
    assert data(client_for(team.rep).get("/api/v1/leave-requests"))["count"] == 1
    assert data(client_for(team.manager).get("/api/v1/leave-requests"))["count"] == 1
    assert data(client_for(team.far_manager).get("/api/v1/leave-requests"))["count"] == 0
    assert data(client_for(team.admin).get("/api/v1/leave-requests"))["count"] == 1


def test_manager_cannot_decide_their_own_leave(team):
    created = data(client_for(team.manager).post("/api/v1/leave-requests", leave_body(team), format="json"))
    url = f"/api/v1/leave-requests/{created['id']}/approve"

    assert client_for(team.manager).post(url).status_code == 403
    assert client_for(team.admin).post(url).status_code == 200


def test_admin_cannot_ask_for_leave(team):
    assert client_for(team.admin).post("/api/v1/leave-requests", leave_body(team), format="json").status_code == 403


def test_roster_shows_approved_leave_not_absent(team):
    created = ask_leave(team)
    client_for(team.manager).post(f"/api/v1/leave-requests/{created['id']}/approve")

    rows = {row["user_id"]: row["status"] for row in get_roster(team.manager, team.today)}

    assert rows[team.rep.id] == "ON_LEAVE"
    assert rows[team.other_rep.id] == "ABSENT"


def expense_body(team, **changes):
    return {"date": str(team.today), "category": "TRANSPORT", "amount": "120.50", "note": "Bus", **changes}


def test_expense_flow(team):
    rep = client_for(team.rep)
    created = data(rep.post("/api/v1/expenses", expense_body(team), format="json"))
    assert (created["status"], created["amount"]) == ("PENDING", "120.50")

    url = f"/api/v1/expenses/{created['id']}"
    assert rep.post(f"{url}/approve").status_code == 403
    assert data(client_for(team.manager).post(f"{url}/approve"))["status"] == "APPROVED"


def test_expense_rules(team):
    rep = client_for(team.rep)

    assert rep.post("/api/v1/expenses", expense_body(team, amount="0"), format="json").status_code == 400
    assert rep.post("/api/v1/expenses", expense_body(team, date=str(team.today + timedelta(days=1))), format="json").status_code == 400


def test_offers_show_current_ones_to_reps_and_only_admins_write(team):
    Offer.objects.create(title="Now", start_date=team.today, end_date=team.today + timedelta(days=3))
    Offer.objects.create(title="Past", start_date=team.today - timedelta(days=9), end_date=team.today - timedelta(days=1))
    Offer.objects.create(title="Off", start_date=team.today, end_date=team.today, is_active=False)

    assert [row["title"] for row in data(client_for(team.rep).get("/api/v1/offers"))["results"]] == ["Now"]
    assert data(client_for(team.admin).get("/api/v1/offers"))["count"] == 3

    body = {"title": "New", "startDate": str(team.today), "endDate": str(team.today)}
    assert client_for(team.rep).post("/api/v1/offers", body, format="json").status_code == 403
    assert client_for(team.manager).post("/api/v1/offers", body, format="json").status_code == 403
    assert client_for(team.admin).post("/api/v1/offers", body, format="json").status_code == 201
    bad = {**body, "endDate": str(team.today - timedelta(days=1))}
    assert client_for(team.admin).post("/api/v1/offers", bad, format="json").status_code == 400


def test_chat_over_the_api(team):
    conversation, _ = create_conversation(team.rep, team.manager.id)
    url = f"/api/v1/conversation/{conversation.id}/messages"
    rep, manager = client_for(team.rep), client_for(team.manager)

    assert rep.post(url, {"message": "  "}, format="json").status_code == 400
    assert rep.post(url, {"message": "Hello"}, format="json").status_code in (200, 201)
    manager.post(url, {"message": "Hi"}, format="json")

    rows = data(rep.get(url, {"latest": "true"}))["results"]
    assert [row["message"] for row in rows] == ["Hi", "Hello"]

    listed = data(manager.get("/api/v1/conversation"))["results"][0]
    assert listed["lastMessage"]["message"] == "Hi"


def test_outsider_cannot_read_or_post(team):
    conversation, _ = create_conversation(team.rep, team.manager.id)
    url = f"/api/v1/conversation/{conversation.id}/messages"
    outsider = client_for(team.other_rep)

    assert outsider.post(url, {"message": "Hi"}, format="json").status_code == 400
    assert outsider.get(url).status_code == 400


@pytest.fixture
def sale(team):
    distributor = Distributor.objects.create(code="D1", name="Alpha")
    outlet = Outlet.objects.create(code="OL1", name="Shop", channel=OutletChannel.objects.create(name="G"), territory=team.home, distributor=distributor, status="APPROVED")
    product = Product.objects.create(sku="S1", name="Crackers", category=Category.objects.create(name="C"), units_per_case=10)
    StockMovement.objects.create(distributor=distributor, product=product, quantity=50, kind="RECEIPT", date=team.today, created_by=team.admin)

    def order(quantity=10):
        total = Decimal("18.00") * quantity
        made = Order.objects.create(
            client_id=uuid.uuid4(), employee=team.rep, outlet=outlet, distributor=distributor, date=team.today,
            captured_at=timezone.now(), gross_total=total, total=total,
        )
        OrderLine.objects.create(order=made, product=product, quantity=quantity, trade_price="18.00", mrp="20.00", amount=total)
        return made

    class Sale:
        pass

    s = Sale()
    s.order, s.outlet, s.distributor = order, outlet, distributor
    return s


def deliver(team, order, quantity, collected=Decimal("0")):
    line = order.lines.get()
    return distribution.deliver(team.admin, order, {line.id: quantity}, collected)


def test_rep_sees_delivery_status_of_their_orders(team, sale):
    waiting, short, full, cancelled = sale.order(), sale.order(), sale.order(), sale.order()
    deliver(team, short, 4)
    deliver(team, full, 10)
    Order.objects.filter(pk=cancelled.pk).update(status=Order.Status.CANCELLED)

    rows = {row["id"]: row for row in data(client_for(team.rep).get("/api/v1/field/orders"))}

    assert rows[waiting.id]["deliveryStatus"] == "WAITING"
    assert (rows[short.id]["deliveryStatus"], rows[short.id]["deliveredTotal"]) == ("PARTIAL", "72.00")
    assert rows[full.id]["deliveryStatus"] == "DELIVERED"
    assert rows[cancelled.id]["deliveryStatus"] == "CANCELLED"
    assert data(client_for(team.other_rep).get("/api/v1/field/orders")) == []


def test_rep_sees_what_outlets_in_their_territory_owe(team, sale):
    deliver(team, sale.order(), 10, Decimal("30.00"))

    rows = data(client_for(team.rep).get("/api/v1/field/dues"))

    assert (rows[0]["name"], rows[0]["due"]) == ("Shop", "150.00")
    assert client_for(team.admin).get("/api/v1/field/dues").status_code == 403


def test_paid_outlets_leave_the_dues_list(team, sale):
    deliver(team, sale.order(), 10, Decimal("180.00"))

    assert data(client_for(team.rep).get("/api/v1/field/dues")) == []
