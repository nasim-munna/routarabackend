"""The rules for field work, kept out of the views so sync and tests share them."""

from datetime import timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Count, Q, Sum
from django.utils import timezone
from django.utils.dateparse import parse_datetime

from catalog.models import Product, ProductPrice
from common.dates import business_date
from common.exceptions import ClientException
from common.geo import distance_m
from location.gps import FakeLocation, parse_accuracy, parse_mock, refuse_fake
from location.models import GpsAlert
from planning.models import Beat, ItineraryDay, MonthlyTarget
from planning.services import parse_month
from tenancy.services import next_number
from trade.models import Distributor, Outlet, OutletChannel

from .models import DayEnd, FieldSettings, NonProductiveReason, Order, OrderLine, Visit

CLOCK_TOLERANCE = timedelta(minutes=5)
CENTS = Decimal("0.01")


def _captured_at(value):
    moment = parse_datetime(str(value)) if value else None
    if moment is None or timezone.is_naive(moment):
        raise ClientException("`capturedAt` must be a timestamp with a time zone.")
    if moment > timezone.now() + CLOCK_TOLERANCE:
        raise ClientException("This was recorded in the future. Check the phone's clock.")
    return moment


def _check_day_open(user, moment):
    closed = DayEnd.objects.filter(employee=user, date=business_date(moment)).first()
    if closed and moment > closed.closed_at:
        raise ClientException("This day is already closed.")


def _field_outlet(user, outlet_id):
    outlet = Outlet.objects.select_related("distributor").filter(
        pk=outlet_id, status=Outlet.Status.APPROVED, is_active=True
    ).first()
    if outlet is None or outlet.territory_id != user.territory_id:
        raise ClientException("This outlet isn't available in your territory.")
    return outlet


def _distance_to_outlet(outlet, latitude, longitude):
    """A rep has to be at the shop. The phone checks this first, so the server
    only refuses work from an altered app or a tightened rule."""

    if outlet.latitude is None or outlet.longitude is None:
        raise ClientException("This store has no location yet. Tag it first.")
    if latitude is None or longitude is None:
        raise ClientException("Your location is needed to visit a store.")

    meters = round(distance_m(latitude, longitude, outlet.latitude, outlet.longitude), 1)
    if meters > FieldSettings.load().order_radius_m:
        raise ClientException(f"You are {round(meters)} m from the store.")
    return meters


def record_visit(user, data):
    existing = Visit.objects.filter(client_id=data["clientId"]).first()
    if existing:
        return existing

    moment = _captured_at(data.get("capturedAt"))
    _check_day_open(user, moment)
    outlet = _field_outlet(user, data.get("outletId"))

    outcome = data.get("outcome")
    if outcome not in Visit.Outcome.values:
        raise ClientException("`outcome` must be PRODUCTIVE or NON_PRODUCTIVE.")

    reason = None
    if outcome == Visit.Outcome.NON_PRODUCTIVE:
        reason = NonProductiveReason.objects.filter(pk=data.get("reasonId"), is_active=True).first()
        if reason is None:
            raise ClientException("Give a reason for a visit with no order.")

    refuse_fake(user, GpsAlert.Source.VISIT, data)
    latitude, longitude = data.get("latitude"), data.get("longitude")
    meters = _distance_to_outlet(outlet, latitude, longitude)

    return Visit.objects.create(
        client_id=data["clientId"],
        employee=user,
        outlet=outlet,
        beat=Beat.objects.filter(pk=data.get("beatId"), territory_id=outlet.territory_id).first(),
        date=business_date(moment),
        captured_at=moment,
        latitude=latitude,
        longitude=longitude,
        distance_m=meters,
        within_range=True,
        mock=parse_mock(data.get("mock")),
        accuracy_m=parse_accuracy(data.get("accuracy")),
        outcome=outcome,
        reason=reason,
        note=str(data.get("note") or "")[:300],
    )


def _price_on(product_id, day):
    return ProductPrice.objects.filter(product_id=product_id, effective_from__lte=day).order_by("-effective_from").first()


