import django.db.models.deletion
from django.db import migrations, models

# Existing rows belong to the first company (see tenancy 0002).
FIRST_COMPANY_ID = 1


class Migration(migrations.Migration):
    dependencies = [
        ("distribution", "0001_initial"),
        ("tenancy", "0002_first_company"),
    ]

    operations = [
        migrations.AddField(
            model_name="stockmovement",
            name="company",
            field=models.ForeignKey(
                default=FIRST_COMPANY_ID, editable=False, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to="tenancy.company",
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="indent",
            name="company",
            field=models.ForeignKey(
                default=FIRST_COMPANY_ID, editable=False, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to="tenancy.company",
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="indentline",
            name="company",
            field=models.ForeignKey(
                default=FIRST_COMPANY_ID, editable=False, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to="tenancy.company",
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="primaryinvoice",
            name="company",
            field=models.ForeignKey(
                default=FIRST_COMPANY_ID, editable=False, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to="tenancy.company",
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="primaryinvoiceline",
            name="company",
            field=models.ForeignKey(
                default=FIRST_COMPANY_ID, editable=False, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to="tenancy.company",
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="deposit",
            name="company",
            field=models.ForeignKey(
                default=FIRST_COMPANY_ID, editable=False, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to="tenancy.company",
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="delivery",
            name="company",
            field=models.ForeignKey(
                default=FIRST_COMPANY_ID, editable=False, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to="tenancy.company",
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="deliveryline",
            name="company",
            field=models.ForeignKey(
                default=FIRST_COMPANY_ID, editable=False, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to="tenancy.company",
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="outletpayment",
            name="company",
            field=models.ForeignKey(
                default=FIRST_COMPANY_ID, editable=False, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to="tenancy.company",
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="damageclaim",
            name="company",
            field=models.ForeignKey(
                default=FIRST_COMPANY_ID, editable=False, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to="tenancy.company",
            ),
            preserve_default=False,
        ),
        migrations.AddField(
            model_name="damageline",
            name="company",
            field=models.ForeignKey(
                default=FIRST_COMPANY_ID, editable=False, on_delete=django.db.models.deletion.PROTECT,
                related_name="+", to="tenancy.company",
            ),
            preserve_default=False,
        ),
        migrations.AlterField(model_name="indent", name="number", field=models.CharField(max_length=20, null=True, blank=True)),
        migrations.AlterField(model_name="primaryinvoice", name="number", field=models.CharField(max_length=20, null=True, blank=True)),
        migrations.AlterField(model_name="delivery", name="number", field=models.CharField(max_length=20, null=True, blank=True)),
        migrations.AlterField(model_name="damageclaim", name="number", field=models.CharField(max_length=20, null=True, blank=True)),
        migrations.AddConstraint(
            model_name="indent",
            constraint=models.UniqueConstraint(fields=("company", "number"), name="unique_indent_number_per_company"),
        ),
        migrations.AddConstraint(
            model_name="primaryinvoice",
            constraint=models.UniqueConstraint(fields=("company", "number"), name="unique_primaryinvoice_number_per_company"),
        ),
        migrations.AddConstraint(
            model_name="delivery",
            constraint=models.UniqueConstraint(fields=("company", "number"), name="unique_delivery_number_per_company"),
        ),
        migrations.AddConstraint(
            model_name="damageclaim",
            constraint=models.UniqueConstraint(fields=("company", "number"), name="unique_damageclaim_number_per_company"),
        ),
    ]
