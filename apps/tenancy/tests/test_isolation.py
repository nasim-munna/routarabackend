"""One company must never see, change or count another company's data.

Company B is filled with records whose names contain SECRET. Then every API
address is called as Company A's admin, and none may show SECRET. The list of
addresses is read from the URL setup, so a new endpoint is checked too."""

import json
import re
import uuid
from datetime import timedelta

import pytest
from django.urls import URLPattern, URLResolver, get_resolver
from django.utils import timezone
from rest_framework.test import APIClient

from attendance.models import Attendance
from catalog.models import Category, Offer, Product, ProductPrice
from common.dates import business_date
from common.roles import Role
from company.models import Division
from conversation.models import Conversation, ConversationParticipant, Message
from distribution.models import Deposit, Indent, IndentLine, StockMovement
from expenses.models import Expense
from fieldwork.models import FieldSettings, NonProductiveReason, Order, OrderLine, Visit
from leave.models import LeaveRequest
from location.models import LocationSnapshot
from planning.models import Beat, BeatOutlet, ItineraryDay, MonthlyTarget
from tenancy.context import CompanyScopeError, all_companies, use_company
from tenancy.models import Company
from tenancy.services import next_number
from territory.models import Area, Region, Territory
from trade.models import Distributor, Outlet, OutletChannel
from users.models import User

pytestmark = pytest.mark.django_db

SECRET = "SECRET"


def client_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


def person(email, role, **extra):
    return User.objects.create_user(email=email, password="pass-word-1", first_name=email.split("@")[0], role=role, **extra)


def build_company(tag, label):
    """A small but complete company. Names include `label`."""
    dhaka = Division.objects.create(name="Dhaka")
    region = Region.objects.create(name=f"{label} region", code="R1")
    area = Area.objects.create(region=region, name=f"{label} area", code="A1")
    home = Territory.objects.create(area=area, division=dhaka, name=f"{label} territory", code="T1")
    distributor = Distributor.objects.create(code="D1", name=f"{label} distributor")
    distributor.territories.set([home])
    channel = OutletChannel.objects.create(name=f"{label} channel")
    outlet = Outlet.objects.create(
        code="OL1", name=f"{label} outlet", channel=channel, territory=home, distributor=distributor, status="APPROVED",
        latitude=23.8, longitude=90.4,
    )
    category = Category.objects.create(name=f"{label} category")
    product = Product.objects.create(sku="P1", name=f"{label} product", category=category)
    ProductPrice.objects.create(product=product, trade_price="10.00", mrp="12.00", effective_from=business_date() - timedelta(days=3))
    Offer.objects.create(title=f"{label} offer", start_date=business_date(), end_date=business_date() + timedelta(days=9))
    reason = NonProductiveReason.objects.create(name=f"{label} reason")

    admin = person(f"admin@{tag}.test", Role.ADMIN, last_name=label)
    manager = person(f"manager@{tag}.test", Role.MANAGER, division=dhaka, last_name=label)
    rep = person(f"rep@{tag}.test", Role.EMPLOYEE, division=dhaka, territory=home, last_name=label)
    operator = person(f"op@{tag}.test", Role.DISTRIBUTOR, distributor=distributor, last_name=label)

    beat = Beat.objects.create(territory=home, name=f"{label} beat", code="B1")
    BeatOutlet.objects.create(beat=beat, outlet=outlet, sequence=1)
    ItineraryDay.objects.create(employee=rep, date=business_date(), beat=beat)
    MonthlyTarget.objects.create(employee=rep, month=business_date().replace(day=1), amount="1000.00")
    FieldSettings.load()

    now = timezone.now()
    Attendance.objects.create(user=rep, date=business_date(), timestamp=now, type=Attendance.Type.CHECK_IN, latitude=23.8, longitude=90.4)
    LocationSnapshot.objects.create(user=rep, latitude=23.8, longitude=90.4)
    visit = Visit.objects.create(
        client_id=uuid.uuid4(), employee=rep, outlet=outlet, beat=beat, date=business_date(), captured_at=now,
        outcome=Visit.Outcome.NON_PRODUCTIVE, reason=reason, note=f"{label} note",
    )
    order = Order.objects.create(
        client_id=uuid.uuid4(), visit=None, employee=rep, outlet=outlet, distributor=distributor, date=business_date(),
        captured_at=now, gross_total="100.00", total="100.00", note=f"{label} order",
    )
    OrderLine.objects.create(order=order, product=product, quantity=10, trade_price="10.00", mrp="12.00", amount="100.00")
    StockMovement.objects.create(
        distributor=distributor, product=product, quantity=50, kind=StockMovement.Kind.RECEIPT, date=business_date(),
        note=f"{label} stock", created_by=admin,
    )
    indent = Indent.objects.create(distributor=distributor, date=business_date(), note=f"{label} indent", created_by=operator)
    IndentLine.objects.create(indent=indent, product=product, quantity=5)
    Deposit.objects.create(
        distributor=distributor, date=business_date(), amount="50.00", method=Deposit.Method.CASH,
        reference=f"{label} deposit", created_by=operator,
    )
    LeaveRequest.objects.create(employee=rep, kind=LeaveRequest.Kind.SICK, start_date=business_date(), end_date=business_date(), reason=f"{label} leave")
    Expense.objects.create(employee=rep, date=business_date(), category=Expense.Category.FOOD, amount="20.00", note=f"{label} expense")

    conversation = Conversation.objects.create(id=Conversation.make_id(admin.id, rep.id), name=f"{label} chat")
    for user in (admin, rep):
        ConversationParticipant.objects.create(conversation=conversation, user=user, role=user.role)
    Message.objects.create(conversation=conversation, sender=admin, message=f"{label} message")

    return {"admin": admin, "manager": manager, "rep": rep, "operator": operator, "outlet": outlet, "product": product,
            "channel": channel, "territory": home, "distributor": distributor, "order": order, "conversation": conversation}