def _discount_percent(data):
    """The rep chooses, up to the admin's limit. An order that was fine when
    taken offline can still be refused here if the limit has since dropped."""

    raw = data.get("discountPercent") or 0
    try:
        percent = Decimal(str(raw))
    except InvalidOperation:
        raise ClientException("Discount must be a number.")
    if not percent.is_finite() or percent < 0:
        raise ClientException("Discount must be a number.")

    # A brand-new settings row holds the plain default rather than a Decimal.
    limit = Decimal(str(FieldSettings.load().max_discount_percent))
    if percent > limit:
        if not limit:
            raise ClientException("Discounts are turned off.")
        raise ClientException(f"Discount can't be more than {limit.normalize():f}%.")
    return percent.quantize(CENTS, ROUND_HALF_UP)


def record_order(user, data):
    """Line prices come from the price list for that day, never from the
    phone, so a stale or altered app can't change what an order is worth."""

    existing = Order.objects.filter(client_id=data["clientId"]).first()
    if existing:
        return existing

    moment = _captured_at(data.get("capturedAt"))
    _check_day_open(user, moment)
    outlet = _field_outlet(user, data.get("outletId"))
    day = business_date(moment)

    # The visit is what proves the rep stood at this shop.
    visit = Visit.objects.filter(client_id=data.get("visitClientId"), employee=user, outlet=outlet).first()
    if visit is None:
        raise ClientException("An order must come from a visit to this store.")

    lines = data.get("lines") or []
    if not lines:
        raise ClientException("An order needs at least one product.")

    kind = data.get("kind") or Order.Kind.REGULAR
    if kind not in Order.Kind.values:
        raise ClientException("Unknown order type.")

    percent = _discount_percent(data)

    built, gross, seen = [], Decimal("0"), set()
    for line in lines:
        product_id, quantity = line.get("productId"), line.get("quantity")
        if product_id in seen:
            raise ClientException("A product can only appear once in an order.")
        seen.add(product_id)
        if not isinstance(quantity, int) or isinstance(quantity, bool) or quantity < 1:
            raise ClientException("Quantities must be whole numbers above zero.")
        product = Product.objects.filter(pk=product_id, is_active=True).first()
        price = _price_on(product_id, day) if product else None
        if price is None:
            raise ClientException("One of these products isn't available at a price.")
        amount = price.trade_price * quantity
        gross += amount
        built.append(OrderLine(product=product, quantity=quantity, trade_price=price.trade_price, mrp=price.mrp, amount=amount))

    discount = (gross * percent / 100).quantize(CENTS, ROUND_HALF_UP)

    order = Order.objects.create(
        client_id=data["clientId"],
        visit=visit,
        employee=user,
        outlet=outlet,
        distributor=outlet.distributor,
        date=day,
        captured_at=moment,
        kind=kind,
        gross_total=gross,
        discount_percent=percent,
        discount_amount=discount,
        total=gross - discount,
        note=str(data.get("note") or "")[:300],
    )
    for line in built:
        line.order = order
    OrderLine.objects.bulk_create(built)
    return order


def record_new_outlet(user, data):
    """Field-tagged shops start as PENDING, so a Manager checks them first."""

    existing = Outlet.objects.filter(client_id=data["clientId"]).first()
    if existing:
        return existing

    if not user.territory_id:
        raise ClientException("You need a territory before adding outlets.")
    name = str(data.get("name") or "").strip()
    if not name:
        raise ClientException("Give the outlet a name.")
    channel = OutletChannel.objects.filter(pk=data.get("channelId"), is_active=True).first()
    if channel is None:
        raise ClientException("Choose a channel for this outlet.")
    distributor = Distributor.objects.filter(territories=user.territory_id, is_active=True).order_by("id").first()
    if distributor is None:
        raise ClientException("Your territory has no distributor yet.")
    if data.get("latitude") is not None:
        refuse_fake(user, GpsAlert.Source.OUTLET, data)

    outlet = Outlet.objects.create(
        client_id=data["clientId"],
        name=name[:200],
        name_bn=str(data.get("nameBn") or "")[:200],
        owner_name=str(data.get("ownerName") or "")[:200],
        phone=str(data.get("phone") or "")[:50],
        address=str(data.get("address") or ""),
        address_bn=str(data.get("addressBn") or ""),
        channel=channel,
        territory_id=user.territory_id,
        distributor=distributor,
        latitude=data.get("latitude"),
        longitude=data.get("longitude"),
        created_by=user,
    )
    outlet.code = f"OL{next_number('OL'):06d}"
    outlet.save(update_fields=["code", "updated_at"])
    return outlet


EDITABLE_OUTLET_FIELDS = {
    "nameBn": "name_bn",
    "ownerName": "owner_name",
    "phone": "phone",
    "address": "address",
    "addressBn": "address_bn",
}


