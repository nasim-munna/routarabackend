from django.db import migrations


def existing_companies_unlimited(apps, schema_editor):
    """Companies from before plans existed (the demo, or a client on their own
    server) keep working without a user limit."""
    apps.get_model("tenancy", "Company").objects.update(plan="ENTERPRISE", field_user_limit=None)


class Migration(migrations.Migration):
    dependencies = [("tenancy", "0005_plans_and_owner")]

    operations = [migrations.RunPython(existing_companies_unlimited, migrations.RunPython.noop)]