@pytest.fixture(autouse=True)
def fake_redis(monkeypatch):
    import fakeredis

    from location import redis_client

    fake = fakeredis.FakeStrictRedis(decode_responses=True)
    monkeypatch.setattr(redis_client, "_client", fake)
    return fake


@pytest.fixture
def companies():
    first = Company.objects.get_or_create(slug="main", defaults={"name": "Main company"})[0]
    second = Company.objects.create(name="Other company", slug="other")
    a = build_company("a", "Plain")
    with use_company(second):
        b = build_company("b", SECRET)
        with all_companies():
            ids = set()
            for model in (Region, Area, Territory, Distributor, OutletChannel, Outlet, Category, Product, Offer, Beat,
                          Order, Visit, Indent, Deposit, LeaveRequest, Expense, NonProductiveReason):
                ids.update(model.all_companies.filter(company=second).values_list("id", flat=True))
            ids.update(User.objects.filter(company=second).values_list("id", flat=True))
    return first, second, a, b, sorted(ids)


def api_routes():
    routes = []

    def walk(patterns, prefix):
        for pattern in patterns:
            if isinstance(pattern, URLResolver):
                walk(pattern.url_patterns, prefix + str(pattern.pattern))
            elif isinstance(pattern, URLPattern):
                routes.append(prefix + str(pattern.pattern))

    walk(get_resolver().url_patterns, "")
    cleaned = set()
    for route in routes:
        if not route.startswith("api/v1/") or "format" in route:
            continue
        cleaned.add(route.replace("^", "").replace("$", "").replace("\\", ""))
    return sorted(cleaned)


PARAM = re.compile(r"\(\?P<\w+>[^)]*\)|<(?:\w+:)?\w+>")


def addresses(ids, conversation_id):
    for route in api_routes():
        params = PARAM.findall(route)
        if not params:
            yield "/" + route, False
        elif len(params) == 1:
            values = [conversation_id] if "conversation" in route else ids
            for value in values:
                yield "/" + PARAM.sub(str(value), route), True


