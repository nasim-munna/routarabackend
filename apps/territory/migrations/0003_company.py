import django.db.models.deletion
from django.db import migrations, models

# Existing rows belong to the first company (see tenancy 0002).
FIRST_COMPANY_ID = 1


class Migration(migrations.Migration):
    dependencies = [
        ("territory", "0002_territory_zone_latitude_territory_zone_longitude_and_more"),
        ("tenancy", "0002_first_company"),
    ]

    operations = [
        migrations.AddField(
            model_name="region",
            name="company",
            field=models.ForeignKey(
                default=FIRST_COMPANY_ID, editable=False, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to="tenancy.company",
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="area",
            name="company",
            field=models.ForeignKey(
                default=FIRST_COMPANY_ID, editable=False, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to="tenancy.company",
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="territory",
            name="company",
            field=models.ForeignKey(
                default=FIRST_COMPANY_ID, editable=False, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to="tenancy.company",
            ),
            preserve_default=False,
        ),
        migrations.AlterField(model_name="region", name="name", field=models.CharField(max_length=120)),
        migrations.AlterField(model_name="region", name="code", field=models.CharField(max_length=30)),
        migrations.AlterField(model_name="area", name="code", field=models.CharField(max_length=30)),
        migrations.AlterField(model_name="territory", name="code", field=models.CharField(max_length=30)),
        migrations.AddConstraint(
            model_name="region",
            constraint=models.UniqueConstraint(fields=("company", "name"), name="unique_region_name_per_company"),
        ),
        migrations.AddConstraint(
            model_name="region",
            constraint=models.UniqueConstraint(fields=("company", "code"), name="unique_region_code_per_company"),
        ),
        migrations.AddConstraint(
            model_name="area",
            constraint=models.UniqueConstraint(fields=("company", "code"), name="unique_area_code_per_company"),
        ),
        migrations.AddConstraint(
            model_name="territory",
            constraint=models.UniqueConstraint(fields=("company", "code"), name="unique_territory_code_per_company"),
        ),
    ]
