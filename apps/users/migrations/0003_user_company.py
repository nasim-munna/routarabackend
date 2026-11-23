import django.db.models.deletion
from django.db import migrations, models

FIRST_COMPANY_ID = 1


def existing_users_join_first_company(apps, schema_editor):
    apps.get_model("users", "User").objects.update(company_id=FIRST_COMPANY_ID)


class Migration(migrations.Migration):
    dependencies = [
        ("users", "0002_user_distributor_alter_user_role"),
        ("tenancy", "0002_first_company"),
    ]

    operations = [
        migrations.AddField(
            model_name="user",
            name="company",
            field=models.ForeignKey(
                blank=True, help_text="Empty only for the platform's own staff.", null=True,
                on_delete=django.db.models.deletion.PROTECT, related_name="users", to="tenancy.company",
            ),
        ),
        migrations.RunPython(existing_users_join_first_company, migrations.RunPython.noop),
    ]