def update_outlet(user, data):
    """A rep can correct contact details and fill in a missing location. A
    location that's already set stays, or a rep could move a shop to wherever
    they happen to be standing and pass the distance check."""

    outlet = _field_outlet(user, data.get("outletId"))
    for key, field in EDITABLE_OUTLET_FIELDS.items():
        if key in data:
            setattr(outlet, field, str(data[key] or ""))
    if outlet.latitude is None and data.get("latitude") is not None and data.get("longitude") is not None:
        refuse_fake(user, GpsAlert.Source.OUTLET, data)
        outlet.latitude, outlet.longitude = data["latitude"], data["longitude"]
    outlet.save()
    return outlet


def _run(handler, user, item):
    """One bad item mustn't stop the rest of a rep's day from syncing."""
    key = str(item.get("clientId") or item.get("outletId") or "")
    try:
        with transaction.atomic():
            record = handler(user, item)
        return {"client_id": key, "ok": True, "server_id": record.pk, "error": None}
    except FakeLocation as error:
        # The item's own work was rolled back; the alert is kept.
        error.save_alert()
        return {"client_id": key, "ok": False, "server_id": None, "error": str(error.detail)}
    except ClientException as error:
        return {"client_id": key, "ok": False, "server_id": None, "error": str(error.detail)}


def sync(user, payload):
    """Outlets go first and visits before orders, because later items can
    refer to earlier ones from the same batch."""

    return {
        "new_outlets": [_run(record_new_outlet, user, item) for item in payload.get("newOutlets") or []],
        "outlet_updates": [_run(update_outlet, user, item) for item in payload.get("outletUpdates") or []],
        "visits": [_run(record_visit, user, item) for item in payload.get("visits") or []],
        "orders": [_run(record_order, user, item) for item in payload.get("orders") or []],
    }


def beat_for_today(user):
    day = ItineraryDay.objects.filter(employee=user, date=business_date()).select_related("beat").first()
    return day.beat if day else None


def _money(value):
    return str((value or Decimal("0")).quantize(Decimal("0.01")))


def month_progress(user, day):
    first, last = parse_month(day.strftime("%Y-%m"))
    target = MonthlyTarget.objects.filter(employee=user, month=first).values_list("amount", flat=True).first() or Decimal("0")
    achieved = Order.objects.filter(
        employee=user, date__range=(first, last), status=Order.Status.SUBMITTED
    ).aggregate(value=Sum("total"))["value"] or Decimal("0")

    remaining_days = (last - day).days + 1
    remaining = max(target - achieved, Decimal("0"))
    return {
        "target": _money(target),
        "achieved": _money(achieved),
        "remaining": _money(remaining),
        "percent": round(float(achieved / target * 100), 1) if target else 0,
        "required_per_day": _money(remaining / remaining_days),
    }


def day_summary(user, day):
    visits = Visit.objects.filter(employee=user, date=day)
    orders = Order.objects.filter(employee=user, date=day, status=Order.Status.SUBMITTED)
    value = orders.aggregate(value=Sum("total"))["value"] or Decimal("0")
    memos = orders.count()
    beat = beat_for_today(user) if day == business_date() else None
    return {
        "date": day,
        "beat": beat.name if beat else None,
        "planned": beat.stops.count() if beat else 0,
        "visited": visits.values("outlet").distinct().count(),
        "memos": memos,
        "value": _money(value),
        "value_per_memo": _money(value / memos if memos else Decimal("0")),
        "day_closed": DayEnd.objects.filter(employee=user, date=day).exists(),
    }


def close_day(user):
    day = business_date()
    closed, _ = DayEnd.objects.get_or_create(employee=user, date=day, defaults={"closed_at": timezone.now()})
    return closed


def sku_report(user, day):
    rows = (
        OrderLine.objects.filter(order__employee=user, order__date=day, order__status=Order.Status.SUBMITTED)
        .values("product_id", "product__name", "product__sku", "product__units_per_case")
        .annotate(quantity=Sum("quantity"), value=Sum("amount"), memos=Count("order", distinct=True))
        .order_by("-value")
    )
    return [
        {
            "product_id": row["product_id"],
            "name": row["product__name"],
            "sku": row["product__sku"],
            "quantity": row["quantity"],
            "cases": round(row["quantity"] / row["product__units_per_case"], 2),
            "value": _money(row["value"]),
            "memos": row["memos"],
        }
        for row in rows
    ]


