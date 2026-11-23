import django.db.models.deletion
from django.db import migrations, models

# Existing rows belong to the first company (see tenancy 0002).
FIRST_COMPANY_ID = 1


class Migration(migrations.Migration):
    dependencies = [
        ("planning", "0003_initial"),
        ("tenancy", "0002_first_company"),
    ]

    operations = [
        migrations.AddField(
            model_name="beat",
            name="company",
            field=models.ForeignKey(
                default=FIRST_COMPANY_ID, editable=False, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to="tenancy.company",
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="beatoutlet",
            name="company",
            field=models.ForeignKey(
                default=FIRST_COMPANY_ID, editable=False, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to="tenancy.company",
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="itineraryday",
            name="company",
            field=models.ForeignKey(
                default=FIRST_COMPANY_ID, editable=False, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to="tenancy.company",
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="monthlytarget",
            name="company",
            field=models.ForeignKey(
                default=FIRST_COMPANY_ID, editable=False, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to="tenancy.company",
            ),
            preserve_default=False,
        ),
        migrations.AlterField(model_name="beat", name="code", field=models.CharField(max_length=30)),
        migrations.AddConstraint(
            model_name="beat",
            constraint=models.UniqueConstraint(fields=("company", "code"), name="unique_beat_code_per_company"),
        ),
    ]
