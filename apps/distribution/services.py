"""The stock and money rules. Anything that changes stock locks the distributor
first, so two people can't both spend the same stock."""

from decimal import ROUND_HALF_UP, Decimal

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from catalog.models import Product, ProductPrice
from common.dates import business_date
from common.exceptions import ClientException
from fieldwork.models import Order
from tenancy.services import next_number
from trade.models import Distributor

from .models import (
    DamageClaim,
    DamageLine,
    Delivery,
    DeliveryLine,
    Deposit,
    Indent,
    IndentLine,
    OutletPayment,
    PrimaryInvoice,
    PrimaryInvoiceLine,
    StockMovement,
)

CENTS = Decimal("0.01")


def money(value):
    return str((value or Decimal("0")).quantize(CENTS))


def _lock(distributor_id):
    return Distributor.objects.select_for_update().get(pk=distributor_id)


def _number(record, prefix):
    record.number = f"{prefix}{next_number(prefix):06d}"
    record.save(update_fields=["number", "updated_at"])


def stock_levels(distributor_id):
    rows = StockMovement.objects.filter(distributor_id=distributor_id).values("product_id").annotate(quantity=Sum("quantity"))
    return {row["product_id"]: row["quantity"] for row in rows}


def _need_stock(levels, product, quantity):
    available = levels.get(product.id, 0)
    if quantity > available:
        raise ClientException(f"Only {available} of {product.name} in stock.")


def _trade_price(product, day):
    price = ProductPrice.objects.filter(product=product, effective_from__lte=day).order_by("-effective_from").first()
    if price is None:
        raise ClientException(f"{product.name} has no price yet.")
    return price.trade_price


def _products(lines):
    """Checks a list of {product, quantity} rows and returns them as pairs."""
    if not lines:
        raise ClientException("Add at least one product.")
    ids = [row["product"] for row in lines]
    if len(set(ids)) != len(ids):
        raise ClientException("A product can only appear once.")
    found = Product.objects.in_bulk(ids)
    if len(found) != len(ids):
        raise ClientException("One of these products doesn't exist.")
    return [(found[row["product"]], row["quantity"]) for row in lines]


@transaction.atomic
def create_indent(user, distributor, lines, note):
    pairs = _products(lines)
    indent = Indent.objects.create(distributor=distributor, date=business_date(), note=note, created_by=user)
    IndentLine.objects.bulk_create(IndentLine(indent=indent, product=product, quantity=quantity) for product, quantity in pairs)
    _number(indent, "IN")
    return indent


@transaction.atomic
def approve_indent(indent):
    if indent.status != Indent.Status.REQUESTED:
        raise ClientException("This indent has already been handled.")

    day = business_date()
    rows = []
    for line in indent.lines.select_related("product"):
        price = _trade_price(line.product, day)
        rows.append(PrimaryInvoiceLine(product=line.product, quantity=line.quantity, unit_price=price, amount=price * line.quantity))

    invoice = PrimaryInvoice.objects.create(
        indent=indent, distributor=indent.distributor, date=day, total=sum(row.amount for row in rows)
    )
    for row in rows:
        row.invoice = invoice
    PrimaryInvoiceLine.objects.bulk_create(rows)
    _number(invoice, "PI")

    indent.status = Indent.Status.INVOICED
    indent.save(update_fields=["status", "updated_at"])
    return invoice


@transaction.atomic
def receive_invoice(user, invoice):
    _lock(invoice.distributor_id)
    invoice.refresh_from_db()
    if invoice.status != PrimaryInvoice.Status.ISSUED:
        raise ClientException("This invoice has already been received.")

    day = business_date()
    StockMovement.objects.bulk_create(
        StockMovement(
            distributor_id=invoice.distributor_id, product=line.product, quantity=line.quantity,
            kind=StockMovement.Kind.RECEIPT, date=day, reference=invoice.number, created_by=user,
        )
        for line in invoice.lines.select_related("product")
    )
    invoice.status = PrimaryInvoice.Status.RECEIVED
    invoice.received_at = timezone.now()
    invoice.save(update_fields=["status", "received_at", "updated_at"])
    return invoice


