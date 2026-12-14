"""Plans move (3 of 3): the old columns go."""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [("tenancy", "0009_subscriptions_data")]

    operations = [
        migrations.RemoveField("company", "old_plan"),
        migrations.RemoveField("company", "next_invoice_on"),
        migrations.RenameField("company", "plan_new", "plan"),
        migrations.AlterField(
            model_name="company",
            name="plan",
            field=models.ForeignKey(blank=True, help_text="Empty while on the free trial, which has every module.", null=True, on_delete=django.db.models.deletion.PROTECT, related_name="companies", to="billing.plan"),
        ),
        migrations.AlterField(
            model_name="company",
            name="field_user_limit",
            field=models.PositiveIntegerField(blank=True, help_text="This company's own limit on reps and managers. Empty uses the plan's.", null=True),
        ),
        migrations.AlterField(
            model_name="company",
            name="status",
            field=models.CharField(choices=[("TRIAL", "Trial"), ("ACTIVE", "Active"), ("SUSPENDED", "Suspended"), ("CANCELLED", "Cancelled")], default="ACTIVE", max_length=20),
        ),
    ]
