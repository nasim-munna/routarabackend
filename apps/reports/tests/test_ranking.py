"""Salesperson ranking: the numbers, the order, who sees whom, and movement."""

import json
import uuid
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from rest_framework.test import APIClient

from common.roles import Role
from company.models import Division
from fieldwork.models import Order, Visit
from planning.models import MonthlyTarget
from reports import ranking
from territory.models import Area, Region, Territory
from trade.models import Distributor, Outlet, OutletChannel
from users.models import User

pytestmark = pytest.mark.django_db

TODAY = date(2026, 11, 20)  # a Friday


def client_for(user):
    client = APIClient()
    client.force_authenticate(user)
    return client


class World:
    def __init__(self):
        self.dhaka = Division.objects.create(name="Dhaka")
        self.khulna = Division.objects.create(name="Khulna")
        area = Area.objects.create(region=Region.objects.create(name="R", code="R"), name="A", code="A")
        home = Territory.objects.create(area=area, division=self.dhaka, name="Gulshan", code="T1")
        away = Territory.objects.create(area=area, division=self.khulna, name="Sonadanga", code="T2")
        self.distributor = Distributor.objects.create(code="D1", name="Alpha")
        channel = OutletChannel.objects.create(name="Grocery")
        self.shops = [
            Outlet.objects.create(code=f"OL{n}", name=f"Shop {n}", channel=channel, territory=home, distributor=self.distributor, status="APPROVED")
            for n in range(3)
        ]

        def person(email, role, division=None, territory=None, first=None):
            return User.objects.create_user(
                email=email, password="pass-word-1", role=role, division=division, territory=territory, first_name=first or email.split("@")[0]
            )

        self.admin = person("admin@x.test", Role.ADMIN)
        self.manager = person("manager@x.test", Role.MANAGER, self.dhaka)
        self.amy = person("amy@x.test", Role.EMPLOYEE, self.dhaka, home, "Amy")
        self.bob = person("bob@x.test", Role.EMPLOYEE, self.dhaka, home, "Bob")
        self.cat = person("cat@x.test", Role.EMPLOYEE, self.dhaka, home, "Cat")
        self.kim = person("kim@x.test", Role.EMPLOYEE, self.khulna, away, "Kim")
        self.operator = User.objects.create_user(
            email="op@x.test", password="pass-word-1", role=Role.DISTRIBUTOR, distributor=self.distributor
        )

    def order(self, rep, total, day=TODAY, shop=0, status=Order.Status.SUBMITTED):
        return Order.objects.create(
            client_id=uuid.uuid4(), employee=rep, outlet=self.shops[shop], distributor=self.distributor, date=day,
            captured_at=datetime(day.year, day.month, day.day, 6, tzinfo=timezone.utc), gross_total=total, total=total, status=status,
        )

    def visit(self, rep, productive, day=TODAY, shop=0):
        return Visit.objects.create(
            client_id=uuid.uuid4(), employee=rep, outlet=self.shops[shop], date=day,
            captured_at=datetime(day.year, day.month, day.day, 6, tzinfo=timezone.utc),
            outcome=Visit.Outcome.PRODUCTIVE if productive else Visit.Outcome.NON_PRODUCTIVE,
        )


@pytest.fixture
def world():
    return World()


def board(viewer, **params):
    return ranking.leaderboard(viewer, today=TODAY, **params)


def test_sales_ranking_counts_submitted_orders_and_shares_ties(world):
    world.order(world.amy, "500.00")
    world.order(world.amy, "250.00", shop=1)
    world.order(world.bob, "750.00")
    world.order(world.cat, "300.00")
    world.order(world.cat, "9999.00", status=Order.Status.CANCELLED)

    rows = board(world.manager)["rows"]
    assert [(row["name"], row["rank"], row["sales"]) for row in rows] == [
        ("Amy", 1, "750.00"),  # same sales as Bob, but more orders
        ("Bob", 2, "750.00"),
        ("Cat", 3, "300.00"),
    ]
    amy = rows[0]
    assert (amy["orders"], amy["outlets"], amy["averageOrder"] if "averageOrder" in amy else amy["average_order"]) == (2, 2, "375.00")


def test_equal_scores_share_a_rank(world):
    world.order(world.amy, "100.00")
    world.order(world.bob, "100.00")
    rows = board(world.manager, measure="orders")["rows"]
    assert [row["rank"] for row in rows] == [1, 1, 3]


