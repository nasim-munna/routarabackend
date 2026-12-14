"""Plans move (1 of 3: new columns) from a fixed list to the billing.Plan table.

Three starting plans are made with the old prices. Companies already paying
keep exactly what they had: every module, and their old price as their own
price. Their paid period runs to the day before their next invoice. Trial
companies have no plan, which means every module until they pick one.
"""

import django.db.models.deletion
from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ("tenancy", "0007_billing_fields"),
        ("billing", "0003_plans_and_manual_payments"),
    ]

    operations = [
        migrations.RenameField("company", "plan", "old_plan"),
        migrations.AddField(
            model_name="company",
            name="plan_new",
            field=models.ForeignKey(null=True, blank=True, on_delete=django.db.models.deletion.PROTECT, related_name="companies", to="billing.plan"),
        ),
        migrations.AddField(model_name="company", name="billing_cycle", field=models.CharField(default="MONTHLY", help_text="MONTHLY or YEARLY.", max_length=10)),
        migrations.AddField(model_name="company", name="paid_until", field=models.DateField(blank=True, help_text="Last day the company has paid for.", null=True)),
        migrations.AddField(
            model_name="company",
            name="pending_plan",
            field=models.ForeignKey(blank=True, help_text="A smaller plan, or another billing cycle, starting at the next renewal.", null=True, on_delete=django.db.models.deletion.PROTECT, related_name="+", to="billing.plan"),
        ),
        migrations.AddField(model_name="company", name="pending_cycle", field=models.CharField(blank=True, max_length=10)),
        migrations.AddField(model_name="company", name="cancel_at_period_end", field=models.BooleanField(default=False, help_text="Stops at paid_until instead of renewing.")),
        migrations.AddField(model_name="company", name="ended_at", field=models.DateTimeField(blank=True, help_text="When the company stopped: trial ended, paused or cancelled.", null=True)),
        migrations.AddField(model_name="company", name="delete_data_on", field=models.DateField(blank=True, help_text="Everything the company has is deleted on this day, unless it comes back first.", null=True)),
        migrations.AddField(model_name="company", name="deletion_notices_sent", field=models.PositiveSmallIntegerField(default=0)),
        migrations.AddField(model_name="company", name="data_deleted_at", field=models.DateTimeField(blank=True, help_text="When its data was deleted. Invoices are kept.", null=True)),
    ]