def test_no_address_shows_another_companys_data(companies):
    _, _, a, b, ids = companies
    admin = client_for(a["admin"])
    others = [client_for(a[role]) for role in ("manager", "rep", "operator")]
    checked = 0
    for address, has_id in addresses(ids, b["conversation"].id):
        # Every role reads the list pages; the admin, who can open the most,
        # also tries every one of Company B's ids.
        for client in [admin] if has_id else [admin, *others]:
            response = client.get(address)
            assert response.status_code < 500, f"{address} failed with {response.status_code}"
            assert SECRET not in response.content.decode(), f"{address} showed another company's data"
            checked += 1
    assert checked > 100


def test_another_companys_records_cant_be_changed(companies):
    _, _, a, b, _ = companies
    admin = client_for(a["admin"])

    assert admin.patch(f"/api/v1/outlets/{b['outlet'].id}", {"name": "Taken"}, format="json").status_code == 404
    assert admin.delete(f"/api/v1/products/{b['product'].id}").status_code == 404
    with all_companies():
        assert Outlet.all_companies.get(pk=b["outlet"].id).name == f"{SECRET} outlet"
        assert Product.all_companies.get(pk=b["product"].id).is_active


def test_records_cant_point_at_another_companys_records(companies):
    _, _, a, b, _ = companies
    body = {
        "name": "New shop", "channel": b["channel"].id, "territory": b["territory"].id,
        "distributor": b["distributor"].id, "latitude": 23.8, "longitude": 90.4,
    }

    assert client_for(a["admin"]).post("/api/v1/outlets", body, format="json").status_code == 400
    with all_companies():
        assert not Outlet.all_companies.filter(name="New shop").exists()


def test_sign_in_finds_the_user_and_works_in_their_company(companies):
    _, second, _, b, _ = companies
    response = APIClient().post("/api/v1/auth/login", {"email": "admin@b.test", "password": "pass-word-1"}, format="json")
    assert response.status_code == 200, response.content
    token = json.loads(response.content)["data"]["accessToken"]

    client = APIClient()
    client.credentials(HTTP_AUTHORIZATION=f"Bearer {token}")
    outlets = client.get("/api/v1/outlets")
    assert outlets.status_code == 200
    assert f"{SECRET} outlet" in outlets.content.decode()
    assert "Plain outlet" not in outlets.content.decode()


def test_names_and_codes_only_clash_inside_one_company(companies):
    first, second, _, _, _ = companies
    # Both companies already have region R1, product P1 and outlet OL1.
    with all_companies():
        assert Region.all_companies.filter(code="R1").count() == 2
        assert Product.all_companies.filter(sku="P1").count() == 2

    response = client_for(companies[2]["admin"]).post("/api/v1/regions", {"name": "Again", "code": "R1"}, format="json")
    assert response.status_code == 400
    assert "already used" in json.loads(response.content)["message"]


def test_running_numbers_start_at_one_in_each_company(companies):
    first, second, _, _, _ = companies
    assert next_number("TEST") == 1
    assert next_number("TEST") == 2
    with use_company(second):
        assert next_number("TEST") == 1


def test_company_data_needs_a_company():
    with use_company(None):
        with pytest.raises(CompanyScopeError):
            list(Outlet.objects.all())
        with pytest.raises(CompanyScopeError):
            Region(name="Loose", code="L").save()


def test_records_cant_be_saved_into_another_company(companies):
    _, second, a, b, _ = companies
    with all_companies():
        outlet = Outlet.all_companies.get(pk=b["outlet"].id)
    outlet.name = "Moved"
    with pytest.raises(CompanyScopeError):
        outlet.save()


def test_background_jobs_use_each_companys_own_settings(companies, fake_redis):
    from location import redis_client
    from location.tasks import flush_location_snapshots

    first, second, a, b, _ = companies
    fake = fake_redis
    for rep in (a["rep"], b["rep"]):
        fake.set(redis_client.live_location_key(rep.id), json.dumps({"lat": 23.8, "lng": 90.4, "synced_at": timezone.now().timestamp()}))
        fake.sadd(redis_client.LIVE_INDEX_KEY, rep.id)

    assert flush_location_snapshots() == 2
    with all_companies():
        assert LocationSnapshot.all_companies.filter(user=b["rep"], company=second).count() == 2
        assert LocationSnapshot.all_companies.filter(user=a["rep"], company=first).count() == 2
