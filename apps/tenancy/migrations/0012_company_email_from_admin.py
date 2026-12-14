"""Companies from before sign-up emails were checked get their first owner
admin's email, so the owner console can show one for every company."""

from django.db import migrations


def forwards(apps, schema_editor):
    Company = apps.get_model("tenancy", "Company")
    User = apps.get_model("users", "User")
    for company in Company.objects.filter(email=""):
        email = (
            User.objects.filter(company_id=company.pk, is_deleted=False, role="SUPER_ADMIN")
            .order_by("id").values_list("email", flat=True).first()
        )
        if email:
            Company.objects.filter(pk=company.pk).update(email=email)


class Migration(migrations.Migration):

    dependencies = [
        ("tenancy", "0011_company_email_and_support_contacts"),
        ("users", "0005_plans_and_owner"),
    ]

    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