@transaction.atomic
def deliver(user, order, quantities, collected):
    """`quantities` is {order line id: quantity}; a line left out delivers
    nothing. The order's discount percent applies to what's actually delivered."""

    _lock(order.distributor_id)
    order = Order.objects.select_for_update().get(pk=order.pk)

    if order.status != Order.Status.SUBMITTED:
        raise ClientException("This order was cancelled.")
    if Delivery.objects.filter(order=order).exists():
        raise ClientException("This order has already been delivered.")

    levels = stock_levels(order.distributor_id)
    lines = list(order.lines.select_related("product"))
    if set(quantities) - {line.id for line in lines}:
        raise ClientException("That line isn't part of this order.")

    gross = Decimal("0")
    chosen = []
    for line in lines:
        quantity = quantities.get(line.id, 0)
        if quantity > line.quantity:
            raise ClientException(f"Can't deliver more {line.product.name} than was ordered.")
        if quantity:
            _need_stock(levels, line.product, quantity)
            chosen.append((line, quantity))
            gross += line.trade_price * quantity
    if not chosen:
        raise ClientException("Deliver at least one product.")

    discount = (gross * order.discount_percent / 100).quantize(CENTS, ROUND_HALF_UP)
    total = gross - discount
    if collected > total:
        raise ClientException("Cash collected can't be more than the invoice total.")

    day = business_date()
    delivery = Delivery.objects.create(
        order=order, distributor_id=order.distributor_id, outlet_id=order.outlet_id, date=day,
        gross_total=gross, discount_amount=discount, total=total, created_by=user,
    )
    _number(delivery, "SI")
    for line, quantity in chosen:
        DeliveryLine.objects.create(
            delivery=delivery, order_line=line, product=line.product, quantity=quantity,
            unit_price=line.trade_price, amount=line.trade_price * quantity,
        )
        StockMovement.objects.create(
            distributor_id=order.distributor_id, product=line.product, quantity=-quantity,
            kind=StockMovement.Kind.DELIVERY, date=day, reference=delivery.number, created_by=user,
        )
    if collected > 0:
        OutletPayment.objects.create(
            distributor_id=order.distributor_id, outlet_id=order.outlet_id, delivery=delivery,
            date=day, amount=collected, created_by=user,
        )
    return delivery


def outlet_due(distributor_id, outlet_id):
    billed = Delivery.objects.filter(distributor_id=distributor_id, outlet_id=outlet_id).aggregate(value=Sum("total"))["value"]
    paid = OutletPayment.objects.filter(distributor_id=distributor_id, outlet_id=outlet_id).aggregate(value=Sum("amount"))["value"]
    return (billed or Decimal("0")) - (paid or Decimal("0"))


@transaction.atomic
def take_payment(user, distributor_id, outlet, amount):
    _lock(distributor_id)
    due = outlet_due(distributor_id, outlet.id)
    if amount > due:
        raise ClientException(f"This outlet only owes {money(due)}.")
    return OutletPayment.objects.create(
        distributor_id=distributor_id, outlet=outlet, date=business_date(), amount=amount, created_by=user
    )


def outlet_dues(distributor_id):
    billed = dict(
        Delivery.objects.filter(distributor_id=distributor_id).order_by().values_list("outlet_id").annotate(value=Sum("total"))
    )
    paid = dict(
        OutletPayment.objects.filter(distributor_id=distributor_id).order_by().values_list("outlet_id").annotate(value=Sum("amount"))
    )
    names = dict(Delivery.objects.filter(distributor_id=distributor_id).values_list("outlet_id", "outlet__name"))
    rows = [
        {
            "outlet": outlet_id,
            "outlet_name": names[outlet_id],
            "billed": money(value),
            "paid": money(paid.get(outlet_id)),
            "due": money(value - paid.get(outlet_id, Decimal("0"))),
        }
        for outlet_id, value in billed.items()
    ]
    return sorted(rows, key=lambda row: -Decimal(row["due"]))


def balance(distributor_id):
    """What a distributor owes the company: stock received, less confirmed
    deposits and approved damage claims. Below zero means they're in credit."""

    received = PrimaryInvoice.objects.filter(
        distributor_id=distributor_id, status=PrimaryInvoice.Status.RECEIVED
    ).aggregate(value=Sum("total"))["value"] or Decimal("0")
    deposits = Deposit.objects.filter(
        distributor_id=distributor_id, status=Deposit.Status.CONFIRMED
    ).aggregate(value=Sum("amount"))["value"] or Decimal("0")
    claims = DamageClaim.objects.filter(
        distributor_id=distributor_id, status=DamageClaim.Status.APPROVED
    ).aggregate(value=Sum("total"))["value"] or Decimal("0")
    return {
        "received": money(received),
        "deposits": money(deposits),
        "claims": money(claims),
        "balance": money(received - deposits - claims),
    }


