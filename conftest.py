import pytest
from django.core.cache import cache

from tenancy import context


@pytest.fixture(autouse=True)
def _fresh_limits():
    """Sign-in and email limits are counted in the cache; each test starts clean."""
    cache.clear()
    yield


@pytest.fixture(autouse=True)
def _first_company():
    """Tests work as the server's first company, the way a single-company
    install does. Tests about several companies switch with `use_company`."""
    cache = {}

    def resolve():
        if "id" not in cache:
            from tenancy.models import Company

            cache["id"] = Company.objects.get_or_create(slug="main", defaults={"name": "Main company"})[0].pk
        return cache["id"]

    token = context.set_resolver(resolve)
    yield
    context.reset(token)
