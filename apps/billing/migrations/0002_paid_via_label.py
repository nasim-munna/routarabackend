from django.db import migrations, models


class Migration(migrations.Migration):
    """Label only: manual payments now read "Recorded by Metaboxsoft". No database change."""

    dependencies = [("billing", "0001_initial")]

    operations = [
        migrations.AlterField(
            model_name="invoice",
            name="paid_via",
            field=models.CharField(blank=True, choices=[("MANUAL", "Recorded by Metaboxsoft"), ("SSLCOMMERZ", "Paid online")], max_length=20),
        ),
    ]
