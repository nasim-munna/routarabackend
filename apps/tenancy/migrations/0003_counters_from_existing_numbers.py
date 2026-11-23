from django.db import migrations
from django.db.models import Max

FIRST_COMPANY_ID = 1

# Numbers used to be made from row ids (IN000123). Start each running number
# after the highest id, so new numbers never repeat an old one.
SOURCES = {
    "OL": ("trade", "Outlet"),
    "IN": ("distribution", "Indent"),
    "PI": ("distribution", "PrimaryInvoice"),
    "SI": ("distribution", "Delivery"),
    "DC": ("distribution", "DamageClaim"),
}


def continue_existing_numbers(apps, schema_editor):
    Counter = apps.get_model("tenancy", "Counter")
    for name, (app, model) in SOURCES.items():
        highest = apps.get_model(app, model).objects.aggregate(highest=Max("id"))["highest"]
        if highest:
            Counter.objects.update_or_create(company_id=FIRST_COMPANY_ID, name=name, defaults={"value": highest})


class Migration(migrations.Migration):
    dependencies = [
        ("tenancy", "0002_first_company"),
        ("trade", "0004_company"),
        ("distribution", "0002_company"),
    ]

    operations = [migrations.RunPython(continue_existing_numbers, migrations.RunPython.noop)]
