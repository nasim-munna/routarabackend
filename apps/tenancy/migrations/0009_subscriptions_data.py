"""Plans move (2 of 3: data) from a fixed list to the billing.Plan table.

Three starting plans are made with the old prices. Companies already paying
keep exactly what they had: every module, and their old price as their own
price. Their paid period runs to the day before their next invoice. Trial
companies have no plan, which means every module until they pick one.
"""

from datetime import timedelta
from decimal import Decimal

from django.db import migrations

ALL = ["distribution", "reports", "targets", "offers", "team", "gps_alerts"]
PLANS = [
    # code, name, price, modules, max users, description
    ("starter", "Starter", "300", ["team", "gps_alerts"], 10,
     "Attendance, live map, visits and orders, with leave, expenses and fake GPS alerts."),
    ("growth", "Growth", "400", ["team", "gps_alerts", "reports", "targets", "offers"], 50,
     "Everything in Starter, plus reports, targets and trade offers."),
    ("enterprise", "Enterprise", "500", ALL, None,
     "Everything, including distributor stock, deliveries and dues."),
]
OLD_PRICES = {"STARTER": "450", "GROWTH": "400", "ENTERPRISE": "350"}


def forwards(apps, schema_editor):
    Plan = apps.get_model("billing", "Plan")
    Company = apps.get_model("tenancy", "Company")
    plans = {}
    for order, (code, name, price, modules, max_users, description) in enumerate(PLANS):
        plans[code], _ = Plan.objects.get_or_create(
            code=code,
            defaults={"name": name, "price_per_user": Decimal(price), "modules": modules, "max_field_users": max_users,
                      "description": description, "sort_order": order, "yearly_months": 10},
        )
    for company in Company.objects.all():
        if company.status == "TRIAL":
            continue
        company.plan_new = plans["enterprise"]
        if company.price_per_field_user is None:
            company.price_per_field_user = Decimal(OLD_PRICES.get(company.old_plan, "450"))
        if company.next_invoice_on:
            company.paid_until = company.next_invoice_on - timedelta(days=1)
        company.save(update_fields=["plan_new", "price_per_field_user", "paid_until"])


class Migration(migrations.Migration):

    dependencies = [("tenancy", "0008_subscriptions")]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
