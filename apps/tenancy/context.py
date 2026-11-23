"""Which company the current request, background job or socket works for.

Company-owned data is filtered by this automatically (see tenancy.models). A
request gets its company from the signed-in user; jobs and sockets set it
themselves with `use_company`. When nothing is set, reading company-owned data
raises CompanyScopeError instead of returning every company's rows.
"""

import contextvars
from contextlib import contextmanager

_current = contextvars.ContextVar("routara_company", default=None)
_ALL = object()


class CompanyScopeError(RuntimeError):
    """Company-owned data was used with no company set, or across companies."""


def get_company_id():
    """The current company's id, or None if none is set."""
    value = _current.get()
    if value is _ALL:
        return None
    if callable(value):
        return value()
    return value


def scope_disabled():
    """True inside `all_companies()`, where nothing is filtered."""
    return _current.get() is _ALL


def require_company_id():
    company_id = get_company_id()
    if company_id is None:
        raise CompanyScopeError("No company is set for this request or job.")
    return company_id


@contextmanager
def use_company(company):
    """Work as `company` (an instance or an id) inside the block."""
    token = _current.set(getattr(company, "pk", company))
    try:
        yield
    finally:
        _current.reset(token)


@contextmanager
def all_companies():
    """Read across every company inside the block. Only for the platform
    owner's tools, Django's admin site and maintenance commands."""
    token = _current.set(_ALL)
    try:
        yield
    finally:
        _current.reset(token)


def set_company(company_id):
    """Work as this company until the end of the current task, such as one
    socket connection. Returns a token for `reset`."""
    return _current.set(company_id)


def set_resolver(resolver):
    """Let the company be worked out later, when data is first used. Returns a
    token for `reset`."""
    return _current.set(resolver)


def reset(token):
    _current.reset(token)
