from django.db import transaction

from .context import require_company_id
from .models import Counter


def next_number(name):
    """The next running number called `name` for the current company: 1, 2, 3…"""
    company_id = require_company_id()
    with transaction.atomic():
        counter, _ = Counter.objects.select_for_update().get_or_create(company_id=company_id, name=name)
        counter.value += 1
        counter.save(update_fields=["value"])
    return counter.value
