from django.db import migrations

DEFAULTS = ["Credit limit reached", "Enough stock", "Owner not available", "Shop closed"]


def add_defaults(apps, schema_editor):
    """Reps can't record a no-order visit without a reason, so a fresh
    install starts with the common ones. Admins can add more in the panel."""
    reason = apps.get_model("fieldwork", "NonProductiveReason")
    for name in DEFAULTS:
        reason.objects.get_or_create(name=name)


class Migration(migrations.Migration):
    dependencies = [("fieldwork", "0001_initial")]

    operations = [migrations.RunPython(add_defaults, migrations.RunPython.noop)]