def outlet_report(user, day):
    rows = (
        Order.objects.filter(employee=user, date=day, status=Order.Status.SUBMITTED)
        .values("outlet_id", "outlet__name", "outlet__code")
        .annotate(value=Sum("total"), memos=Count("id"), lines=Count("lines"))
        .order_by("-value")
    )
    return [
        {
            "outlet_id": row["outlet_id"],
            "name": row["outlet__name"],
            "code": row["outlet__code"],
            "value": _money(row["value"]),
            "memos": row["memos"],
            "lines": row["lines"],
        }
        for row in rows
    ]


def kpi_report(user, first, last):
    visits = Visit.objects.filter(employee=user, date__range=(first, last))
    orders = Order.objects.filter(employee=user, date__range=(first, last), status=Order.Status.SUBMITTED)

    by_day = {}
    for row in visits.values("date").annotate(calls=Count("id"), productive=Count("id", filter=Q(outcome=Visit.Outcome.PRODUCTIVE))):
        by_day[row["date"]] = {"date": row["date"], "calls": row["calls"], "productive": row["productive"], "memos": 0, "value": Decimal("0")}
    for row in orders.values("date").annotate(memos=Count("id"), value=Sum("total")):
        entry = by_day.setdefault(row["date"], {"date": row["date"], "calls": 0, "productive": 0, "memos": 0, "value": Decimal("0")})
        entry.update(memos=row["memos"], value=row["value"])

    days = [{**entry, "value": _money(entry["value"])} for _, entry in sorted(by_day.items())]
    calls = sum(row["calls"] for row in days)
    productive = sum(row["productive"] for row in days)
    value = orders.aggregate(value=Sum("total"))["value"] or Decimal("0")
    memos = sum(row["memos"] for row in days)
    return {
        "calls": calls,
        "productive": productive,
        "productive_percent": round(productive / calls * 100, 1) if calls else 0,
        "memos": memos,
        "value": _money(value),
        "value_per_memo": _money(value / memos if memos else Decimal("0")),
        "days": days,
    }


def timeline(user, day):
    visits = Visit.objects.filter(employee=user, date=day).select_related("outlet", "reason").order_by("captured_at")
    orders = {order.visit_id: order for order in Order.objects.filter(visit__in=visits, status=Order.Status.SUBMITTED)}
    return [
        {
            "time": visit.captured_at,
            "outlet": visit.outlet.name,
            "outcome": visit.outcome,
            "reason": visit.reason.name if visit.reason else None,
            "within_range": visit.within_range,
            "distance_m": visit.distance_m,
            "value": _money(orders[visit.pk].total) if visit.pk in orders else None,
        }
        for visit in visits
    ]


def order_status_row(order):
    delivery = getattr(order, "delivery", None)
    if order.status == Order.Status.CANCELLED:
        state = "CANCELLED"
    elif delivery is None:
        state = "WAITING"
    else:
        ordered = sum(line.quantity for line in order.lines.all())
        sent = sum(line.quantity for line in delivery.lines.all())
        state = "DELIVERED" if sent >= ordered else "PARTIAL"
    return {
        "id": order.id,
        "date": order.date,
        "outlet": order.outlet.name,
        "total": str(order.total),
        "delivery_status": state,
        "delivered_total": str(delivery.total) if delivery else None,
        "invoice": delivery.number if delivery else None,
    }


def territory_dues(user):
    """What outlets in the rep's territory still owe, largest first."""

    from distribution.models import Delivery, OutletPayment

    billed = dict(
        Delivery.objects.filter(outlet__territory_id=user.territory_id).order_by().values_list("outlet_id").annotate(value=Sum("total"))
    )
    paid = dict(
        OutletPayment.objects.filter(outlet_id__in=billed).order_by().values_list("outlet_id").annotate(value=Sum("amount"))
    )
    names = dict(Outlet.objects.filter(pk__in=billed).values_list("id", "name"))
    rows = [
        {"outlet_id": outlet_id, "name": names[outlet_id], "due": value - paid.get(outlet_id, 0)}
        for outlet_id, value in billed.items()
    ]
    rows = sorted((row for row in rows if row["due"] > 0), key=lambda row: -row["due"])
    return [{**row, "due": str(row["due"].quantize(Decimal("0.01")))} for row in rows]
