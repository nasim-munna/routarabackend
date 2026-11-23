import django.db.models.deletion
from django.db import migrations, models

# Existing rows belong to the first company (see tenancy 0002).
FIRST_COMPANY_ID = 1


class Migration(migrations.Migration):
    dependencies = [
        ("trade", "0003_outlet_address_bn_outlet_client_id_outlet_name_bn"),
        ("tenancy", "0002_first_company"),
    ]

    operations = [
        migrations.AddField(
            model_name="distributor",
            name="company",
            field=models.ForeignKey(
                default=FIRST_COMPANY_ID, editable=False, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to="tenancy.company",
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="outletchannel",
            name="company",
            field=models.ForeignKey(
                default=FIRST_COMPANY_ID, editable=False, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to="tenancy.company",
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="outlet",
            name="company",
            field=models.ForeignKey(
                default=FIRST_COMPANY_ID, editable=False, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to="tenancy.company",
            ),
            preserve_default=False,
        ),
        migrations.AlterField(model_name="distributor", name="code", field=models.CharField(max_length=30)),
        migrations.AlterField(model_name="outletchannel", name="name", field=models.CharField(max_length=120)),
        migrations.AlterField(model_name="outlet", name="code", field=models.CharField(max_length=30, blank=True, null=True)),
        migrations.AddConstraint(
            model_name="distributor",
            constraint=models.UniqueConstraint(fields=("company", "code"), name="unique_distributor_code_per_company"),
        ),
        migrations.AddConstraint(
            model_name="outletchannel",
            constraint=models.UniqueConstraint(fields=("company", "name"), name="unique_outletchannel_name_per_company"),
        ),
        migrations.AddConstraint(
            model_name="outlet",
            constraint=models.UniqueConstraint(fields=("company", "code"), name="unique_outlet_code_per_company"),
        ),
    ]