def test_achievement_uses_the_target_for_the_days_covered(world):
    MonthlyTarget.objects.create(employee=world.amy, month=date(2026, 11, 1), amount="3000.00")
    world.order(world.amy, "500.00", day=date(2026, 11, 5))
    rows = board(world.manager, period="custom", first=date(2026, 11, 1), last=date(2026, 11, 10))["rows"]
    amy = next(row for row in rows if row["name"] == "Amy")
    assert amy["target"] == "1000.00" and amy["achievement"] == 50.0
    # No target means no achievement, and it sorts last when ranking by it.
    by_achievement = board(world.manager, measure="achievement")["rows"]
    assert by_achievement[0]["name"] == "Amy" and by_achievement[-1]["achievement"] is None


def test_strike_rate_ranks_reps_who_turn_visits_into_orders(world):
    for productive in (True, True, False, False):
        world.visit(world.amy, productive)
    world.visit(world.bob, True)
    rows = board(world.manager, measure="strike_rate")["rows"]
    assert [(row["name"], row["strike_rate"]) for row in rows[:2]] == [("Bob", 100.0), ("Amy", 50.0)]


def test_movement_since_the_previous_period(world):
    world.order(world.bob, "900.00", day=date(2026, 10, 10))
    world.order(world.amy, "100.00", day=date(2026, 10, 10))
    world.order(world.amy, "800.00")
    world.order(world.bob, "200.00")

    rows = {row["name"]: row for row in board(world.manager)["rows"]}
    assert (rows["Amy"]["rank_change"], rows["Bob"]["rank_change"]) == (1, -1)
    assert rows["Cat"]["rank_change"] is None  # nothing to compare with


def test_week_starts_on_saturday_and_compares_with_last_week():
    (first, last), (before_first, before_last) = ranking.period_range("week", TODAY)
    assert first == date(2026, 11, 14) and first.weekday() == 5 and last == TODAY
    assert (before_first, before_last) == (date(2026, 11, 7), date(2026, 11, 13))
    (_, _), (month_before_first, month_before_last) = ranking.period_range("month", date(2026, 3, 31))
    assert (month_before_first, month_before_last) == (date(2026, 2, 1), date(2026, 2, 28))


def test_who_sees_whom(world):
    for rep in (world.amy, world.bob, world.cat, world.kim):
        world.order(rep, "100.00")

    assert {row["name"] for row in board(world.admin)["rows"]} == {"Amy", "Bob", "Cat", "Kim"}
    assert {row["name"] for row in board(world.admin, division_id=world.khulna.id)["rows"]} == {"Kim"}
    assert {row["name"] for row in board(world.manager)["rows"]} == {"Amy", "Bob", "Cat"}

    mine = board(world.bob)
    assert {row["name"] for row in mine["rows"]} == {"Amy", "Bob", "Cat"} and mine["me"]["name"] == "Bob"


def test_reps_see_the_top_ten_and_their_own_place(world):
    many = [
        User.objects.create_user(email=f"r{n}@x.test", password="pass-word-1", role=Role.EMPLOYEE, division=world.dhaka, first_name=f"R{n:02d}")
        for n in range(12)
    ]
    for n, rep in enumerate(many):
        world.order(rep, f"{1000 - n * 10}.00")
    data = board(world.cat)
    assert len(data["rows"]) == 10 and data["total_reps"] == 15
    assert data["me"]["name"] == "Cat" and data["me"]["rank"] > 10


def test_ranking_api(world):
    from common.dates import business_date

    world.order(world.amy, "500.00", day=business_date())
    response = client_for(world.manager).get("/api/v1/reports/ranking?period=today&by=sales")
    assert response.status_code == 200
    data = json.loads(response.content)["data"]
    assert data["rows"][0]["rankChange"] is None or "rankChange" in data["rows"][0]
    assert data["totals"]["orders"] == 1

    assert client_for(world.operator).get("/api/v1/reports/ranking").status_code == 403
    assert client_for(world.manager).get("/api/v1/reports/ranking?period=year").status_code == 400
    assert client_for(world.manager).get("/api/v1/reports/ranking?by=height").status_code == 400
    assert client_for(world.manager).get("/api/v1/reports/ranking?period=custom&from=2026-11-10&to=2026-11-01").status_code == 400
    assert client_for(world.manager).get("/api/v1/reports/ranking?period=custom&from=2024-01-01&to=2026-01-01").status_code == 400
    assert client_for(world.manager).get("/api/v1/reports/ranking?period=custom&from=bad&to=2026-11-01").status_code == 400
    assert client_for(world.admin).get("/api/v1/reports/ranking?division=dhaka").status_code == 400
    assert Decimal(data["totals"]["sales"]) >= 0
