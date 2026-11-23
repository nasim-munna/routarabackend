import django.db.models.deletion
from django.db import migrations, models

# Existing rows belong to the first company (see tenancy 0002).
FIRST_COMPANY_ID = 1


class Migration(migrations.Migration):
    dependencies = [
        ("attendance", "0003_attendance_latitude_attendance_longitude"),
        ("tenancy", "0002_first_company"),
    ]

    operations = [
        migrations.AddField(
            model_name="attendance",
            name="company",
            field=models.ForeignKey(
                default=FIRST_COMPANY_ID, editable=False, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to="tenancy.company",
            ),
            preserve_default=False,
        ),
    ]