@transaction.atomic
def create_claim(user, distributor, kind, outlet, lines, note):
    if kind == DamageClaim.Kind.TRADE and outlet is None:
        raise ClientException("Choose the outlet the damaged goods came from.")

    pairs = _products(lines)
    day = business_date()
    rows = []
    for product, quantity in pairs:
        price = _trade_price(product, day)
        rows.append(DamageLine(product=product, quantity=quantity, unit_price=price, amount=price * quantity))

    claim = DamageClaim.objects.create(
        distributor=distributor, outlet=outlet, kind=kind, date=day,
        total=sum(row.amount for row in rows), note=note, created_by=user,
    )
    for row in rows:
        row.claim = claim
    DamageLine.objects.bulk_create(rows)
    _number(claim, "DC")
    return claim


@transaction.atomic
def approve_claim(user, claim):
    _lock(claim.distributor_id)
    claim.refresh_from_db()
    if claim.status != DamageClaim.Status.VERIFIED:
        raise ClientException("A manager must verify this claim first.")

    if claim.kind == DamageClaim.Kind.WAREHOUSE:
        levels = stock_levels(claim.distributor_id)
        day = business_date()
        for line in claim.lines.select_related("product"):
            _need_stock(levels, line.product, line.quantity)
            StockMovement.objects.create(
                distributor_id=claim.distributor_id, product=line.product, quantity=-line.quantity,
                kind=StockMovement.Kind.DAMAGE, date=day, reference=claim.number, created_by=user,
            )

    claim.status = DamageClaim.Status.APPROVED
    claim.approved_by = user
    claim.save(update_fields=["status", "approved_by", "updated_at"])
    return claim


@transaction.atomic
def adjust_stock(user, distributor_id, product, counted, note):
    """Sets stock to a physical count. The difference goes in the ledger, so
    the correction itself stays visible."""

    if not note.strip():
        raise ClientException("Give a reason for this adjustment.")

    _lock(distributor_id)
    difference = counted - stock_levels(distributor_id).get(product.id, 0)
    if difference == 0:
        raise ClientException("That already matches the stock.")
    return StockMovement.objects.create(
        distributor_id=distributor_id, product=product, quantity=difference,
        kind=StockMovement.Kind.ADJUSTMENT, date=business_date(), note=note.strip()[:300], created_by=user,
    )


def stock_report(distributor_id):
    levels = stock_levels(distributor_id)
    products = Product.objects.filter(pk__in=levels).order_by("name")
    return [
        {
            "product": product.id,
            "name": product.name,
            "sku": product.sku,
            "quantity": levels[product.id],
            "cases": round(levels[product.id] / product.units_per_case, 2),
        }
        for product in products
    ]


def daily_stock(distributor_id, day):
    movements = StockMovement.objects.filter(distributor_id=distributor_id, date__lte=day)
    rows = (
        movements.values("product_id", "product__name", "product__sku")
        .annotate(
            opening=Sum("quantity", filter=Q(date__lt=day)),
            stock_in=Sum("quantity", filter=Q(date=day, quantity__gt=0)),
            stock_out=Sum("quantity", filter=Q(date=day, quantity__lt=0)),
        )
        .order_by("product__name")
    )
    result = []
    for row in rows:
        opening, added, removed = row["opening"] or 0, row["stock_in"] or 0, -(row["stock_out"] or 0)
        result.append(
            {
                "product": row["product_id"],
                "name": row["product__name"],
                "sku": row["product__sku"],
                "opening": opening,
                "stock_in": added,
                "stock_out": removed,
                "closing": opening + added - removed,
            }
        )
    return result


def order_vs_delivery(distributor_ids, first, last):
    """Every live order line in the period against what actually went out."""

    from fieldwork.models import OrderLine

    lines = OrderLine.objects.filter(
        order__distributor_id__in=distributor_ids, order__date__range=(first, last), order__status=Order.Status.SUBMITTED
    ).select_related("product", "delivery_line")

    totals = {}
    for line in lines:
        row = totals.setdefault(
            line.product_id,
            {"product": line.product_id, "name": line.product.name, "sku": line.product.sku,
             "ordered": 0, "delivered": 0, "ordered_value": Decimal("0"), "delivered_value": Decimal("0")},
        )
        row["ordered"] += line.quantity
        row["ordered_value"] += line.amount
        delivered = getattr(line, "delivery_line", None)
        if delivered:
            row["delivered"] += delivered.quantity
            row["delivered_value"] += delivered.amount

    return [
        {
            **row,
            "ordered_value": money(row["ordered_value"]),
            "delivered_value": money(row["delivered_value"]),
            "fill_percent": round(row["delivered"] / row["ordered"] * 100, 1) if row["ordered"] else 0,
        }
        for row in sorted(totals.values(), key=lambda item: item["name"])
    ]
