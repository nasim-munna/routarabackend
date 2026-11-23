from django.core.management.color import no_style
from django.db import migrations

# Every table that gains a company is filled with this one. It is created
# here with id 1, before any other company can exist, so those migrations can
# use 1 as the starting value. On the demo server that is the demo; on a new
# server it is the client's company.
FIRST_COMPANY_ID = 1


def create_first_company(apps, schema_editor):
    Company = apps.get_model("tenancy", "Company")
    if not Company.objects.filter(pk=FIRST_COMPANY_ID).exists():
        Company.objects.create(pk=FIRST_COMPANY_ID, name="Main company", slug="main", status="ACTIVE")
    # The id was given by hand, so move the counter on, or the next company
    # would be given id 1 again.
    with schema_editor.connection.cursor() as cursor:
        for sql in schema_editor.connection.ops.sequence_reset_sql(no_style(), [Company]):
            cursor.execute(sql)


class Migration(migrations.Migration):
    dependencies = [("tenancy", "0001_initial")]

    operations = [migrations.RunPython(create_first_company, migrations.RunPython.noop)]
