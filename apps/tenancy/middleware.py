from .context import all_companies, reset, set_resolver

NO_COMPANY = 0


def _company_of(request):
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return None
    # Someone signed in with no company (the platform's own staff) matches no
    # company's data, rather than everyone's.
    return user.company_id or NO_COMPANY


class _Resolver:
    """Finding the signed-in user can itself read the user table, which asks
    for the company again. The inner question gets "not known yet"."""

    def __init__(self, request):
        self.request = request
        self.busy = False

    def __call__(self):
        if self.busy:
            return None
        self.busy = True
        try:
            return _company_of(self.request)
        finally:
            self.busy = False


class CompanyMiddleware:
    """Sets the company for each request from whoever is signed in.

    The company is worked out when data is first used, not here, because the
    API signs people in with a token inside the view, after middleware runs.
    Django REST framework copies the signed-in user onto the request, so by
    the time a view reads data, `request.user` is the right person.

    Django's admin site is for the platform owner and sees every company."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if request.path.startswith("/admin/"):
            with all_companies():
                return self.get_response(request)
        token = set_resolver(_Resolver(request))
        try:
            return self.get_response(request)
        finally:
            reset(token)
