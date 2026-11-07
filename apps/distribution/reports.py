"""Company-wide report figures. Sales count live orders only; a delivered
value is what was actually invoiced."""

from decimal import Decimal

from django.db.models import Count, F, Sum
from django.db.models.functions import Concat
from django.db.models import CharField, Value

from catalog.models import ProductPrice
from common.dates import business_date
from fieldwork.models import Order, OrderLine

from .models import Delivery, OutletPayment
from .services import balance, money, stock_levels

ORDER_GROUPS = {
    "rep": ("employee_id", Concat("employee__first_name", Value(" "), "employee__last_name", output_field=CharField())),
    "territory": ("outlet__territory_id", F("outlet__territory__name")),
    "distributor": ("distributor_id", F("distributor__name")),
    "outlet": ("outlet_id", F("outlet__name")),
}
GROUPS = (*ORDER_GROUPS, "product")


def sales_report(orders, group):
    """`orders` is an already scoped queryset of live orders. Product rows are
    before discount, because a discount belongs to a whole order."""

    if group == "product":
        return _sales_by_product(orders)

    key, label = ORDER_GROUPS[group]
    rows = (
        orders.order_by()
        .values(key)
        .annotate(
            label=label,
            orders=Count("id"),
            ordered=Sum("total"),
            delivered=Sum("delivery__total"),
        )
    )
    result = [
        {
            "key": row[key],
            "name": row["label"].strip(),
            "orders": row["orders"],
            "ordered": money(row["ordered"]),
            "delivered": money(row["delivered"]),
        }
        for row in rows
    ]
    return sorted(result, key=lambda row: -Decimal(row["ordered"]))


def _sales_by_product(orders):
    rows = (
        OrderLine.objects.filter(order__in=orders)
        .order_by()
        .values("product_id", "product__name")
        .annotate(
            orders=Count("order", distinct=True),
            units=Sum("quantity"),
            ordered=Sum("amount"),
            delivered_units=Sum("delivery_line__quantity"),
            delivered=Sum("delivery_line__amount"),
        )
    )
    result = [
        {
            "key": row["product_id"],
            "name": row["product__name"],
            "orders": row["orders"],
            "units": row["units"],
            "delivered_units": row["delivered_units"] or 0,
            "ordered": money(row["ordered"]),
            "delivered": money(row["delivered"]),
        }
        for row in rows
    ]
    return sorted(result, key=lambda row: -Decimal(row["ordered"]))


def _current_prices():
    prices = {}
    today = business_date()
    for row in ProductPrice.objects.filter(effective_from__lte=today).order_by("effective_from"):
        prices[row.product_id] = row.trade_price
    return prices


def stock_summary(distributors):
    prices = _current_prices()
    rows = []
    for distributor in distributors:
        levels = stock_levels(distributor.pk)
        rows.append(
            {
                "distributor": distributor.pk,
                "name": distributor.name,
                "products": sum(1 for quantity in levels.values() if quantity > 0),
                "units": sum(levels.values()),
                "value": money(sum((prices.get(product, Decimal("0")) * quantity for product, quantity in levels.items()), Decimal("0"))),
            }
        )
    return rows


def money_summary(distributors):
    ids = [distributor.pk for distributor in distributors]
    billed = dict(Delivery.objects.filter(distributor_id__in=ids).order_by().values_list("distributor_id").annotate(value=Sum("total")))
    paid = dict(OutletPayment.objects.filter(distributor_id__in=ids).order_by().values_list("distributor_id").annotate(value=Sum("amount")))

    rows = []
    for distributor in distributors:
        sold, collected = billed.get(distributor.pk, Decimal("0")), paid.get(distributor.pk, Decimal("0"))
        rows.append(
            {
                "distributor": distributor.pk,
                "name": distributor.name,
                **balance(distributor.pk),
                "sold": money(sold),
                "collected": money(collected),
                "outlet_due": money(sold - collected),
            }
        )
    return rows
